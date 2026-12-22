/**
 * ============================================================================
 * MODEMCU v3 (ESP8266) — SISTEM KONTROL / WI-FI TEST GATEWAY
 * ============================================================================
 * Amaç:
 *   1) ESP32 gelmeden ÖNCE tüm zinciri test et:
 *      ModemCU -> Wi-Fi hotspot -> Python sunucusu (pc_sunucu_ve_tarayici.py)
 *   2) Seri port üzerinden canli komut/durum terminali (modemcu_terminal.py)
 *   3) WiFi + HTTP + TLM kismi ESP32 ile AYNI kod — ESP32 gelince
 *      Arduino IDE'de board degistirip ayni sketch'i yukleyebilirsin.
 *
 * Protokol (her iki yon):
 *   PC -> Cihaz (satir sonu \n):  PING | STATUS | WIFI | IP | SCAN | REBOOT | HELP
 *   Cihaz -> PC:
 *     TLM {...}   her 2 sn  — demo sunucusuna ayni telemetri protokolu (heartbeat)
 *     SYS {...}   her 2 sn  — wifi/durum bilgisi (terminal paneli bunu okur)
 *     PONG / metin komut yanitlari
 *
 * Arduino IDE Ayarları (ModemCU v3 / NodeMCU tarzı ESP8266):
 *   - Board  : NodeMCU 1.0 (ESP-12E Module)   (veya Generic ESP8266 Module)
 *   - Port   : COM3
 *   - Upload : 115200
 * ESP32 için: Board = ESP32C3 Dev Module yap, #ifdef blokları zaten uyumlu.
 * ============================================================================
 */

#if defined(ESP8266)
  #include <ESP8266WiFi.h>
  #include <ESP8266HTTPClient.h>
  #include <WiFiClient.h>
#else
  #include <WiFi.h>
  #include <HTTPClient.h>
#endif

// ======================== 1. KULLANICI AYARLARI ========================
#define GATEWAY_ID     "GW-SISTEM"
#define WIFI_SSID      "SUNUM_WIFI"
#define WIFI_PASSWORD  "12345678"
// Windows mobil hotspot'un PC IP'si her zaman 192.168.137.1'dir:
#define SERVER_URL     "http://192.168.137.1:8000/api/gateway_telemetry"

#define HEARTBEAT_MS        2000   // TLM + SYS araligi
#define WIFI_CONNECT_TIMEOUT_MS 8000   // 15s → 8s: hotspot yoksa seriyi 15 sn bekletmesin
#define WIFI_RETRY_MS       30000  // baglanti basarisizsa 30 sn'de bir tekrar dene
#define HTTP_TIMEOUT_MS      2000

// ======================== 2. DURUM ========================
uint32_t lastHeartbeatMs = 0;
uint32_t lastWifiAttemptMs = 0;
uint32_t bootMs = 0;
uint32_t httpOkCount = 0;
uint32_t httpFailCount = 0;
String serialLine = "";

// ======================== 3. YARDIMCILAR ========================
uint32_t freeHeap() {
#if defined(ESP8266)
    return ESP.getFreeHeap();
#else
    return ESP.getFreeHeap();
#endif
}

String chipId() {
#if defined(ESP8266)
    return String(ESP.getChipId(), HEX);
#else
    uint64_t mac = ESP.getEfuseMac();
    char buf[13];
    snprintf(buf, sizeof(buf), "%04x%08x",
             (uint16_t)(mac >> 32), (uint32_t)mac);
    return String(buf);
#endif
}

bool wifiConnected() {
    return WiFi.status() == WL_CONNECTED;
}

void connectWifi() {
    if (wifiConnected()) return;
    lastWifiAttemptMs = millis();
    Serial.print("[Wi-Fi] Baglaniyor: ");
    Serial.println(WIFI_SSID);
    WiFi.mode(WIFI_STA);
    WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
    uint32_t t0 = millis();
    while (!wifiConnected() && (millis() - t0) < WIFI_CONNECT_TIMEOUT_MS) {
        delay(250);
        Serial.print(".");
        pollSerial();  // baglanti sirasinda da seri komutlar islensin (terminal donmasin)
    }
    Serial.println();
    if (wifiConnected()) {
        Serial.print("[Wi-Fi] Baglandi! IP: ");
        Serial.println(WiFi.localIP().toString());
    } else {
        Serial.println("[Wi-Fi] Baglanamadi! Kontrol: hotspot acik mi (SUNUM_WIFI)?");
        Serial.println("        (Seri TLM/SYS ve komutlar Wi-Fi olmadan da calisir)");
    }
}

