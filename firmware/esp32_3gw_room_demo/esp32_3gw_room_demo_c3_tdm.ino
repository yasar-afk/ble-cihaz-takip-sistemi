/**
 * HASTANE BLE — 3 GATEWAY ODA DEMO (ESP32-C3 SuperMini / DevKit) — TDM OPTİMİZELİ
 *
 * Fikir: Tek RF yolu var (Espressif coex dokümanı). Wi-Fi ve BLE aynı anda TX/RX
 * yapamaz; donanım zaten zaman dilimlerine böler. Biz de uygulama katmanında
 * aynısını yaparız: BLE tarama bloğu ile HTTP gönderme bloğu ASLA örtüşmez.
 *
 * Optimizasyonlar (C3 SuperMini için):
 *   1) TDM: 600 ms BLE tara → tamamen dur → 1 kısa HTTP POST → tekrar tara
 *   2) Toplu örnekleme: 600 ms içinde gelen tüm RSSI'lar Kalman'dan geçer
 *   3) HTTP timeout 2 s, bağlantı yeniden kullanılmaz (en basit/stabil)
 *   4) Wi-Fi güç tasarrufu: VARSAYILAN (Espressif: "custom window/interval koyma")
 *   5) NimBLE değil Bluedroid (Arduino varsayılan) — C3'te yeterli; RAM sıkışınca
 *      Arduino IDE → Tools → Bluetooth Library: NimBLE'ya çevirebilirsin
 *
 * Donanım : 3× ESP32-C3 SuperMini  VEYA  3× ESP32 DevKit (WROOM-32)
 * Kurulum : Her karta GATEWAY_ID = "GW-1" / "GW-2" / "GW-3"
 *
 * Coexistence tablosu (ESP-IDF, ESP32-C3):
 *   Wi-Fi STA + BLE Scan  = Y (stabil)   ← bizim senaryomuz
 *   Wi-Fi SoftAP + BLE    = C1 (kararsız) ← KULLANMA (laptop hotspot = STA, sorun yok)
 */

#include <Arduino.h>
#include <WiFi.h>
#include <HTTPClient.h>
#include <BLEDevice.h>
#include <BLEUtils.h>
#include <BLEScan.h>
#include <BLEAdvertisedDevice.h>

// ======================== 1. KULLANICI AYARLARI ========================
#define GATEWAY_ID          "GW-3"

#define WIFI_SSID           "SUNUM_WIFI"
#define WIFI_PASSWORD       "12345678"

// Bilgisayar IP (ipconfig). Gerekirse sabit IP vermek reconnect'i hızlandırır:
// #define STATIC_IP 192,168,137,2
// #define STATIC_GW  192,168,137,1
// #define STATIC_SN  255,255,255,0

#define SERVER_URL          "http://192.168.1.50:8000/api/v1/demo_telemetry"
#define TARGET_BLE_NAME     "HASTANE-TAG"

// TDM zaman dilimleri (BLEScan::start saniye cinsinden tamsayı alır; 0 = süresiz!)
#define BLE_SLICE_SEC       1     // 1 sn yalnızca tarama
#define WIFI_GAP_MS         80    // radyo boşluğu (coex rahatlasın)
#define POST_INTERVAL_MS    1000  // en az bu sürede bir gönder
#define HTTP_TIMEOUT_MS     2000

// ======================== 2. 1D KALMAN ========================
float kalmanEstimate = -65.0f;
float kalmanErrorCov = 1.0f;
bool  kalmanInitialized = false;
volatile int lastRawRssi = -65;
volatile uint32_t lastSeenMs = 0;
volatile uint32_t sampleCount = 0;

