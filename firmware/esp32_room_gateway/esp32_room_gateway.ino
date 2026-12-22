/**
 * HASTANE VARLIK VE BLE KONUMLANDIRMA SİSTEMİ
 * Modül 2: Oda Kapısı ve Kritik Geçiş (Choke-Point) ESP32 Gateway Yazılımı
 * 
 * Donanım :
 *   - Oda Kapısı (140 Adet) : ESP32-WROOM-32E-N4 (Dahili PCB Antenli BLE + Wi-Fi)
 *   - Choke-Point (10 Adet) : ESP32-WROOM-32UE-N4 + Quectel YF0002AA / 3dBi SMA Anten
 * Kutu    : Altınkaya PR-040 (54x83x30mm) veya HH-030 (75x61x33mm)
 * Özellik : 1D Kalman Filtresi, MAC/CompanyID Whitelist, HTTP REST + MQTT + OTA
 */

#include <Arduino.h>
#include <WiFi.h>
#include <HTTPClient.h>
#include <ArduinoOTA.h>
#include <NimBLEDevice.h>

// ======================== GATEWAY YAPILANDIRMASI ========================
#define GATEWAY_ID              "GW-ROOM-101"
#define GATEWAY_TYPE            "ROOM"          // "ROOM" veya "CHOKEPOINT"
#define WIFI_SSID               "HASTANE_IOT_NET"
#define WIFI_PASSWORD           "HastaneGuvenlik2026!"
#define BACKEND_API_URL         "http://192.168.1.100:8000/api/v1/telemetry"

#define COMPANY_ID_HOSPITAL     0x0059          // Sadece kendi nRF52 etiketlerimizi oku
#define PIN_ALARM_BUZZER        25              // 85dB SMD Buzzer Pini
#define PIN_STATUS_RGB          26              // Durum LED Pini

// Basit 1D Kalman Filtresi Yapısı (Her Etiket İçin Ayrı Tutulur)
struct TagKalmanState {
    uint16_t tagSerial;
    float    estimateRssi;
    float    errorCov;
    uint16_t batteryMv;
    bool     moving;
    uint32_t lastSeenMs;
};

TagKalmanState trackedTags[64];
int trackedTagCount = 0;

// 1D Kalman Filtresi Güncelleme (Q = 0.065, R = 1.8)
float applyKalmanFilter(TagKalmanState &state, float measuredRssi) {
    const float Q = 0.065f;
    const float R = 1.800f;
    state.errorCov += Q;
    float kalmanGain = state.errorCov / (state.errorCov + R);
    state.estimateRssi = state.estimateRssi + kalmanGain * (measuredRssi - state.estimateRssi);
    state.errorCov = (1.0f - kalmanGain) * state.errorCov;
    return state.estimateRssi;
}

// BLE Tarama Geri Çağırma (Callback) Sınıfı
class HospitalScanCallbacks : public NimBLEAdvertisedDeviceCallbacks {
    void onResult(NimBLEAdvertisedDevice* advertisedDevice) override {
        if (!advertisedDevice->haveManufacturerData()) return;
        std::string mfgData = advertisedDevice->getManufacturerData();
        if (mfgData.length() < 12) return;

        uint16_t companyId = (uint8_t)mfgData[0] | ((uint8_t)mfgData[1] << 8);
        if (companyId != COMPANY_ID_HOSPITAL) return; // Doktor/Hasta telefonlarını yok say!

        uint16_t serialId  = (uint8_t)mfgData[4] | ((uint8_t)mfgData[5] << 8);
        uint16_t batteryMv = (uint8_t)mfgData[6] | ((uint8_t)mfgData[7] << 8);
        bool     isMoving  = ((uint8_t)mfgData[8]) == 0x01;
        int      rawRssi   = advertisedDevice->getRSSI();

        // Choke-Point Gateway ise ve etiket çok yakınsa (-62 dBm üstü) anında yerel sesli alarm çal!
        if (String(GATEWAY_TYPE) == "CHOKEPOINT" && rawRssi > -62) {
            digitalWrite(PIN_ALARM_BUZZER, HIGH);
        }

        // Kalman filtresini güncelle
        for (int i = 0; i < trackedTagCount; i++) {
            if (trackedTags[i].tagSerial == serialId) {
                applyKalmanFilter(trackedTags[i], (float)rawRssi);
                trackedTags[i].batteryMv  = batteryMv;
                trackedTags[i].moving     = isMoving;
                trackedTags[i].lastSeenMs = millis();
                return;
            }
        }

        // Yeni etiket ekle
        if (trackedTagCount < 64) {
            trackedTags[trackedTagCount] = {serialId, (float)rawRssi, 1.0f, batteryMv, isMoving, millis()};
            trackedTagCount++;
        }
    }
};

void setup() {
    Serial.begin(115200);
    pinMode(PIN_ALARM_BUZZER, OUTPUT);
    pinMode(PIN_STATUS_RGB, OUTPUT);

    // 1. Wi-Fi Bağlantısı
    WiFi.mode(WIFI_STA);
    WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
    while (WiFi.status() != WL_CONNECTED) {
        delay(300);
    }
    digitalWrite(PIN_STATUS_RGB, HIGH);

    // 2. Kablosuz Güncelleme (OTA) Başlatma (Merdiven dayamadan yazılım güncelleme)
    ArduinoOTA.setHostname(GATEWAY_ID);
    ArduinoOTA.begin();

    // 3. BLE Tarayıcıyı Başlatma (Kesintisiz Aktif Pencere)
    NimBLEDevice::init(GATEWAY_ID);
    NimBLEScan* pScan = NimBLEDevice::getScan();
    pScan->setAdvertisedDeviceCallbacks(new HospitalScanCallbacks(), true);
    pScan->setActiveScan(false); // Pasif tarama pil harcamaz
    pScan->setInterval(45);
    pScan->setWindow(40);
    pScan->start(0, nullptr, false);
}

void loop() {
    ArduinoOTA.handle();

    // Her 500 ms'de bir okunan etiketleri JSON olarak Merkezi Sunucuya gönder
    static uint32_t lastPostTime = 0;
    if (millis() - lastPostTime >= 500) {
        lastPostTime = millis();
        digitalWrite(PIN_ALARM_BUZZER, LOW);

        if (WiFi.status() == WL_CONNECTED && trackedTagCount > 0) {
            HTTPClient http;
            http.begin(BACKEND_API_URL);
            http.addHeader("Content-Type", "application/json");

            String json = "{\"gateway_id\":\"" + String(GATEWAY_ID) + "\",\"type\":\"" + String(GATEWAY_TYPE) + "\",\"scans\":[";
            bool first = true;
            uint32_t now = millis();

            for (int i = 0; i < trackedTagCount; i++) {
                if (now - trackedTags[i].lastSeenMs < 4000) {
                    if (!first) json += ",";
                    json += "{\"tag_id\":\"TAG-" + String(trackedTags[i].tagSerial) + "\",";
                    json += "\"rssi\":" + String((int)trackedTags[i].estimateRssi) + ",";
                    json += "\"battery_mv\":" + String(trackedTags[i].batteryMv) + ",";
                    json += "\"moving\":" + String(trackedTags[i].moving ? "true" : "false") + "}";
                    first = false;
                }
            }
            json += "]}";
            http.POST(json);
            http.end();
        }
    }
}

