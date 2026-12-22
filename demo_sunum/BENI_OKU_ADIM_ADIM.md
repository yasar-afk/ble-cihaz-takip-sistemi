# Hastane BLE Oda & Kapı Çıkış Takip Sunumu — Adım Adım Rehber

Bu klasör (`demo_sunum`), **Masadaki Bilgisayar (`PC-ODA`) + Kapıdaki ESP32-C3 (`GW-KAPI`) + Saat Pilli JDY-23 Etiketler** ile çalışan sunum sisteminin tek parça kurulumudur.

## Klasör İçeriği
- `esp32_kapi_gateway/esp32_kapi_gateway.ino`: Kapıdaki `ESP32-C3` kartına yüklenecek kod.
- `pc_sunucu_ve_tarayici.py`: Bilgisayarda çalışan sunucu, Bluetooth tarayıcı (`bleak`) ve kapı çıkış alarm motoru.
- `sunum_ekrani.html`: Tarayıcıda açılan canlı Oda / Kapı / Koridor ve Alarm ekranı.
- `SUNUMU_BASLAT.bat`: Çift tıklayınca sunucuyu başlatıp tarayıcıyı açan kısayol.
- `tags_config.json`: Arayüzden adlandırdığın JDY-23 MAC adreslerini ve kalibrasyon eşiklerini kalıcı saklar (ilk kullanımda otomatik oluşur).

---

## Adım 1 — JDY-23 Etiketlerine Pil Yuvası Bağlama
1. Her `JDY-23` modülünde sadece **en üst iki köşedeki** bacakları kullan:
   - **Sol üst (Pin 1 - `VCC`)** → CR2032 pil yuvasının **`+`** ucuna
   - **Sağ üst (Pin 24 - `GND`)** → CR2032 pil yuvasının **`-`** ucuna
2. **Önemli:** Üstteki zikzaklı anten ucu pilin metal gövdesinin üstüne gelmesin (boşta kalsın).
3. JDY-23'e kod yüklemene gerek yoktur; fabrika çıkışlı `200 ms` BLE yayını ile açılır.

---

## Adım 2 — Bilgisayar Kurulumu
1. Bilgisayarın kendi Bluetooth'unu da oda içi alıcı (`PC-ODA`) olarak kullanmak için PowerShell'de:
   ```powershell
   pip install bleak
   ```
2. Windows Güvenlik Duvarı'nın `8000` portunu engellememesi için PowerShell'i **Yönetici** açıp çalıştır:
   ```powershell
   New-NetFirewallRule -DisplayName "Hastane BLE Demo 8000" -Direction Inbound -Protocol TCP -LocalPort 8000 -Action Allow
   ```
3. Bilgisayarının şu anki ağ IP'sini öğren (`ipconfig`):
   - Ev/Ofis Wi-Fi kullanıyorsan: `IPv4 Address` (ör. `192.168.1.42`)
   - Windows Mobil Hotspot açıyorsan: genellikle `192.168.137.1`

---

## Adım 3 — `ESP32-C3` Kartına Kod Yükleme
1. `esp32_kapi_gateway/esp32_kapi_gateway.ino` dosyasını açıp en üstteki 3 satırı güncelle:
   ```cpp
   #define WIFI_SSID     "WIFI_ADIN"
   #define WIFI_PASSWORD "WIFI_SIFREN"
   #define SERVER_URL    "http://BILGISAYAR_IP:8000/api/gateway_telemetry"
   ```
   *(ESP32 sadece **2.4 GHz** Wi-Fi destekler.)*
2. Arduino IDE (veya `arduino-cli`) ile yükleme ayarları *(bu karttaki `CH343` ve `Macronix 4MB` flash için doğrulanmış ayarlar)*:
   - Kart: **`ESP32C3 Dev Module`**
   - `USB CDC On Boot`: **`Disabled`** *(CH343 çipi üzerinden seri haberleşme için)*
   - `Flash Mode`: **`DIO`** *(QIO seçilirse kart açılışta hata verir)*
   - `Flash Frequency`: **`40MHz`**
   - `Partition Scheme`: **`Huge APP (3MB No OTA/1MB SPIFFS)`**
   - Doğru `COM` portunu (`COM4`) seçip yükle.

---

## Adım 4 — Sunumu Çalıştırma ve Kalibrasyon
1. `SUNUMU_BASLAT.bat` dosyasına çift tıkla (veya `python demo_sunum\pc_sunucu_ve_tarayici.py`).
2. Tarayıcıda **`http://localhost:8000/`** açılır.
3. JDY-23 etiketlerine pilleri tak → Ekranda otomatik belirecekler. Her birinin yanındaki **`Adlandır`** butonuna basıp `Defibrilatör #01`, `EKG Monitörü` gibi isim ver.
4. `ESP32-C3` kartını kapı yanına koy. Etiketi kapının tam önüne getirip arayüzdeki **`Kapı Eşiği Hassasiyeti`** sürgüsünü kapı önünde sarı `KAPI EŞİĞİ (UYARI)` yanacak şekilde ayarla (varsayılan `-62 dBm`).
5. **Canlı Demo Akışı:**
   - Masada tut → Yeşil **`ODADA (GÜVENLİ)`**
   - Kapıya yaklaş → Sarı **`KAPI EŞİĞİ (UYARI)`**
   - Kapıdan dışarı çık → Kırmızı **`ODADAN ÇIKTI (ALARM)`** + Sesli uyarı
   - Odaya geri dön → Tekrar **`ODADA (GÜVENLİ)`** (veya **`Alarmı Sıfırla`** butonu)

---

## Adım 5 — Android Uygulama (`HastaneBLEAlici.apk`)
1. `demo_sunum/HastaneBLEAlici.apk` dosyasını Android telefonuna kopyalayıp kur (veya USB hata ayıklama açıksa `adb install -r HastaneBLEAlici.apk`).
2. Telefonu **`SUNUM_WIFI`** (`12345678`) ağına bağla ve telefonun **Bluetooth + Konum** özelliklerini aç.
3. Uygulamayı açtığında sunucu adresi varsayılan `http://192.168.137.1:8000` olarak gelir:
   - **`Sabit Mod (3. Köşe)`:** Telefonu odanın 3. köşesine sabit koy (`GW-TELEFON`). `PC-ODA` + `GW-KAPI` + `GW-TELEFON` üçlüsü birlikte hem **2B `(X, Y)` oda haritasını** hem kapı alarmını çalıştırır.
   - **`El Radarı (Bulucu)`:** Telefonu eline alıp odada cihaz arayacağında bu moda geçir. Sunucuya 3. köşe verisi göndermez (harita bozulmaz); yalnızca telefon ekranında algılanan tüm etiketlerin **`dBm` ve metre mesafesini** sade listeler.

