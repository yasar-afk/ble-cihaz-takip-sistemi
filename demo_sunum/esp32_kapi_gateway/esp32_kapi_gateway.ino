/**
 * ============================================================================
 * HASTANE BLE SUNUM DEMOSU — KAPI ALICISI (ESP32-C3 GATEWAY)
 * ============================================================================
 * Donanım : 1x ESP32-C3 Geliştirme Kartı (Kapı yanında konumlanır)
 * Etiket  : JDY-23 BLE 5.0 Modülleri (veya telefon nRF Connect "HASTANE-TAG")
 *
 * Nasıl Çalışır?
 *   1) 1 saniye boyunca sadece BLE taraması yapar (Wi-Fi o sırada sessizdir).
 *   2) Yakaladığı her JDY-23 etiketini MAC adresine göre ayırır ve
 *      her biri için ayrı 1D Kalman Filtresi uygular.
 *   3) 60 ms RF boşluğunun ardından Wi-Fi üzerinden bilgisayardaki
 *      Python sunucusuna (pc_sunucu_ve_tarayici.py) tek bir JSON paketi atar.
 *
 * Arduino IDE Ayarları:
 *   - Board            : ESP32C3 Dev Module
 *   - USB CDC On Boot  : Enabled (Seri Monitörde çıktı göremezsen Enabled/Disabled dene)
 * ============================================================================
 */

#include <Arduino.h>
#include <WiFi.h>
#include <WiFiUdp.h>
#include <HTTPClient.h>
#include <BLEDevice.h>
#include <BLEUtils.h>
#include <BLEScan.h>
#include <BLEAdvertisedDevice.h>

// ======================== 1. KULLANICI AYARLARI (BURAYI DÜZENLE) ========================
#define GATEWAY_ID          "GW-KAPI"

// Bilgisayar ile aynı 2.4 GHz Wi-Fi (veya telefon Hotspot) adı ve şifresi:
#define WIFI_SSID           "SUNUM_WIFI"
#define WIFI_PASSWORD       "12345678"

// PC kendi mobil hotspot'unu açtığında Windows köprüsünün IP'si HER ZAMAN 192.168.137.1 olur.
// (Farklı bir ağ kullanırsan: PowerShell'de 'ipconfig' yazıp IPv4 değerini buraya yaz.)
#define SERVER_URL          "http://192.168.137.1:8000/api/gateway_telemetry"

// İsteğe bağlı: Sadece belirli JDY-23 MAC adreslerini takip etmek istersen buraya yazabilirsin.
// Boş bırakılırsa adı "JDY", "TAG" veya "HASTANE" içeren tüm BLE cihazları otomatik yakalanır!
const char* EXTRA_MAC_WHITELIST[] = {
    // "a4:c1:38:11:22:33",
};
const int EXTRA_MAC_COUNT = sizeof(EXTRA_MAC_WHITELIST) / sizeof(EXTRA_MAC_WHITELIST[0]);

// Zamanlama ve Ağ Ayarları
#define BLE_SCAN_SEC            1       // Her tarama bloğu (saniye) — 0 yapma!
#define WIFI_GAP_MS             60      // BLE -> Wi-Fi geçiş boşluğu (ms)
#define POST_INTERVAL_MS        900     // En az bu sürede bir POST at
#define TAG_ACTIVE_WINDOW_MS    4000    // Son 4 sn içinde görülen tag'leri gönder
#define WIFI_CONNECT_TIMEOUT_MS 15000
#define HTTP_TIMEOUT_MS         2000

// ======================== 2. ÇOKLU ETİKET KALMAN TAKİBİ ========================
#define MAX_TAGS 12

struct TrackedTag {
    bool active;
    String mac;
    String name;
    int rawRssi;
    float kalmanRssi;
    float errorCov;
    bool kalmanInit;
    uint32_t lastSeenMs;
    uint32_t samples;
};

TrackedTag trackedTags[MAX_TAGS];