float updateKalman(float measuredRssi) {
    const float Q = 0.08f;
    const float R = 1.60f;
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

// ======================== 3. BLE CALLBACK (yalnız tarama diliminde) ========================
class TdmAdvertisedDeviceCallbacks : public BLEAdvertisedDeviceCallbacks {
    void onResult(BLEAdvertisedDevice advertisedDevice) {
        String devName = advertisedDevice.getName().c_str();
        if (devName == TARGET_BLE_NAME || devName.indexOf("TAG") >= 0) {
            int rssi = advertisedDevice.getRSSI();
            updateKalman((float)rssi);
            lastRawRssi = rssi;
            lastSeenMs = millis();
            sampleCount++;
        }
    }
};

BLEScan* pBLEScan = nullptr;
uint32_t lastPostMs = 0;

void connectWifi() {
    WiFi.mode(WIFI_STA);
#ifdef STATIC_IP
    IPAddress ip(STATIC_IP), gw(STATIC_GW), sn(STATIC_SN);
    WiFi.config(ip, gw, sn);
#endif
    WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
    Serial.print("Wi-Fi baglaniyor");
    uint32_t t0 = millis();
    while (WiFi.status() != WL_CONNECTED && millis() - t0 < 15000) {
        delay(250);
        Serial.print(".");
    }
    if (WiFi.status() == WL_CONNECTED) {
        Serial.printf("\nWi-Fi OK  IP: %s\n", WiFi.localIP().toString().c_str());
    } else {
        Serial.println("\nWi-Fi YOK — tekrar denenecek");
    }
}

void postTelemetry() {
    if (WiFi.status() != WL_CONNECTED) {
        connectWifi();
        if (WiFi.status() != WL_CONNECTED) return;
    }

    HTTPClient http;
    http.setConnectTimeout(HTTP_TIMEOUT_MS);
    http.setTimeout(HTTP_TIMEOUT_MS);
    http.setReuse(false);  // yeni bağlantı = daha öngörülebilir
    http.begin(SERVER_URL);
    http.addHeader("Content-Type", "application/json");

    String payload = String("{\"gateway_id\":\"") + GATEWAY_ID + "\","
                   + "\"raw_rssi\":" + String(lastRawRssi) + ","
                   + "\"kalman_rssi\":" + String(kalmanEstimate, 1) + ","
                   + "\"samples\":" + String(sampleCount) + "}";

    int code = http.POST(payload);
    http.end();
    Serial.printf("[POST] %s  code=%d  kalman=%.1f  ornek=%lu\n",
                  GATEWAY_ID, code, kalmanEstimate, (unsigned long)sampleCount);
    sampleCount = 0;
}

void setup() {
    Serial.begin(115200);
    delay(500);
    Serial.println("\n=== HASTANE 3-GW DEMO | C3 TDM OPT ===");

    connectWifi();

    BLEDevice::init(GATEWAY_ID);
    pBLEScan = BLEDevice::getScan();
    pBLEScan->setAdvertisedDeviceCallbacks(new TdmAdvertisedDeviceCallbacks(), true);
    pBLEScan->setActiveScan(true);
    // Geniş pencere = daha çok paket, ama daha uzun RF işgali. C3 için makul:
    pBLEScan->setInterval(80);
    pBLEScan->setWindow(60);
}

void loop() {
    // ---- FAZ 1: SADECE BLE (Wi-Fi sessiz) ----
    pBLEScan->start(BLE_SLICE_SEC, false);
    pBLEScan->clearResults();

    // ---- FAZ 2: RF boşluğu (coex birikmiş istekleri bıraksın) ----
    delay(WIFI_GAP_MS);

    // ---- FAZ 3: SADECE Wi-Fi HTTP (BLE tarama yok) ----
    bool recentlySeen = (lastSeenMs > 0) && ((millis() - lastSeenMs) < 3500);
    bool postDue = (millis() - lastPostMs) >= POST_INTERVAL_MS;
    if (recentlySeen && postDue) {
        postTelemetry();
        lastPostMs = millis();
    }

    // Wi-Fi koparsa sessizce geri bağlan (BLE dilimleri arasında)
    if (WiFi.status() != WL_CONNECTED) {
        connectWifi();
    }
}