// ======================== 4. TELEMETRI (HTTP + SERI) ========================
// Demo sunucusuyla AYNI protokol: gateway_id + tags[]. Heartbeat'te tags bos.
String buildPayload() {
    String p = String("{\"gateway_id\":\"") + GATEWAY_ID + "\","
             + "\"tags\":[],"
             + "\"sys\":{"
             + "\"ip\":\"" + (wifiConnected() ? WiFi.localIP().toString() : "0.0.0.0") + "\","
             + "\"rssi\":" + String(wifiConnected() ? WiFi.RSSI() : 0) + ","
             + "\"heap\":" + String(freeHeap()) + ","
             + "\"uptime_s\":" + String((millis() - bootMs) / 1000) + ","
             + "\"chip\":\"" + chipId() + "\","
             + "\"http_ok\":" + String(httpOkCount) + ","
             + "\"http_fail\":" + String(httpFailCount)
             + "}}";
    return p;
}

void emitSerial(const String& prefix, const String& body) {
    Serial.print(prefix);
    Serial.println(body);
}

void sendHeartbeat() {
    String payload = buildPayload();

    // 1) Seri kanal — Wi-Fi durumundan bagimsiz, terminal bunu okur
    emitSerial("TLM ", payload);
    emitSerial("SYS ", payload);

    // 2) HTTP kanali — demo sunucusuna heartbeat (GW-SISTEM cevrimiçi görünsün)
    if (wifiConnected()) {
        HTTPClient http;
#if !defined(ESP8266)
        http.setConnectTimeout(HTTP_TIMEOUT_MS);  // ESP8266'da bu metod yok
#endif
        http.setTimeout(HTTP_TIMEOUT_MS);
        http.setReuse(false);
        WiFiClient client;                        // ESP8266 3.x zorunlu kiliyor
        http.begin(client, SERVER_URL);
        http.addHeader("Content-Type", "application/json");
        int code = http.POST(payload);
        http.end();
        if (code == 200) {
            httpOkCount++;
            Serial.printf("[POST] HTTP=200 (toplam=%u)\n", httpOkCount);
        } else {
            httpFailCount++;
            Serial.printf("[POST] HTTP=%d (basarisiz=%u) — sunucu/firewall kontrol\n",
                          code, httpFailCount);
        }
    } else {
        Serial.println("[POST] atlandi (Wi-Fi yok) — seri kanal aktif");
    }
}

// ======================== 5. SERI KOMUTLARI ========================
void printHelp() {
    Serial.println("KOMUTLAR:");
    Serial.println("  PING    -> PONG + uptime");
    Serial.println("  STATUS  -> tek satir JSON durum");
    Serial.println("  WIFI    -> ag detayi");
    Serial.println("  IP      -> sadece IP");
    Serial.println("  SCAN    -> cevredeki Wi-Fi aglari (~2-3 sn)");
    Serial.println("  REBOOT  -> cihazi yeniden baslat");
    Serial.println("  HELP    -> bu liste");
}

void printStatus() {
    String s = String("{\"wifi\":\"") + (wifiConnected() ? "bagli" : "yok") + "\","
             + "\"ssid\":\"" + String(WIFI_SSID) + "\","
             + "\"ip\":\"" + (wifiConnected() ? WiFi.localIP().toString() : "0.0.0.0") + "\","
             + "\"rssi\":" + String(wifiConnected() ? WiFi.RSSI() : 0) + ","
             + "\"gateway\":\"" + SERVER_URL + "\","
             + "\"heap\":" + String(freeHeap()) + ","
             + "\"uptime_s\":" + String((millis() - bootMs) / 1000) + ","
             + "\"http_ok\":" + String(httpOkCount) + ","
             + "\"http_fail\":" + String(httpFailCount) + ","
             + "\"chip\":\"" + chipId() + "\"}";
    Serial.println(s);
}

