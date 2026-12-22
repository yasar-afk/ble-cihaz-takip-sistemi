# HASTANE BLE SUNUM DEMOSU — Adım Adım Türkçe Rehber

> **Bu rehber yalnızca `demo_sunum` klasörü içindir.**
> Proje kökündeki `docs\SUNUM_HAZIRLIK_REHBERI.md` farklı (3 gateway'li) bir sistemi
> anlatır — onu bu demo için karıştırmayın.

---

## 1. Genel Bakış ve Sistem Şeması

Hastane varlık takip demosu: hasta/eşya üzerine takılan **BLE etiketler**, bir **kapı
alıcısı (ESP32-C3)** tarafından algılanır ve bilgisayardaki **Python sunucusu** üzerine
durum makinesi uygulanır. Sonuç, tarayıcıda canlı **sunum ekranı** olarak gösterilir.

```
 JDY-23 Etiket #1 ─┐
 JDY-23 Etiket #2 ─┼── BLE reklam (MAC + RSSI) ──► ESP32-C3 "GW-KAPI" (kapıda)
 JDY-23 Etiket #3 ─┘         │                        │
                             │                        ├─ Wi-Fi HTTP POST (ANA MOD)
                             │                        │     http://192.168.137.1:8000
                             │                        │
                             │                        └─ USB seri "TLM " satırları (YEDEK MOD)
                             │                                 │
                             ▼                                 ▼
                    ┌──────────────────────────────────────────────┐
                    │  pc_sunucu_ve_tarayici.py  (port 8000)       │
                    │  durum makinesi: ODADA → KAPIDA → ODADAN_CIKTI │
                    └──────────────────┬───────────────────────────┘
                                       │ /api/state (450 ms'de bir)
                                       ▼
                            Tarayıcı: sunum_ekrani.html
                            (localhost:8000 — alarm, bip, olay günlüğü)
```

**Dosyalar:**

| Dosya | Görevi |
|---|---|
| `esp32_kapi_gateway/esp32_kapi_gateway.ino` | ESP32-C3 kapı alıcısı firmware'i (yüklenecek) |
| `pc_sunucu_ve_tarayici.py` | Bilgisayar sunucusu (çalıştırılacak) |
| `sunum_ekrani.html` | Sunum ekranı (tarayıcıda açılır, otomatik gelir) |
| `baslat_sunucu.bat` | Çift tıkla ile sunucuyu başlat |
| `requirements.txt` | Python kütüphaneleri listesi |

---

## 2. Donanım Listesi ve Türkiye'den Nereden Alınır

### 2.1 Sipariş ettiğiniz donanım (elinizde olacak)

- **3× JDY-23 BLE modülü + 3× CR2032 pil yuvası + 5'li CR2032 pil** → etiketler
- **1× ESP32-C3 geliştirme kartı** → kapı alıcısı (gateway)

### 2.2 Eksik parçalar (sipariş listesine ekleyin)

| Parça | Neden | Arama terimi (Trendyol / Hepsiburada / Amazon TR) |
|---|---|---|
| **Veri destekli USB kablo** (USB-C veya kartınızın tipine göre mikro-USB) | ESP32'yi programlamak ve seri telemetri için **ŞART**: sadece şarj kablosu veri taşımaz, kod yüklenmez! | `usb type-c veri kablosu` / `usb micro veri kablosu` |
| **Yedek CR2032 piller** | 5'li paket hızlı tükenir, demoda 3 etiket sürekli yayın yapar | `cr2032 3v lityum pil` |
| Power bank (opsiyonel) | Priz yoksa ESP'yi kablosuz güçle besler | `power bank 10000mah` |
| Küçük stant/askı (opsiyonel) | Etiketleri kapıda/masada sergilemek | `telefon standı` veya `masaüstü stant` |

> **Not:** Bilgisayarınızda **Wi-Fi adaptörü** olmalıdır (dizüstü çoğunda vardır) —
> mobil hotspot özelliği Wi-Fi adaptörü üzerinden çalışır.

---

## 3. Yazılım Kurulumu (bir kez yapılır)

### 3.1 Python 3

1. <https://www.python.org/downloads/> adresinden **Python 3.11+** indirin.
2. Kurulumda **"Add python.exe to PATH"** kutusunu **mutlaka işaretleyin**.
3. Komut isteminde (cmd/PowerShell) doğrulayın:

```powershell
python --version
```

4. Gerekli kütüphaneleri kurun (bu klasörde):

```powershell
cd "C:\Users\Lapidusamara\Desktop\blutooth hastane\demo_sunum"
pip install -r requirements.txt
```

> `pyserial` = USB seri yedek kanal, `bleak` = bilgisayarın kendi Bluetooth'u ile
> ikinci tarama (opsiyonel ama demo zenginleşir).

### 3.2 Arduino IDE

1. <https://www.arduino.cc/en/software> adresinden **Arduino IDE 2.x** indirin ve kurun.
2. **Tercihler → Ayarlar** (`File → Preferences → Additional boards manager URLs`) alanına şunu yapıştırın:

```
https://espressif.github.io/arduino-esp32/package_esp32_index.json
```

3. **Panolar Yöneticisi** (`Tools → Board → Boards Manager`) → `esp32` yazın →
   **esp32 by Espressif Systems** paketini kurun (en son sürüm).

### 3.3 Kart ayarları (kod yüklerken)

`Tools (Araçlar)` menüsü:

| Ayar | Değer |
|---|---|
| Board | **ESP32C3 Dev Module** |
| USB CDC On Boot | **Enabled** |
| Flash Size | 默认 (Default) |
| Serial Monitor | **115200** (altta) |

> Bazı ESP32-C3 kartlarında yükleme başlamazsa **BOOT** butonuna basılı tutup bırakın.

---

## 4. Windows Mobil Hotspot Ayarı (en önemli adım)

ESP32, bilgisayarınıza **kablosuz** bağlanır. Bilgisayar kendi hotspot'unu açar;
Windows köprüsünün IP'si **her zaman `192.168.137.1`**'dir — koda bu yüzden öyle yazıldı.

### 4.1 Hotspot'u sabitleme

1. **Ayarlar → Ağ ve İnternet → Mobil hotspot** (Windows 10/11).
2. **İnternet paylaşımını** açın.
3. Bağlantı bilgilerini şu şekilde değiştirin (Edit bağlantı bilgileri):
   - **Ağ adı (SSID):** `SUNUM_WIFI`
   - **Şifre:** `12345678`
4. Ağ bandı **2.4 GHz** seçili olmalı (ESP32-C3 yalnızca 2.4 GHz görür!).

### 4.2 IP doğrulama

PowerShell'de:

```powershell
ipconfig
```

`192.168.137.1` görünmelidir. Görünmüyorsa hotspot'u kapatıp yeniden açın.
(Sunucu da açılışta bu IP'yi kontrol edip uyarı basar.)

### 4.3 Güvenlik duvarı (firewall) — yönetici PowerShell ile bir kez

ESP'nin bilgisayara POST atabilmesi için **8000 portu** açılmalıdır:

```powershell
netsh advfirewall firewall add rule name="Hastane BLE Demo 8000" dir=in action=allow protocol=TCP localport=8000
```

> Windows, Python'a ilk bağlantıda "Bu uygulamaya erişime izin ver" diye sorarsa
> **Özel ağ + Genel ağ** kutularını işaretleyip **Erişime izin ver** deyin.

---

## 5. ESP32-C3 Kodunun Yüklenmesi

1. ESP32-C3'ü **veri destekli** USB kablosuyla bilgisayara takın.
2. Arduino IDE'de `esp32_kapi_gateway/esp32_kapi_gateway.ino` dosyasını açın.
3. Kodun başında şunların tanımlı olduğunu doğrulayın (gerekirse düzenleyin):

```cpp
#define WIFI_SSID     "SUNUM_WIFI"
#define WIFI_PASSWORD "12345678"
#define SERVER_URL    "http://192.168.137.1:8000/api/gateway_telemetry"
```

4. **Araçlar → Board** → `ESP32C3 Dev Module`, **USB CDC On Boot → Enabled**.
5. **Araçlar → Port** → kartınızın COM portu (yoksa Aygıt Yöneticisi →
   **Bağlantılar (COMxx)** bölümüne bakın; CH340/CP210x sürücüsü gerekebilir).
6. **→ (Yükle)** butonuna basın. Bittiğinde **Araçlar → Seri Monitör (115200)** açın:

```
=== HASTANE BLE KAPI ALICISI (ESP32-C3) ===
[Wi-Fi] Baglandi! IP: 192.168.137.x
[POST] GW-KAPI | HTTP=200 | Aktif Etiket=0
TLM {"gateway_id":"GW-KAPI","tags":[]}
```

- `HTTP=200` → Wi-Fi ana kanal çalışıyor.
- `TLM {...}` satırları → seri yedek kanal çalışıyor (PC bunu okur).
- JDY-23'ü ilk kez açtığınızda isimleri de ekrana yazılır; isim `JDY`, `TAG`
  veya `HASTANE` içermiyorsa (örn. boş isim) cihaz **yakalanmaz** — bkz. §11.

**Sunumdan önce Serial Monitor'ü kapatın** (aynı portu Python ile paylaşamazsınız).

---

## 6. Sunucunun Başlatılması

**Kolay yol:** `baslat_sunucu.bat` dosyasına **çift tıklayın**.

**Komut satırı yolu:**

```powershell
cd "C:\Users\Lapidusamara\Desktop\blutooth hastane\demo_sunum"
python pc_sunucu_ve_tarayici.py
```

Beklenen çıktı:

```
[PC-BLE] Bilgisayar Bluetooth tarayıcısı başlatıldı.
=== HASTANE BLE ODA-KAPI SUNUM SUNUCUSU ===
Yerel IP'ler : 192.168.137.1, ...
              192.168.137.1 GÖRÜNÜYOR — hotspot modu hazır.
Arayuz      : http://localhost:8000/
ESP URL     : http://192.168.137.1:8000/api/gateway_telemetry
[KONTROL LISTESI]
 [ ] Windows hotspot açık (SUNUM_WIFI / 12345678)
 ...
```

Sunucu çalışırken **konsolu açık bırakın** — HTTP=200 / seri telemetri satırlarını
göreceksiniz. Durdurmak için `Ctrl+C`.

---

## 7. Tarayıcı Ekranı Kullanımı

1. Sunucu açıkken tarayıcıda **<http://localhost:8000/>** adresini açın
   (otomatik `sunum_ekrani.html` gelir).
2. Ekran özellikleri:

| Öğe | Ne yapar |
|---|---|
| **Gateway pilleri** | GW-KAPI / PC-ODA çevrimiçi mi (son 5 sn heartbeat) |
| **Etiket listesi** | Her etiketin RSSI, mesafe ve durumu; kalem ikonu ile yeniden adlandırma |
| **Kapı eşiği slider'ı** | `KAPIDA` eşiğini canlı ayarlar (varsayılan -62 dBm) |
| **Demo simülasyon butonları** | Donanımsız prova: ODADA → KAPIDA → ODADAN_CIKTI → RESET |
| **Alarm bandı + bip** | Çıkış algılanınca kırmızı bant ve ses (tarayıcı sekmesi aktifken) |
| **Olay günlüğü** | Son 15 olay, saat damgalı |

> **İpucu:** Donanım gelmeden önce simülasyon butonlarıyla ekranı prova edin.

---

## 8. Sunum Senaryosu — Demo Günü Runbook

Sunumdan **15 dakika önce** sırayla:

1. **Hotspot aç** (`SUNUM_WIFI` / `12345678`) → PowerShell'de `ipconfig` → `192.168.137.1` doğrula.
2. **Firewall kuralı** bir kez eklendi mi? (§4.3 — kurulumda bir kez yapılır)
3. **`baslat_sunucu.bat`** çalıştır → açılışta `192.168.137.1 GÖRÜNÜYOR` yazmalı.
4. Tarayıcı → `http://localhost:8000/` → sayfayı tam ekran yapın (F11).
5. **ESP32-C3'ü USB ile tak** → birkaç saniye içinde ekranda **GW-KAPI: çevrimiçi**
   görünmeli (konsolda `[POST] ... HTTP=200`).
6. Etiketlerin pillerini takın (CR2032, + yukarı).

**Canlı anlatım akışı:**

| Adım | Hareket | Ekranda görünen |
|---|---|---|
| 1 | Etiketi **odada/uzakta** tutun | `ODADA` (yeşil) — "cihaz güvenli bölgede" |
| 2 | Etiketi **kapıya** yaklaştırın | `KAPIDA` (sarı uyarı) — eşik slider'ını gösterin |
| 3 | Etiketi **kapıdan geçirip koridora** çıkarın | `ODADAN_CIKTI` — **kırmızı alarm + bip** |
| 4 | Etiketi geri alıp butona basın / RESET | `ODADA`'ya dönüş, olay günlüğüne yazılır |
| 5 | Kısa anlatım | Kalman filtresi, histerizis, RSSI→mesafe, yeniden adlandırma |

**Yedek mod (Wi-Fi/Hotspot bozulursa):** Sunucuyu seri kanalla başlatın — §9.

---

## 9. Yedek Mod: Wi-Fi yoksa USB Seri Telemetri

ESP, veriyi USB üzerinden de gönderir (`TLM ` önekli satırlar). Wi-Fi gerekmez:

1. ESP'yi USB ile bilgisayara takın (Arduino Serial Monitor **kapalı** olsun).
2. COM portunu bulun: **Aygıt Yöneticisi → Bağlantılar (COMxx)**.
3. Sunucuyu şu şekilde başlatın:

```powershell
python pc_sunucu_ve_tarayici.py --serial COM3
```

Portu bilmiyorsanız otomatik arayın:

```powershell
python pc_sunucu_ve_tarayici.py --serial auto
```

Konsolda `[SERIAL] ... açıldı` ve `[SERIAL] telemetri: GW-KAPI etiket=N`
satırlarını görmelisiniz; ekranda GW-KAPI çevrimiçi olur.

> **Not:** Ana mod Wi-Fi'dır, seri yedektir. İkisi aynı anda açık olabilir
> (tekrarlı veri zararsızdır); sunumda birini seçmeniz yeterli.

---

## 10. Sorun Giderme (SSS)

| Belirti | Çözüm |
|---|---|
| Sunucu açılmıyor: `Python not recognized` | Python kurulumunda "Add to PATH" işaretlenmedi → yeniden kurun |
| `pip: not recognized` | `python -m pip install -r requirements.txt` deneyin |
| Tarayıcı sayfası açılmıyor | Sunucu konsolu açık mı? Port 8000 çakışması olabilir: `--port 8001` |
| GW-KAPI hep çevrimdışı | 1) Hotspot açık mı? 2) `192.168.137.1` var mı? 3) Firewall kuralı (§4.3) 4) Konsolda `HTTP=` kaç? (-1 = bağlantı yok) |
| `HTTP=-1` | Sunucu kapalı veya firewall kapalı — ikisini de kontrol edin |
| ESP Wi-Fi'ye bağlanmıyor | SSID/şifre doğru mu? 2.4 GHz mi? `SERVER_URL` IP'si `192.168.137.1` mi? |
| `--serial` port açmıyor | Serial Monitor açık mı? (kapatın) Doğru COM mu? `--serial auto` deneyin |
| Etiket ekranda görünmüyor | §11 JDY-23 isim kontrolü; etiket pili + yakınlık; ESP konsolunda isim yazılı mı? |
| Alarm sesi çalmıyor | Tarayıcı sekmesi arka planda olmasın; ilk tıklamadan sonra ses açılır |
| 5 GHz hotspot | ESP yalnızca 2.4 GHz görür → hotspot bandını 2.4 GHz yapın |

