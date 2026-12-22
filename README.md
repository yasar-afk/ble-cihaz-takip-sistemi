# BLE Destekli Gerçek Zamanlı Cihaz ve Varlık Takip Sistemi (RTLS)

> **English Summary:** A low-cost, hardware-verified Bluetooth Low Energy (BLE) Real-Time Location & Door-Exit Alert System. It combines coin-cell `JDY-23` BLE 5.0 tags, an `ESP32-C3` Wi-Fi/BLE door gateway, a PC Bluetooth scanner (`bleak`), a dual-mode native Android Kotlin app (Fixed 3rd-Corner Gateway + Hand Radar), 1D Kalman filtering, and 2D least-squares trilateration — alongside full multi-room backend prototypes and 2-layer SMD PCB manufacturing files.

Taşınabilir ekipman ve cihazların kapalı alanlarda (depo, laboratuvar, ofis, klinik veya atölye) **odada bulunup bulunmadığını**, **hangi bölgede yer aldığını** ve **izinsiz kapıdan çıkarıldığında anında alarm üretmesini** sağlayan uçtan uca **Bluetooth Low Energy (BLE)** konumlandırma sistemidir.

---

## Sistem Mimarisi

```mermaid
flowchart LR
    T["JDY-23 / BLE Etiketler<br/>(CR2032 3V Saat Pili)"] -->|BLE 200ms Yayın| PC["💻 PC-ODA<br/>(Laptop BLE / bleak)"]
    T -->|BLE 200ms Yayın| C3["📡 GW-KAPI<br/>(ESP32-C3 TDM Gateway)"]
    T -->|BLE Yayın| PH["📱 GW-TELEFON<br/>(Android Kotlin Uygulama)"]

    C3 -->|Wi-Fi HTTP POST| SRV["🐍 Python Sunucu<br/>(Kalman + Durum Makinesi + Trilaterasyon)"]
    PC -->|Yerel BLE Akışı| SRV
    PH -->|"Sabit Mod: Wi-Fi POST<br/>El Radarı: Yerel Tarama"| SRV

    SRV --> UI["🌐 Canlı Web Arayüzü<br/>(Oda Krokisi + Kapı Alarmı + Olay Günlüğü)"]
```

### Temel Özellikler
- **3 Alıcılı 2B Oda Konumlandırma (`trilaterate_3gw`):** `PC-ODA`, `GW-KAPI` (`ESP32-C3`) ve `GW-TELEFON` (`Android Sabit Mod`) aynı etiketi okuduğunda log-distance path loss + en küçük kareler yöntemiyle `(X, Y)` oda koordinatını hesaplar.
- **Akıllı Kapı Çıkış Durum Makinesi:** 1D Kalman filtresi ve `6 dBm` histerezis ile `ODADA (Güvenli)` → `KAPIDA (Uyarı)` → `ODADAN_CIKTI (Kritik Alarm)` geçişlerini yönetir; sahte zıplamaları ve masada pil bitmesiyle kapıdan çıkışı birbirinden ayırır.
- **2 Modlu Native Android Uygulaması (`HastaneBLEAlici`):**
  - **Sabit Mod (3. Köşe):** Telefonu odanın 3. köşesine koyarak `GW-TELEFON` gateway'i olarak sunucuyu besler.
  - **El Radarı (Cihaz Bulucu):** Sunucu haritasını bozmadan yalnızca telefon ekranında yakındaki etiketlerin `dBm` ve metre mesafesini gösterir.
- **Çift Yönlü Canlı Mesafe Ölçer:** `ESP32-C3` kendini `GW-KAPI` olarak da yayınladığı için bilgisayar ile kapı modülü arasındaki mesafe anlık kalibre edilip ölçülebilir.
- **Üretime Hazır PCB Tasarım Dosyaları:** `26×26 mm` BLE Etiket ve `65×45 mm` ESP32 Gateway için Gerber, BOM ve Pick & Place koordinatları içerir.

---

## Donanım ve Lehim Şeması

| Bileşen | Rol | Güç / Not |
| :--- | :--- | :--- |
| **JDY-23 (BLE 5.0)** | Cihaz Etiketi (Tag) | `1× CR2032 (3V)` düğme pil (`1.8V–3.6V`), `<50 µA` yayın |
| **ESP32-C3 DevKit** | Kapı Alıcısı (`GW-KAPI`) | TDM (`1 sn` BLE tara → `60 ms` boşluk → Wi-Fi POST) + USB seri yedek (`TLM`) |
| **Bilgisayar (Windows)** | Masa Alıcısı (`PC-ODA`) + Sunucu | Python `bleak` BLE tarayıcı + `ThreadingHTTPServer` (`:8000`) |
| **Android Telefon (8.0+)** | 3. Alıcı veya El Radarı | Kotlin ön plan servisi (`connectedDevice`), [Releases](../../releases) üzerinden `.apk` |