void printWifi() {
    if (!wifiConnected()) {
        Serial.println("Wi-Fi: YOK (hotspot kontrol: SUNUM_WIFI / 12345678)");
        return;
    }
    Serial.println("--- Wi-Fi ---");
    Serial.print("SSID     : "); Serial.println(WIFI_SSID);
    Serial.print("IP       : "); Serial.println(WiFi.localIP().toString());
    Serial.print("RSSI     : "); Serial.print(WiFi.RSSI()); Serial.println(" dBm");
    Serial.print("Gateway  : "); Serial.println(WiFi.gatewayIP().toString());
    Serial.print("DNS      : "); Serial.println(WiFi.dnsIP().toString());
    Serial.print("MAC      : "); Serial.println(WiFi.macAddress());
    Serial.print("Sinyal   : "); Serial.print((WiFi.RSSI() + 100) * 2); Serial.println("%");
}

void doScan() {
    Serial.println("Taranıyor...");
    int n = WiFi.scanNetworks();
    if (n <= 0) {
        Serial.println("Ag bulunamadi");
        return;
    }
    Serial.printf("%d ag bulundu:\n", n);
    for (int i = 0; i < n; i++) {
        Serial.printf("  %2d. %-24s %3d dBm  %s\n", i + 1,
                      WiFi.SSID(i).c_str(), WiFi.RSSI(i),
                      (WiFi.encryptionType(i) == ENC_TYPE_NONE) ? "ACIK" : "Sifreli");
    }
    WiFi.scanDelete();
}

void handleCommand(String cmd) {
    cmd.trim();
    cmd.toUpperCase();
    if (cmd.length() == 0) return;

    if (cmd == "PING") {
        Serial.printf("PONG uptime=%us heap=%u\n",
                      (millis() - bootMs) / 1000, freeHeap());
    } else if (cmd == "STATUS") {
        printStatus();
    } else if (cmd == "WIFI") {
        printWifi();
    } else if (cmd == "IP") {
        Serial.println(wifiConnected() ? WiFi.localIP().toString() : "0.0.0.0");
    } else if (cmd == "SCAN") {
        doScan();
    } else if (cmd == "REBOOT") {
        Serial.println("Yeniden baslatiliyor...");
        delay(200);
        ESP.restart();
    } else if (cmd == "HELP" || cmd == "?") {
        printHelp();
    } else {
        Serial.print("Bilinmeyen komut: ");
        Serial.print(cmd);
        Serial.println("  (HELP yazin)");
    }
}

void pollSerial() {
    while (Serial.available() > 0) {
        char c = (char)Serial.read();
        if (c == '\n' || c == '\r') {
            if (serialLine.length() > 0) {
                handleCommand(serialLine);
                serialLine = "";
            }
        } else {
            serialLine += c;
            if (serialLine.length() > 80) serialLine = "";  // taşma koruması
        }
    }
}

// ======================== 6. SETUP / LOOP ========================
void setup() {
    Serial.begin(115200);
    delay(300);
    bootMs = millis();

    Serial.println();
    Serial.println("=== MODEMCU v3 SISTEM KONTROL ===");
    Serial.print("Chip     : "); Serial.println(chipId());
    Serial.print("Gateway  : "); Serial.println(SERVER_URL);
    Serial.println("Komut    : HELP yazin");

    connectWifi();
    printStatus();
    Serial.println("--- canli akis basliyor (TLM/SYS her 2 sn) ---");
}

void loop() {
    pollSerial();

    if ((millis() - lastHeartbeatMs) >= HEARTBEAT_MS) {
        lastHeartbeatMs = millis();
        if (!wifiConnected() && (millis() - lastWifiAttemptMs) >= WIFI_RETRY_MS) {
            connectWifi();  // 30 sn'de bir tekrar dene; sirasinda pollSerial calisir
        }
        sendHeartbeat();
    }
}