---

## 11. Riskler ve Bilinmesi Gerekenler

1. **JDY-23 reklam ismi belirsiz.** Filtre `JDY`, `TAG` veya `HASTANE` içeren
   isimleri kabul eder. Etiketler geldiğinde:
   - Telefona **nRF Connect** uygulaması kurup reklam isimlerini görün, **veya**
   - ESP konsolunda görünen isimleri kontrol edin.
   - İsim **boş** geliyorsa cihaz kasıtlı olarak atlanır (isimsiz cihaz güvenli sayılmaz).
     Kaçış yolu: `.ino` içindeki `EXTRA_MAC_WHITELIST` dizisine MAC'sini yazın.
2. **Serial Monitor çakışması.** `USB CDC On Boot: Enabled` iken Serial Monitor ile
   Python aynı portu paylaşamaz — `--serial` kullanırken Monitör'ü kapatın.
3. **Native USB vs CH340/CP210x.** Kartınıza göre COM numarası ve sürücü farklıdır;
   `--serial auto` her ikisini de dener. Sürücü gelmiyorsa kartın modeline uygun
   CH340/CP210x sürücüsünü kurun.
4. **Bilgisayarda Wi-Fi adaptörü yoksa** mobil hotspot çalışmaz. Alternatifler:
   - Telefon hotspot'u (o zaman IP `192.168.137.1` **olmaz** → `SERVER_URL`'i
     `ipconfig`/telefondan öğreneceğiniz IP ile güncelleyin), **veya**
   - Saf seri mod (§9) — hotspot hiç gerekmez.