int findOrCreateTagSlot(const String& mac) {
    int freeIdx = -1;
    uint32_t oldestMs = 0xFFFFFFFF;
    int oldestIdx = 0;

    for (int i = 0; i < MAX_TAGS; i++) {
        if (trackedTags[i].active && trackedTags[i].mac == mac) {
            return i;
        }
        if (!trackedTags[i].active && freeIdx == -1) {
            freeIdx = i;
        }
        if (trackedTags[i].lastSeenMs < oldestMs) {
            oldestMs = trackedTags[i].lastSeenMs;
            oldestIdx = i;
        }
    }
    int idx = (freeIdx != -1) ? freeIdx : oldestIdx;
    trackedTags[idx].active = true;
    trackedTags[idx].mac = mac;
    trackedTags[idx].name = "";
    trackedTags[idx].kalmanRssi = -65.0f;
    trackedTags[idx].errorCov = 1.0f;
    trackedTags[idx].kalmanInit = false;
    trackedTags[idx].samples = 0;
    return idx;
}

void updateTagKalman(TrackedTag& tag, int measuredRssi) {
    const float Q = 0.08f; // Yürüyüş hızına tepki
    const float R = 1.60f; // RSSI gürültü süzgeci
    tag.rawRssi = measuredRssi;
    if (!tag.kalmanInit) {
        tag.kalmanRssi = (float)measuredRssi;
        tag.kalmanInit = true;
    } else {
        tag.errorCov += Q;
        float K = tag.errorCov / (tag.errorCov + R);
        tag.kalmanRssi = tag.kalmanRssi + K * ((float)measuredRssi - tag.kalmanRssi);
        tag.errorCov = (1.0f - K) * tag.errorCov;
    }
    tag.lastSeenMs = millis();
    tag.samples++;
}

bool isTargetDevice(const String& macLower, const String& devName) {
    for (int i = 0; i < EXTRA_MAC_COUNT; i++) {
        String w = String(EXTRA_MAC_WHITELIST[i]);
        w.toLowerCase();
        if (macLower == w) return true;
    }
    if (devName.length() == 0) return false;
    String upperName = devName;
    upperName.toUpperCase();
    return (upperName.indexOf("JDY") >= 0) ||
           (upperName.indexOf("TAG") >= 0) ||
           (upperName.indexOf("HASTANE") >= 0);
}

String escapeJson(const String& s) {
    String out = "";
    for (size_t i = 0; i < s.length(); i++) {
        char c = s.charAt(i);
        if (c == '"' || c == '\\') out += '\\';
        out += c;
    }
    return out;
}

// ======================== 3. BLE TARAMA CALLBACK ========================
class DoorScanCallbacks : public BLEAdvertisedDeviceCallbacks {
    void onResult(BLEAdvertisedDevice advertisedDevice) {
        String mac = advertisedDevice.getAddress().toString().c_str();
        mac.toLowerCase();
        String devName = advertisedDevice.haveName() ? String(advertisedDevice.getName().c_str()) : "";

        if (isTargetDevice(mac, devName)) {
            int rssi = advertisedDevice.getRSSI();
            int idx = findOrCreateTagSlot(mac);
            if (devName.length() > 0) {
                trackedTags[idx].name = devName;
            } else if (trackedTags[idx].name.length() == 0) {
                trackedTags[idx].name = "JDY-23";
            }
            updateTagKalman(trackedTags[idx], rssi);
        }
    }
};

BLEScan* pBLEScan = nullptr;
BLEAdvertising* pAdvertising = nullptr;
uint32_t lastPostMs = 0;
String activeServerUrl = SERVER_URL;
int httpFailStreak = 0;
#define UDP_DISCOVERY_PORT 8001

