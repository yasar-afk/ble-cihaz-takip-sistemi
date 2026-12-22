/**
 * HASTANE VARLIK VE BLE KONUMLANDIRMA SİSTEMİ
 * Modül 1: Akıllı BLE Etiket (Asset Tag) Gömülü Yazılımı (Firmware)
 * 
 * Donanım   : Nordic nRF52810 / nRF52832 (Holyiot-17095 / Raytac MDBT42Q-512KV2)
 * Sensör    : STMicroelectronics LIS2DH12TR (3 Eksenli Ultra Düşük Güç İvmeölçer)
 * Güç Kaynağı: CR2032 Lityum Düğme Pil (225 mAh) + Keystone 3002TR SMD Yuva
 * Hedef Ömür: 3.5 - 4.2 Yıl (Ortalama Akım: ~4.3 uA, DC/DC Regülatör Aktif)
 */

#include <Arduino.h>
#include <bluefruit.h>
#include <Wire.h>

// ======================== YAPILANDIRMA SABİTLERİ ========================
#define COMPANY_ID_HOSPITAL     0x0059  // Nordic Semiconductor / Özel Hastane ID
#define ASSET_TYPE_DEFIBRILLATOR 0x01   // 0x01: Defibrilatör, 0x02: Ultrason, 0x03: EKG
#define ASSET_SERIAL_ID         0x0065  // Cihaz Serisi (Örn: TAG-0101)

// Güç Optimizasyonlu Yayın Aralıkları (0.625 ms biriminde)
// 3000 ms = 4800 * 0.625 ms (Sabit dururken derin uyku modu)
// 300 ms  = 480 * 0.625 ms  (Cihaz hareket ettiğinde anlık kapı/çıkış yakalama modu)
#define ADV_INTERVAL_STATIONARY_MS  3000
#define ADV_INTERVAL_MOVING_MS      300

#define PIN_STATUS_LED          17      // Kurulum onay LED'i (0603 Yeşil LED)
#define PIN_ACCEL_INT1          11      // LIS2DH12 Hareket Kesme (Interrupt) Pini

// Durum Değişkenleri
volatile bool isMoving = false;
uint32_t lastMotionTimestamp = 0;
uint16_t packetSequence = 0;

// Özel BLE Telemetri Paketi (Manufacturer Specific Data - 12 Byte)
struct __attribute__((packed)) HospitalTagPayload {
    uint16_t companyId;       // 0x0059
    uint8_t  protocolVersion; // 0x02
    uint8_t  assetType;       // Tıbbi Cihaz Tipi
    uint16_t assetSerialId;   // Tekil Cihaz ID
    uint16_t batteryMv;       // CR2032 Pil Voltajı (mV cinsinden, örn: 2980 mV)
    uint8_t  motionFlag;      // 1: Hareket Halinde (300ms), 0: Sabit (3000ms)
    int8_t   calibratedRssi1m;// 1 metredeki referans RSSI (-59 dBm)
    uint16_t sequenceNumber;  // Paket sıra numarası
};

// CR2032 Pil Voltajını Dahili SAADC ile Ölçme (Harici direnç bölme gerektirmez, 0 uA sızıntı)
uint16_t readBatteryMillivolts() {
    analogReference(AR_INTERNAL_3_0);
    analogReadResolution(12);
    uint32_t raw = analogRead(PIN_VBAT);
    return (uint16_t)((raw * 3000UL) / 4096UL);
}

// LIS2DH12 İvmeölçer Kesme (Wake-up Interrupt) Fonksiyonu
void onMotionDetectedISR() {
    isMoving = true;
    lastMotionTimestamp = millis();
}

// BLE Reklam Paketini Güncelleme
void updateAdvertisingPayload(bool movingState) {
    HospitalTagPayload payload;
    payload.companyId        = COMPANY_ID_HOSPITAL;
    payload.protocolVersion  = 0x02;
    payload.assetType        = ASSET_TYPE_DEFIBRILLATOR;
    payload.assetSerialId    = ASSET_SERIAL_ID;
    payload.batteryMv        = readBatteryMillivolts();
    payload.motionFlag       = movingState ? 0x01 : 0x00;
    payload.calibratedRssi1m = -59;
    payload.sequenceNumber   = ++packetSequence;

    Bluefruit.Advertising.stop();
    Bluefruit.Advertising.clearData();
    Bluefruit.Advertising.addFlags(BLE_GAP_ADV_FLAGS_LE_ONLY_GENERAL_DISC_MODE);
    Bluefruit.Advertising.addManufacturerData(&payload, sizeof(payload));

    // Hareket durumuna göre yayın sıklığını (300ms veya 3000ms) dinamik ayarla
    uint16_t intervalUnits = movingState
        ? (ADV_INTERVAL_MOVING_MS * 1000) / 625
        : (ADV_INTERVAL_STATIONARY_MS * 1000) / 625;

    Bluefruit.Advertising.setInterval(intervalUnits, intervalUnits);
    Bluefruit.Advertising.start(0); // Süresiz yayın
}

void setup() {
    // 1. Sadece ilk pil takıldığında 1 saniye yeşil LED yak ve tamamen kapat
    pinMode(PIN_STATUS_LED, OUTPUT);
    digitalWrite(PIN_STATUS_LED, HIGH);
    delay(1000);
    digitalWrite(PIN_STATUS_LED, LOW);

    // 2. BLE Başlatma ve CR2032 İçin Dahili DC/DC Buck Regülatörü Aktifleştirme (%35 Tasarruf)
    Bluefruit.begin();
    sd_power_dcdc_mode_set(NRF_POWER_DCDC_ENABLE); // 10uH + 15nH bobin ile aktif!
    Bluefruit.setTxPower(0);                       // 0 dBm (Oda içi ideal güç / akım dengesi)
    Bluefruit.setName("HOSP-TAG");

    // 3. LIS2DH12 İvmeölçer Kesme Pini Yapılandırması
    pinMode(PIN_ACCEL_INT1, INPUT_PULLDOWN);
    attachInterrupt(digitalPinToInterrupt(PIN_ACCEL_INT1), onMotionDetectedISR, RISING);

    // 4. İlk yayını başlat
    updateAdvertisingPayload(false);
}

void loop() {
    // Hareket algılandıysa 15 saniye boyunca hızlı modda (300ms) yayın yap, sonra uykuya (3000ms) dön
    if (isMoving && (millis() - lastMotionTimestamp > 15000)) {
        isMoving = false;
        updateAdvertisingPayload(false);
    } else if (isMoving) {
        updateAdvertisingPayload(true);
    }

    // İşlemciyi System ON RTC Derin Uyku moduna sok (~1.5 uA tüketim)
    waitForEvent();
}