5. **Çift kanal tekrarı.** Wi-Fi + seri aynı anda açıksa veri iki kez gelir;
   bu zararsızdır (aynı değer overwrite edilir) ama konsol iki kat satır basar.
6. **`docs\SUNUM_HAZIRLIK_REHBERI.md` bu demoya ait değildir** — farklı API yolu
   (`/api/v1/demo_telemetry`) ve farklı IP varsayımı anlatır. Bu rehber geçerlidir.

---

## 12. ModemCU v3 — Sistem Kontrol Cihazı (WiFi-only ESP8266)

Hastane projesinin parçası **değildir**. Elinizdeki ModemCU v3 (ESP8266 + CH340)
ile sistemin çalıştığını USB üzerinden göstermek için yazıldı. Kod çift hedefli
(`#if defined(ESP8266)`), ESP32 gelince aynı sketch doğrudan yüklenebilir.

### 12.1 Firmware yükleme (arduino-cli ile)

```powershell
# Derleme
& "$env:LOCALAPPDATA\arduino-cli\arduino-cli.exe" compile --fqbn esp8266:esp8266:nodemcuv2 modemcu_v3

# Yükleme (kart USB'li ve COM3'te olmalı; COM numarasını Aygıt Yöneticisi'nden kontrol edin)
& "$env:LOCALAPPDATA\arduino-cli\arduino-cli.exe" upload -p COM3 --fqbn esp8266:esp8266:nodemcuv2 modemcu_v3
```

