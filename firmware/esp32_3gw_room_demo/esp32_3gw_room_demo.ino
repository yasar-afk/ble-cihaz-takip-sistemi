/**
 * HASTANE BLE KONUMLANDIRMA SİSTEMİ — 3 GATEWAY ODA İÇİ CANLI SUNUM KODU
 * 
 * Donanım : 3 Adet ESP32-DevKitC-32UE (Uzun Menzil Harici Antenli) veya Standart ESP32
 * Görev   : Odadaki Cep Telefonunun (nRF Connect ile yayın yapan) veya BLE Etiketin
 *           RSSI sinyal gücünü saniyede 5 kez okuyup 1D Kalman Filtresinden geçirir
 *           ve Bilgisayardaki Sunucu + Canlı Oda Haritası ekranına gönderir.
 *
 * KURULUM NOTU:
 *   - 1. ESP32'ye yüklerken GATEWAY_ID = "GW-1" yapın (Sol Üst Köşe: X=0m, Y=0m)
 *   - 2. ESP32'ye yüklerken GATEWAY_ID = "GW-2" yapın (Sağ Üst Köşe: X=6m, Y=0m)
 *   - 3. ESP32'ye yüklerken GATEWAY_ID = "GW-3" yapın (Alt Orta Duvar: X=3m, Y=5m)
 */

#include <Arduino.h>
#include <WiFi.h>
#include <HTTPClient.h>
#include <BLEDevice.h>
#include <BLEUtils.h>
#include <BLEScan.h>
#include <BLEAdvertisedDevice.h>

// ======================== 1. KULLANICI AYARLARI ========================
// Her ESP32 kartına yüklerken sırasıyla "GW-1", "GW-2", "GW-3" olarak değiştirin:
#define GATEWAY_ID          "GW-1"

// Telefonunuzun Wi-Fi Hotspot (Kişisel Erişim Noktası) veya Oda Wi-Fi Bilgileri:
#define WIFI_SSID           "SUNUM_WIFI"
#define WIFI_PASSWORD       "12345678"

// Bilgisayarınızın (Sunucunun) IP Adresi (ipconfig ile öğrenip buraya yazın):
#define SERVER_URL          "http://192.168.1.50:8000/api/v1/demo_telemetry"

// Telefonunuzda "nRF Connect" uygulamasında açacağınız BLE Reklam Adı:
#define TARGET_BLE_NAME     "HASTANE-TAG"

#define WIFI_CONNECT_TIMEOUT_MS 15000
#define HTTP_TIMEOUT_MS         2000

// ======================== 2. 1D KALMAN FİLTRESİ ========================
float kalmanEstimate = -65.0f;
float kalmanErrorCov = 1.0f;
bool  kalmanInitialized = false;
uint32_t lastSeenMs = 0;
int lastRawRssi = -65;

void connectWifi() {
    if (WiFi.status() == WL_CONNECTED) return;
    WiFi.mode(WIFI_STA);
    WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
    Serial.print("Wi-Fi baglaniyor");
    uint32_t t0 = millis();
    while (WiFi.status() != WL_CONNECTED && (millis() - t0) < WIFI_CONNECT_TIMEOUT_MS) {
        delay(300);
        Serial.print(".");
    }
    if (WiFi.status() == WL_CONNECTED) {
        Serial.printf("\nWi-Fi Baglandi! IP: %s\n", WiFi.localIP().toString().c_str());
    } else {
        Serial.println("\nWi-Fi YOK — tekrar denenecek");
    }
}

float updateKalman(float measuredRssi) {
    const float Q = 0.08f; // Süreç gürültüsü (yürüyüş hızına duyarlı)
    const float R = 1.60f; // Ölçüm gürültüsü
    if (!kalmanInitialized) {
        kalmanEstimate = measuredRssi;
        kalmanInitialized = true;
        return kalmanEstimate;
    }
    kalmanErrorCov += Q;
    float K = kalmanErrorCov / (kalmanErrorCov + R);
    kalmanEstimate = kalmanEstimate + K * (measuredRssi - kalmanEstimate);
    kalmanErrorCov = (1.0f - K) * kalmanErrorCov;
    return kalmanEstimate;
}

// ======================== 3. BLE TARAMA CALLBACK ========================
class DemoAdvertisedDeviceCallbacks : public BLEAdvertisedDeviceCallbacks {
    void onResult(BLEAdvertisedDevice advertisedDevice) {
        String devName = advertisedDevice.getName().c_str();

        // Telefonumuzdan yayınlanan "HASTANE-TAG" ismini veya özel Manufacturer ID'yi yakala
        if (devName == TARGET_BLE_NAME || devName.indexOf("TAG") >= 0) {
            lastRawRssi = advertisedDevice.getRSSI();
            updateKalman((float)lastRawRssi);
            lastSeenMs = millis();

            Serial.printf("[%s] Cihaz Yakalandi! Ham RSSI: %d dBm | Kalman RSSI: %.1f dBm\n",
                          GATEWAY_ID, lastRawRssi, kalmanEstimate);
        }
    }
};

BLEScan* pBLEScan;

void setup() {
    Serial.begin(115200);
    delay(500);
    Serial.println("\n=== HASTANE 3-GATEWAY ODA KONUMLANDIRMA SUNUMU BASLIYOR ===");

    // Wi-Fi Bağlantısı (bloklamayan zaman aşımlı)
    connectWifi();

    // BLE Tarayıcıyı Başlat
    BLEDevice::init(GATEWAY_ID);
    pBLEScan = BLEDevice::getScan();
    pBLEScan->setAdvertisedDeviceCallbacks(new DemoAdvertisedDeviceCallbacks(), true);
    pBLEScan->setActiveScan(true); // Telefonun BLE yayın adını (HASTANE-TAG) okumak için aktif tarama
    pBLEScan->setInterval(50);
    pBLEScan->setWindow(45);
}

void loop() {
    // Wi-Fi koparsa yeniden bağlanmayı dene
    if (WiFi.status() != WL_CONNECTED) {
        connectWifi();
    }

    // 1 saniyelik hızlı tarama döngüsü çalıştır
    pBLEScan->start(1, false);
    pBLEScan->clearResults();

    // Gerçekten en az 1 kez görüldüyse ve son 3.5 sn içindeyse sunucuya POST at
    if (WiFi.status() == WL_CONNECTED && lastSeenMs > 0 && (millis() - lastSeenMs < 3500)) {
        HTTPClient http;
        http.setConnectTimeout(HTTP_TIMEOUT_MS);
        http.setTimeout(HTTP_TIMEOUT_MS);
        http.setReuse(false);
        http.begin(SERVER_URL);
        http.addHeader("Content-Type", "application/json");

        String payload = "{\"gateway_id\":\"" + String(GATEWAY_ID) + "\","
                       + "\"raw_rssi\":" + String(lastRawRssi) + ","
                       + "\"kalman_rssi\":" + String(kalmanEstimate, 1) + "}";

        int httpCode = http.POST(payload);
        http.end();
        Serial.printf("[POST] %s  code=%d  kalman=%.1f\n", GATEWAY_ID, httpCode, kalmanEstimate);
    }
}