<p align="center">
  <img src="demo_sunum/jdy23_lehim_semasi.png" alt="JDY-23 Lehim Şeması" width="760">
</p>

> **JDY-23 Pin Bağlantısı:** Modüle ek mikrodenetleyici bağlamadan yalnızca **Pin 1 (`VCC` → `+3V`)** ve **Pin 24 (`GND` → `-`)** bacaklarını pil yuvasına bağlamak yeterlidir. Fabrika çıkışı `200 ms` yayın aralığıyla açılır ve sistem her etiketi benzersiz MAC adresinden otomatik tanır.

---

## Hızlı Başlangıç (`demo_sunum/`)

### 1. Sunucu ve Web Arayüzünü Başlatma
```bash
cd demo_sunum
pip install -r requirements.txt
python pc_sunucu_ve_tarayici.py
```
Tarayıcıdan `http://localhost:8000/` adresini açın (Windows'ta çift tıkla başlatmak için `SUNUMU_BASLAT.bat` dosyasını kullanabilirsiniz).

> **Windows Hotspot & Güvenlik Duvarı:** ESP32-C3 ve Android telefonun bilgisayara ulaşabilmesi için Windows Mobil Etkin Nokta (`192.168.137.1`) açık olmalı ve TCP `8000` portuna izin verilmelidir:
> ```powershell
> New-NetFirewallRule -DisplayName "BLE Cihaz Takip 8000" -Direction Inbound -Protocol TCP -LocalPort 8000 -Action Allow
> ```

### 2. ESP32-C3 Kapı Gateway Kurulumu
`demo_sunum/esp32_kapi_gateway/esp32_kapi_gateway.ino` dosyasındaki Wi-Fi ve sunucu adresini düzenleyip Arduino IDE ile yükleyin:
- **Board:** `ESP32C3 Dev Module`
- **USB CDC On Boot:** `Disabled` *(CH343/CH340 seri köprülü kartlar için)*
- **Flash Mode:** `DIO` · **Flash Frequency:** `40MHz`
- **Partition Scheme:** `Huge APP (3MB No OTA/1MB SPIFFS)`

### 3. Android Uygulaması (`GW-TELEFON`)
- Hazır kurulum paketini **[GitHub Releases](../../releases)** sayfasından (`BLE-Cihaz-Takip-v1.0.apk`) indirip kurun veya `demo_sunum/android_alici/` projesini Gradle 8.9 + Android SDK API 34 ile derleyin:
  ```bash
  cd demo_sunum/android_alici
  gradle assembleDebug
  ```

---

## Klasör Yapısı

```text
├── demo_sunum/                  # Canlı çalışan 3-alıcılı sistem (PC + ESP32-C3 + Android + JDY-23)
│   ├── pc_sunucu_ve_tarayici.py # Python sunucu, bleak BLE tarayıcı, Kalman & trilaterasyon
│   ├── sunum_ekrani.html        # Canlı oda/kapı krokisi, alarm ve kalibrasyon arayüzü
│   ├── esp32_kapi_gateway/      # ESP32-C3 TDM BLE + Wi-Fi gateway kodu
│   ├── android_alici/           # 2 modlu Kotlin Android uygulaması kaynak kodu
│   ├── modemcu_v3/              # ESP8266 Wi-Fi zincir test aracı ve seri terminal
│   └── BENI_OKU_ADIM_ADIM.md    # Adım adım kurulum ve kalibrasyon rehberi
├── backend/                     # Çoklu oda & bölge (2-GW histerezis + 3-GW trilaterasyon) API prototipi
├── frontend/                    # Çoklu oda haritası ve 3-gateway simülasyon ekranı
├── firmware/                    # nRF52 ultra-düşük güç tag & çoklu ESP32 gateway prototipleri
├── docs/                        # ESP32-C3 vs DevKit Monte Carlo RF simülasyonu ve teknik notlar
└── uretim_teklif_dosyalari/     # 26x26mm Tag & 65x45mm Gateway Gerber, BOM ve Pick&Place dosyaları
```

---

## RF Simülasyonu (ESP32-C3 vs DevKit)

`docs/sim_c3_vs_devkit.py` ile `6 m × 5 m` oda için yapılan log-distance path loss (`n = 2.4`) + Kalman Monte Carlo simülasyonu sonuçları:

<p align="center">
  <img src="docs/sim_c3_vs_devkit.png" alt="ESP32-C3 vs DevKit Simülasyonu" width="760">
</p>

## Lisans

Bu proje [MIT Lisansı](LICENSE) ile lisanslanmıştır.
