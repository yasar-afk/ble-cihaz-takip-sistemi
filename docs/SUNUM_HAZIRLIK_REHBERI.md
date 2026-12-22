# 3-Gateway Oda İçi Sunum Hazırlık Rehberi

Bu rehber, **2× ESP32 Type-C (30 Pin) + 1× ESP32-C3 Süper Mini + Bilgisayar + Telefon** kurgusu için kartlar geldiğinde sıfırdan sunuma kadar izlenecek adımları içerir.

---

## 1. Donanım Rolleri ve Güç Bağlantısı

| ID | Kart | Oda Konumu (6m × 5m) | Yüklenecek Kod | Varsayılan `rssi_1m` |
| :--- | :--- | :--- | :--- | :---: |
| **GW-1** | ESP32 30-Pin Type-C | Sol Üst Köşe `(0.4m, 0.4m)` | `firmware/esp32_3gw_room_demo/esp32_3gw_room_demo.ino` | `-59.0 dBm` |
| **GW-2** | ESP32 30-Pin Type-C | Sağ Üst Köşe `(5.6m, 0.4m)` | `firmware/esp32_3gw_room_demo/esp32_3gw_room_demo.ino` | `-59.0 dBm` |
| **GW-3** | ESP32-C3 Süper Mini | Alt Orta Duvar `(3.0m, 4.6m)` | `firmware/esp32_3gw_room_demo/esp32_3gw_room_demo_c3_tdm.ino` | `-64.0 dBm` |
| **TAG** | Cep Telefonu (`nRF Connect`) | Oda içinde taşınır | — *(Uygulama yayını)* | — |

### Kalem Pil / Güç Kuralları
- **En güvenli kalem pil:** `4× Şarjlı NiMH (1.2V × 4 = 4.8V)` anahtarlı pil yuvası → Kırmızı (`+`) ucu kartın **`5V` / `VIN`** pinine, siyah (`-`) ucu **`GND`** pinine bağla.
- **Normal `1.5V` alkalin kalem pil kullanılacaksa:**
  - `ESP32 30-Pin`: 4'lü pil yuvası (`6V`) doğrudan `VIN` + `GND` pinine bağlanabilir.
  - `ESP32-C3 Süper Mini`: Taze 4 alkalin pil (`~6.3V`) mini regülatörü yakabileceği için kırmızı kablonun önüne seri **1 adet `1N4007` diyot** koy (`~5.5V` olur) **veya** `3× taze alkalin (4.5V)` kullan.
- **Önemli:**
  - Pil asla `3.3V` pinine bağlanmaz!
  - Bilgisayara USB ile bağlarken pil yuvası anahtarını **OFF** yap.
  - Kartı pilin/metalin arkasına gizleme; anten ucu boşlukta, yukarı/odaya dönük ve yerden `1–1.5 m` yüksekte olsun.

---

## 2. Kartlar Gelince Yapılacak Kurulum Adımları

### Adım A — Bilgisayar & Ağ (Önce Bunu Yap)
1. Telefonundan **Kişisel Erişim Noktası (Hotspot)** aç (veya tüm cihazların bağlanacağı ortak 2.4 GHz Wi-Fi ağını hazırla).
2. Bilgisayarı bu Wi-Fi ağına bağla ve IP adresini öğren:
   ```powershell
   ipconfig
   ```
   *(Örn: `192.168.137.15` veya `172.20.10.3` gibi `IPv4 Address` değerini not et.)*