### 12.2 Canlı terminal

```powershell
python -u modemcu_terminal.py --port COM3    # --port verilmezse otomatik bulur
```

- Panel her saniye güncellenir (rx/tx sayacı, wifi/ip/heap/uptime) — terminal donmaz.
- `TLM`/`SYS` satırları her 2 sn gelir; komutlar anında yanıtlanır.
- Komutlar: `PING` `STATUS` `WIFI` `IP` `SCAN` `REBOOT` `HELP`
- Çıkış: `Ctrl+C`. **Çıkmadan başka bir program (Serial Monitor) portu tutuyorsa**
  önce onu kapatın — "Erişim engellendi" hatası portun başkasınca tutulduğudur
  (yönetici izni gerekmez).

### 12.3 Wi-Fi zinciri testi (hotspot açıkken)

1. Hotspot'u açın (`SUNUM_WIFI` / `12345678`).
2. `baslat_sunucu.bat` çalıştırın.
3. Terminalde `STATUS` → `"wifi":"bagli"` ve `http_ok` artışı görün.
4. Tarayıcı ekranında **GW-SISTEM** hapı çevrimiçi olur.

Wi-Fi yoksa cihaz 30 sn'de bir kısa yeniden dener; bu sırada seri komutlar
ve panel çalışmaya devam eder (kod içinde `WIFI_RETRY_MS`).

---

## Hızlı Komut Özeti

```powershell
# Kurulum (bir kez)
pip install -r requirements.txt

# Günlük kullanım
# 1) Hotspot aç: SUNUM_WIFI / 12345678
# 2) baslat_sunucu.bat (veya aşağısı)
python pc_sunucu_ve_tarayici.py

# Yedek seri mod
python pc_sunucu_ve_tarayici.py --serial auto

# Tarayıcı
http://localhost:8000/
```