bool discoverServerViaUdp() {
    if (WiFi.status() != WL_CONNECTED) return false;
    WiFiUDP udp;
    if (!udp.begin(0)) return false;

    const char* msg = "DISCOVER_BLE_SERVER";
    IPAddress bcast(255, 255, 255, 255);
    udp.beginPacket(bcast, UDP_DISCOVERY_PORT);
    udp.write((const uint8_t*)msg, strlen(msg));
    udp.endPacket();

    // Aynı alt ağ yayın adresini de dene
    IPAddress lip = WiFi.localIP();
    IPAddress subBcast(lip[0], lip[1], lip[2], 255);
    udp.beginPacket(subBcast, UDP_DISCOVERY_PORT);
    udp.write((const uint8_t*)msg, strlen(msg));
    udp.endPacket();

    uint32_t t0 = millis();
    char buf[96];
    while ((millis() - t0) < 900) {
        int pktLen = udp.parsePacket();
        if (pktLen > 0) {
            int n = udp.read(buf, sizeof(buf) - 1);
            buf[n > 0 ? n : 0] = '\0';
            String resp(buf);
            if (resp.startsWith("BLE_SERVER_OK|")) {
                String portStr = resp.substring(14);
                portStr.trim();
                activeServerUrl = "http://" + udp.remoteIP().toString() + ":" + portStr + "/api/gateway_telemetry";
                Serial.printf("[KESIF] Sunucu bulundu: %s\n", activeServerUrl.c_str());
                udp.stop();
                return true;
            }
        }
        delay(20);
    }
    udp.stop();
    return false;
}

// ======================== 4. WI-FI VE HTTP GÖNDERİMİ ========================
void connectWifi() {
    if (WiFi.status() == WL_CONNECTED) return;
    WiFi.mode(WIFI_STA);
    WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
    Serial.print("[Wi-Fi] Baglaniyor");
    uint32_t t0 = millis();
    while (WiFi.status() != WL_CONNECTED && (millis() - t0) < WIFI_CONNECT_TIMEOUT_MS) {
        delay(250);
        Serial.print(".");
    }
    if (WiFi.status() == WL_CONNECTED) {
        Serial.printf("\n[Wi-Fi] Baglandi! IP: %s\n", WiFi.localIP().toString().c_str());
    } else {
        Serial.println("\n[Wi-Fi] Baglanti kurulamadi! Kontrol:");
        Serial.println("  - PC hotspot acik mi? (SSID=SUNUM_WIFI / 12345678)");
        Serial.println("  - hotspot PC IP'si 192.168.137.1 mi? (SERVER_URL buna gore)");
        Serial.println("  - Sunucu calisiyor mu? (baslat_sunucu.bat)");
        Serial.println("  - Yedek mod: PC'ye USB bagliysa sunucuyu --serial COMx ile baslatin");
    }
}

// Telemetri payload'unu bir kez kurar — hem HTTP hem seri hatta aynı string gider.
// (dikkat: build sırasında t.samples sıfırlanır, payload iki kere kurulamaz!)
String buildTelemetryPayload(int& sentCount) {
    uint32_t now = millis();
    String tagsJson = "[";
    sentCount = 0;

    for (int i = 0; i < MAX_TAGS; i++) {
        TrackedTag& t = trackedTags[i];
        if (!t.active || t.lastSeenMs == 0) continue;
        if ((now - t.lastSeenMs) > TAG_ACTIVE_WINDOW_MS) continue;

        if (sentCount > 0) tagsJson += ",";
        tagsJson += "{\"mac\":\"" + t.mac + "\","
                  + "\"name\":\"" + escapeJson(t.name) + "\","
                  + "\"raw_rssi\":" + String(t.rawRssi) + ","
                  + "\"kalman_rssi\":" + String(t.kalmanRssi, 1) + ","
                  + "\"samples\":" + String(t.samples) + "}";
        t.samples = 0;
        sentCount++;
    }
    tagsJson += "]";

    // Hiç etiket görülmese bile kapı alıcısının canlı olduğunu bildirmek için heartbeat
    return String("{\"gateway_id\":\"") + GATEWAY_ID + "\","
                 + "\"tags\":" + tagsJson + "}";
}

// Seri hattan PC'ye yedek telemetri: 'TLM ' öneki debug basımlarından ayırır.
// Wi-Fi yokken de çalışır — sunucu --serial COMx modunda bunu okur.
void emitSerialTelemetry(const String& payload) {
    Serial.print("TLM ");
    Serial.println(payload);
}