3. **Windows Güvenlik Duvarı (Firewall)** üzerinden `8000` portunu aç (aksi halde ESP32'ler `HTTP -1` hatası alır). PowerShell'i Yönetici olarak açıp çalıştırabilirsin:
   ```powershell
   New-NetFirewallRule -DisplayName "Hastane BLE Demo 8000" -Direction Inbound -Protocol TCP -LocalPort 8000 -Action Allow
   ```
4. Sunucuyu başlat ve tarayıcıda aç:
   ```powershell
   python backend\app\main.py
   ```
   Tarayıcıdan `http://localhost:8000/` adresine gir.

### Adım B — Firmware Yükleme (Arduino IDE)
Her 3 kodun da en üstündeki şu 3 satırı kendi ağınla güncelle:
```cpp
#define WIFI_SSID       "SUNUM_WIFI_ADI"
#define WIFI_PASSWORD   "SIFRE"
#define SERVER_URL      "http://BILGISAYAR_IP:8000/api/v1/demo_telemetry"
```
1. **GW-1 (ESP32 30-Pin):**
   - Dosya: `firmware/esp32_3gw_room_demo/esp32_3gw_room_demo.ino`
   - Kart seçimi: `ESP32 Dev Module`
   - `#define GATEWAY_ID "GW-1"` yapıp yükle.
2. **GW-2 (ESP32 30-Pin):**
   - Aynı dosyada `#define GATEWAY_ID "GW-2"` yapıp ikinci karta yükle.
3. **GW-3 (ESP32-C3 Süper Mini):**
   - Dosya: `firmware/esp32_3gw_room_demo/esp32_3gw_room_demo_c3_tdm.ino`
   - Kart seçimi: `ESP32C3 Dev Module`
   - **Kritik ayar:** `Tools → USB CDC On Boot: Enabled` yap (Seri Monitör görebilmek için).
   - `#define GATEWAY_ID "GW-3"` yapıp yükle.

### Adım C — Telefon (`nRF Connect`) Ayarı
1. Telefona **nRF Connect** uygulamasını kur.
2. **Advertiser** sekmesine gir → `+` (Yeni Paket) ekle.
3. **Add record → Complete Local Name** seç ve tam olarak **`HASTANE-TAG`** yaz *(sadece profil adına yazmak yetmez, Advertising verisinin içinde mutlaka Local Name olmalı!)*.
4. TX Power'ı **High / 0 dBm** yap, reklam aralığını mümkün olan en hızlı moda (Low Latency) al ve **anahtarı aç**.
5. Sunum boyunca telefon ekranı açık kalsın (kilitlenirse bazı telefonlar BLE yayın hızını düşürür).

### Adım D — 5 Dakikalık Oda Kalibrasyonu
1. 3 kartı odadaki yerlerine koy ve aç.
2. Telefonla **sırayla her bir kartın tam `1.0 metre` önünde** `5 saniye` dur.
3. Bilgisayarda veya Seri Monitörde her kartın okuduğu ortalama `kalman` dBm değerini not et (ör. `GW-1: -58`, `GW-2: -60`, `GW-3: -65`).
4. `backend/app/main.py` içindeki `DEMO_GATEWAYS` tablosundaki `"rssi_1m"` değerlerini bu gerçek ölçümlerle güncelle ve sunucuyu yeniden başlat.

---

## 3. Sunumda Sorun Çıkarsa Hızlı Çözüm Tablosu

| Belirti | Muhtemel Sebep | Hızlı Çözüm |
| :--- | :--- | :--- |
| Serial Monitor'da `HTTP -1` | Windows Firewall portu tıkıyor veya `SERVER_URL` IP yanlış | `ipconfig` IP'sini kontrol et, Firewall 8000 portuna izin ver |
| Kart Wi-Fi'a bağlanamıyor | Ağ 5 GHz olabilir (ESP32 sadece **2.4 GHz** destekler) | Hotspot ayarından "2.4 GHz Bandı"nı aç |
| Bağlı ama `HASTANE-TAG` yakalanmıyor | `nRF Connect` paketinde `Complete Local Name` yok | Advertiser içine `Complete Local Name = HASTANE-TAG` ekle |
| C3 Mini sürekli resetliyor | Pil voltajı yük altında düşüyor | Pilleri tazele veya USB Powerbank tak |
| İnternet/Wi-Fi tamamen giderse | Salon ağı sorun çıkarabilir | `oda_sunum_demo.html` üzerindeki hazır yürüyüş/konum simülasyon butonlarıyla sunuma kesintisiz devam et |

---

## 4. Önceden Temizlenen Kod Hataları (Hazır Durum)
- `esp32_3gw_room_demo_c3_tdm.ino`: `BLE_SLICE_MS / 1000 = 0` sonsuz tarama hatası düzeltildi (`BLE_SLICE_SEC = 1`), `HTTP` timeout ve ilk açılış `lastSeenMs > 0` koruması eklendi.
- `esp32_3gw_room_demo.ino`: Sonsuz bloklayan Wi-Fi döngüsüne 15 sn zaman aşımı + yeniden bağlanma, `2000 ms` HTTP timeout ve `lastSeenMs > 0` koruması eklendi.
- `backend/app/main.py`: Gateway bazlı `rssi_1m` kalibrasyonu (`GW-1/2: -59`, `GW-3: -64`), `5 sn` bayat veri temizliği (TTL), oda sınırı kırpma, kök dizinden çalışma ve `/` üzerinden arayüz sunumu eklendi.
- `frontend/oda_sunum_demo.html`: Canlı modda gerçek gelen RSSI/mesafe verilerini gösterme, `0` koordinat hatası düzeltmesi ve `file://` + `http://` otomatik API adresi eklendi.