void postGatewayTelemetry() {
    int sentCount = 0;
    String payload = buildTelemetryPayload(sentCount);

    // Önce seri hat (Wi-Fi durumundan bağımsız), sonra HTTP:
    emitSerialTelemetry(payload);

    if (WiFi.status() != WL_CONNECTED) {
        connectWifi();
    discoverServerViaUdp();
        if (WiFi.status() != WL_CONNECTED) {
            Serial.println("[HTTP] WiFi yok -> sadece seri telemetri gonderildi (yedek mod)");
            return;
        }
    }

    uint32_t now = millis();
    HTTPClient http;
    http.setConnectTimeout(HTTP_TIMEOUT_MS);
    http.setTimeout(HTTP_TIMEOUT_MS);
    http.setReuse(false);
    http.begin(activeServerUrl);
    http.addHeader("Content-Type", "application/json");

    int code = http.POST(payload);
    http.end();

    if (code <= 0) {
        httpFailStreak++;
        if (httpFailStreak >= 2) {
            httpFailStreak = 0;
            discoverServerViaUdp();
        }
    } else {
        httpFailStreak = 0;
    }

    Serial.printf("[POST] %s | HTTP=%d | Aktif Etiket=%d\n", GATEWAY_ID, code, sentCount);
    for (int i = 0; i < MAX_TAGS; i++) {
        TrackedTag& t = trackedTags[i];
        if (t.active && t.lastSeenMs > 0 && (now - t.lastSeenMs) <= TAG_ACTIVE_WINDOW_MS) {
            Serial.printf("   -> %s (%s): raw=%d dBm | kalman=%.1f dBm\n",
                          t.name.c_str(), t.mac.c_str(), t.rawRssi, t.kalmanRssi);
        }
    }
}

void setup() {
    Serial.begin(115200);
    delay(600);
    Serial.println("\n=== HASTANE BLE KAPI ALICISI (ESP32-C3) ===");

    for (int i = 0; i < MAX_TAGS; i++) {
        trackedTags[i].active = false;
        trackedTags[i].lastSeenMs = 0;
    }

    connectWifi();
    discoverServerViaUdp();

    BLEDevice::init(GATEWAY_ID);
    pBLEScan = BLEDevice::getScan();
    pBLEScan->setAdvertisedDeviceCallbacks(new DoorScanCallbacks(), true);
    pBLEScan->setActiveScan(true); // JDY-23 / HASTANE-TAG isimlerini almak için aktif tarama
    pBLEScan->setInterval(80);
    pBLEScan->setWindow(60);

    // Bilgisayarın ESP32-C3 mesafesini ölçebilmesi için kendini "GW-KAPI" olarak yayınla
    pAdvertising = BLEDevice::getAdvertising();
    BLEAdvertisementData advData;
    advData.setName(GATEWAY_ID);
    pAdvertising->setAdvertisementData(advData);
    pAdvertising->setScanResponse(true);
    pAdvertising->setMinInterval(0x00A0); // ~100 ms
    pAdvertising->setMaxInterval(0x00F0); // ~150 ms
    pAdvertising->start();
}

void loop() {
    // 1) BLE Tarama + Yayın Dilimi (Wi-Fi sessiz)
    pBLEScan->start(BLE_SCAN_SEC, false);
    pBLEScan->clearResults();

    // 2) RF Geçiş Boşluğu (Wi-Fi POST öncesi BLE yayınını da kısa durdur)
    if (pAdvertising) pAdvertising->stop();
    delay(WIFI_GAP_MS);

    // 3) Wi-Fi ile Sunucuya Bildirim (saniyede ~1 kez, etiket yoksa bile heartbeat atar)
    if ((millis() - lastPostMs) >= POST_INTERVAL_MS) {
        postGatewayTelemetry();
        lastPostMs = millis();
    }

    if (pAdvertising) pAdvertising->start();
}
