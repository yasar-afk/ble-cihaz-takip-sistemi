"""
HASTANE BLE ODA-KAPI SUNUM SUNUCUSU (Masa PC + Kapı ESP32-C3 + JDY-23 Tag)

Görevleri:
  1. HTTP Sunucu (Port 8000):
     - sunum_ekrani.html arayüzünü sunar (http://localhost:8000/)
     - Kapıdaki ESP32-C3'ten gelen /api/gateway_telemetry paketlerini alır
     - Arayüzün okuduğu /api/state bilgisini ve /api/tag_rename, /api/simulate uçlarını sunar
  2. İsteğe Bağlı Bilgisayar Bluetooth Tarayıcısı (bleak kuruluysa):
     - Bilgisayarın kendi Bluetooth'u ile masadan JDY-23 sinyallerini okur ("PC-ODA")
     - bleak yoksa veya Bluetooth kapalıysa hata vermeden sadece ESP32-C3 + Simülasyon ile çalışır.
  3. İsteğe Bağlı USB Seri Yedek Kanal (--serial COMx | auto, pyserial kuruluysa):
     - ESP Wi-Fi/hotspot ile gönderemese bile USB üzerinden 'TLM ' önekli JSON alır
     - Aynı ingest yolunu kullanır; Wi-Fi ana mod, seri yedek moddur.
  4. Akıllı Kapı Çıkış Durum Makinesi:
     - ODADA (Güvenli) -> KAPIDA (Uyarı) -> ODADAN_CIKTI (Kritik Alarm)
"""

import asyncio
import json
import math
import re
import socket
import subprocess
import threading
import time
from datetime import datetime
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from pathlib import Path
from urllib.parse import urlparse

try:
    from bleak import BleakScanner
    BLEAK_AVAILABLE = True
except ImportError:
    BLEAK_AVAILABLE = False

try:
    import serial
    from serial.tools import list_ports
    PYSERIAL_AVAILABLE = True
except ImportError:
    PYSERIAL_AVAILABLE = False

BASE_DIR = Path(__file__).resolve().parent
CONFIG_FILE = BASE_DIR / "tags_config.json"

# ======================== KALİBRASYON VE ZAMAN SABİTLERİ ========================
DEFAULT_CONFIG = {
    "door_threshold_dbm": -62.0,  # Kapıdaki ESP32-C3 bu değerden güçlü okuyunca "KAPIDA"
    "exit_weak_dbm": -76.0,       # Kapıdan geçtikten sonra bu değerin altına inerse çıkış sayılır
    "corridor_threshold_dbm": -68.0,  # Opsiyonel GW-KORIDOR alıcısı bu değerde anında alarm verir
    "hysteresis_dbm": 6.0,        # Masa <-> Kapı geçişinde zıplamayı önleyen fark
    "door_confirm_count": 2,      # KAPIDA geçişi için ardışık paket sayısı (zıplama önler)
    "room_confirm_count": 3,      # ODADA dönüşü için ardışık paket sayısı
    "rssi_1m": {
        "PC-ODA": -59.0,
        "GW-KAPI": -62.0,
        "GW-TELEFON": -59.0,
        "GW-KORIDOR": -62.0,
    },
    "room_w": 6.0,
    "room_h": 5.0,
    "gateway_positions": {
        "PC-ODA": [0.4, 0.4],
        "GW-KAPI": [5.6, 0.4],
        "GW-TELEFON": [3.0, 4.6],
    },
    "c3_rssi_1m": -60.0,
    "path_loss_n": 2.4,
    "labels": {},                 # {"AA:BB:CC:DD:EE:FF": "Defibrilatör #01"}
}

RSSI_TTL_SEC = 4.5          # Bu süreden eski RSSI ölçümü bayat sayılır
EXIT_SILENCE_SEC = 2.8      # Kapıdan geçip bu kadar sn duyulmazsa "ODADAN_CIKTI"
SIGNAL_LOST_SEC = 12.0      # Kapıya hiç gitmeden bu kadar sn kesilirse "SINYAL_YOK"
GATEWAY_ONLINE_SEC = 5.0    # Son 5 sn'de heartbeat geldiyse gateway çevrimiçi


# ======================== YARDIMCI SINIFLAR ========================
class KalmanFilter1D:
    def __init__(self, q: float = 0.08, r: float = 1.6):
        self.q = q
        self.r = r
        self.estimate = None
        self.error_cov = 1.0

    def update(self, measurement: float) -> float:
        if self.estimate is None:
            self.estimate = measurement
            return round(self.estimate, 1)
        self.error_cov += self.q
        k = self.error_cov / (self.error_cov + self.r)
        self.estimate = self.estimate + k * (measurement - self.estimate)
        self.error_cov = (1.0 - k) * self.error_cov
        return round(self.estimate, 1)


def rssi_to_distance(rssi: float, rssi_1m: float, n: float = 2.4) -> float:
    exp = (rssi_1m - rssi) / (10.0 * n)
    return round(max(0.20, min(math.pow(10.0, exp), 25.0)), 2)


def trilaterate_3gw(anchors: list):
    """En az 3 sabit alıcı [(x, y, d), ...] ile 2B (X, Y) konumunu hesaplar."""
    if len(anchors) < 3:
        return None
    (x1, y1, d1), (x2, y2, d2), (x3, y3, d3) = anchors[:3]
    a11, a12 = 2.0 * (x2 - x1), 2.0 * (y2 - y1)
    b1 = (d1 ** 2 - d2 ** 2) - (x1 ** 2 - x2 ** 2) - (y1 ** 2 - y2 ** 2)
    a21, a22 = 2.0 * (x3 - x1), 2.0 * (y3 - y1)
    b2 = (d1 ** 2 - d3 ** 2) - (x1 ** 2 - x3 ** 2) - (y1 ** 2 - y3 ** 2)
    det = a11 * a22 - a12 * a21
    if abs(det) < 1e-5:
        return None
    ex = (b1 * a22 - b2 * a12) / det
    ey = (a11 * b2 - a21 * b1) / det
    return ex, ey


def load_config() -> dict:
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    if CONFIG_FILE.is_file():
        try:
            saved = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
            for k, v in saved.items():
                if isinstance(v, dict) and isinstance(cfg.get(k), dict):
                    cfg[k].update(v)
                else:
                    cfg[k] = v
        except Exception:
            pass
    return cfg


def save_config(cfg: dict) -> None:
    CONFIG_FILE.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")


# ======================== PAYLAŞILAN SİSTEM DURUMU ========================
state_lock = threading.Lock()
app_config = load_config()
kalman_bank = {}  # (gw_id, mac) -> KalmanFilter1D
gateway_last_seen = {}  # {"GW-KAPI": mono_ts, "PC-ODA": mono_ts}
pc_ble_status = {
    "available": BLEAK_AVAILABLE,
    "running": False,
    "error": None if BLEAK_AVAILABLE else "bleak paketi kurulu değil (opsiyonel: pip install bleak)",
}
tags_store = {}   # mac -> dict
event_log = []    # son 30 olay
c3_pc_kalman = KalmanFilter1D(q=0.08, r=1.6)
c3_pc_link = {
    "mac": None,
    "raw_rssi": None,
    "kalman_rssi": None,
    "last_seen_ts": 0.0,
}


def add_event(level: str, mac: str, label: str, message: str) -> None:
    ts_str = datetime.now().strftime("%H:%M:%S")
    event_log.insert(0, {
        "time": ts_str,
        "level": level,  # info | warn | alarm | ok
        "mac": mac,
        "label": label,
        "message": message,
    })
    del event_log[30:]


def _ensure_tag(mac: str, raw_name: str = "JDY-23") -> dict:
    mac = mac.strip().upper()
    if mac not in tags_store:
        idx = len(tags_store) + 1
        default_label = app_config["labels"].get(mac) or f"Etiket #{idx} ({raw_name})"
        tags_store[mac] = {
            "mac": mac,
            "raw_name": raw_name,
            "label": default_label,
            "readings": {},        # gw_id -> {"rssi": float, "raw": int, "ts": float}
            "state": "ODADA",      # ODADA | KAPIDA | ODADAN_CIKTI | SINYAL_YOK
            "was_at_door": False,
            "last_door_ts": 0.0,
            "door_streak": 0,
            "room_streak": 0,
            "last_any_seen_ts": time.monotonic(),
            "simulated": False,
        }
        add_event("info", mac, default_label, "Yeni BLE etiketi algılandı")
    elif raw_name and raw_name != "JDY-23":
        tags_store[mac]["raw_name"] = raw_name
    if mac in app_config["labels"]:
        tags_store[mac]["label"] = app_config["labels"][mac]
    return tags_store[mac]


def ingest_reading(gw_id: str, mac: str, raw_name: str, rssi: float, pre_filtered: bool = False) -> None:
    now = time.monotonic()
    with state_lock:
        gateway_last_seen[gw_id] = now
        tag = _ensure_tag(mac, raw_name)
        tag["last_any_seen_ts"] = now
        if pre_filtered:
            smoothed = round(float(rssi), 1)
        else:
            key = (gw_id, tag["mac"])
            if key not in kalman_bank:
                kalman_bank[key] = KalmanFilter1D()
            smoothed = kalman_bank[key].update(float(rssi))

        tag["readings"][gw_id] = {
            "rssi": smoothed,
            "raw": int(round(rssi)),
            "ts": now,
        }
        evaluate_tag_locked(tag, now, on_new_sample=True)


def evaluate_tag_locked(tag: dict, now: float, on_new_sample: bool = False) -> None:
    if tag.get("simulated"):
        return

    door_thr = float(app_config.get("door_threshold_dbm", -62.0))
    exit_weak = float(app_config.get("exit_weak_dbm", -76.0))
    corr_thr = float(app_config.get("corridor_threshold_dbm", -68.0))
    hyst = float(app_config.get("hysteresis_dbm", 6.0))
    door_need = int(app_config.get("door_confirm_count", 2))
    room_need = int(app_config.get("room_confirm_count", 3))

    pc_rec = tag["readings"].get("PC-ODA")
    door_rec = tag["readings"].get("GW-KAPI")
    phone_rec = tag["readings"].get("GW-TELEFON")
    corr_rec = tag["readings"].get("GW-KORIDOR")

    pc_fresh = pc_rec is not None and (now - pc_rec["ts"]) <= RSSI_TTL_SEC
    door_fresh = door_rec is not None and (now - door_rec["ts"]) <= RSSI_TTL_SEC
    phone_fresh = phone_rec is not None and (now - phone_rec["ts"]) <= RSSI_TTL_SEC
    corr_fresh = corr_rec is not None and (now - corr_rec["ts"]) <= RSSI_TTL_SEC

    pc_rssi = pc_rec["rssi"] if pc_fresh else None
    door_rssi = door_rec["rssi"] if door_fresh else None
    phone_rssi = phone_rec["rssi"] if phone_fresh else None
    corr_rssi = corr_rec["rssi"] if corr_fresh else None
    room_rssi_list = [r for r in (pc_rssi, phone_rssi) if r is not None]
    room_rssi = max(room_rssi_list) if room_rssi_list else None

    pc_gw_online = (now - gateway_last_seen.get("PC-ODA", 0.0)) <= GATEWAY_ONLINE_SEC
    phone_gw_online = (now - gateway_last_seen.get("GW-TELEFON", 0.0)) <= GATEWAY_ONLINE_SEC
    room_gw_online = pc_gw_online or phone_gw_online
    prev_state = tag["state"]
    new_state = prev_state

    # 0) Opsiyonel GW-KORIDOR (kapı dışı) alıcısı güçlüyse sıfır gecikmeyle çıkış alarmı
    if corr_fresh and corr_rssi >= corr_thr and (room_rssi is None or corr_rssi >= room_rssi):
        new_state = "ODADAN_CIKTI"
        tag["was_at_door"] = True
        tag["door_streak"] = 0
        tag["room_streak"] = 0

    # 1) Oda alıcısı (PC/Telefon) ve kapı alıcısı birlikte canlı görüyorsa (debounced)
    elif room_rssi is not None and door_fresh:
        is_door_hit = (door_rssi >= door_thr) or ((door_rssi - room_rssi) >= hyst)
        is_room_hit = ((room_rssi - door_rssi) >= 5.0) or (room_rssi >= -65.0 and door_rssi < (door_thr - 5.0))
        if on_new_sample:
            if is_door_hit:
                tag["door_streak"] = tag.get("door_streak", 0) + 1
                tag["room_streak"] = 0
                if tag["door_streak"] >= door_need:
                    new_state = "KAPIDA"
                    tag["was_at_door"] = True
                    tag["last_door_ts"] = now
            elif is_room_hit:
                tag["room_streak"] = tag.get("room_streak", 0) + 1
                tag["door_streak"] = 0
                if prev_state == "ODADA" or tag["room_streak"] >= room_need:
                    if prev_state != "ODADAN_CIKTI" or room_rssi >= -68.0:
                        new_state = "ODADA"
                        tag["was_at_door"] = False

    elif door_fresh and room_rssi is None:
        if on_new_sample:
            if door_rssi >= door_thr:
                tag["door_streak"] = tag.get("door_streak", 0) + 1
                tag["room_streak"] = 0
                if tag["door_streak"] >= door_need:
                    new_state = "KAPIDA"
                    tag["was_at_door"] = True
                    tag["last_door_ts"] = now
            elif tag["was_at_door"] and door_rssi <= exit_weak:
                new_state = "ODADAN_CIKTI"
            elif not room_gw_online and prev_state != "ODADAN_CIKTI" and door_rssi < (door_thr - 4.0):
                tag["room_streak"] = tag.get("room_streak", 0) + 1
                tag["door_streak"] = 0
                if prev_state == "ODADA" or tag["room_streak"] >= room_need:
                    new_state = "ODADA"

    elif room_rssi is not None and not door_fresh:
        if on_new_sample and room_rssi >= -72.0:
            tag["room_streak"] = tag.get("room_streak", 0) + 1
            tag["door_streak"] = 0
            if prev_state == "ODADA" or tag["room_streak"] >= 2:
                new_state = "ODADA"
                tag["was_at_door"] = False

    else:
        # Hiçbir alıcı şu an duymuyor
        silence_sec = now - tag["last_any_seen_ts"]
        recent_door = tag["was_at_door"] and (now - tag["last_door_ts"]) <= 20.0
        if prev_state == "ODADAN_CIKTI":
            new_state = "ODADAN_CIKTI"
        elif recent_door and silence_sec >= EXIT_SILENCE_SEC:
            new_state = "ODADAN_CIKTI"
        elif silence_sec >= SIGNAL_LOST_SEC:
            new_state = "SINYAL_YOK"

    if new_state != prev_state:
        tag["state"] = new_state
        if new_state == "KAPIDA":
            add_event("warn", tag["mac"], tag["label"],
                      f"Kapı eşiğine yaklaştı (Kapı: {door_rssi if door_rssi is not None else '?'} dBm)")
        elif new_state == "ODADAN_CIKTI":
            add_event("alarm", tag["mac"], tag["label"],
                      "KRİTİK ALARM: Cihaz kapıdan geçip odadan çıktı!")
        elif new_state == "ODADA":
            add_event("ok", tag["mac"], tag["label"], "Oda içinde güvenli bölgeye döndü")
        elif new_state == "SINYAL_YOK":
            add_event("info", tag["mac"], tag["label"], "Sinyal alınamıyor (pil veya mesafe kontrolü)")


def build_state_snapshot() -> dict:
    now = time.monotonic()
    with state_lock:
        for tag in tags_store.values():
            evaluate_tag_locked(tag, now)

        n_loss = float(app_config.get("path_loss_n", 2.4))
        rssi_1m_map = app_config.get("rssi_1m", DEFAULT_CONFIG["rssi_1m"])
        room_w = float(app_config.get("room_w", 6.0))
        room_h = float(app_config.get("room_h", 5.0))
        gw_pos = app_config.get("gateway_positions", DEFAULT_CONFIG["gateway_positions"])

        gateways = {}
        # Sabit üçlü + kalp atan diğer gateway'ler (ör. GW-SISTEM/ModemCU)
        for gw_id in sorted(set(("PC-ODA", "GW-KAPI", "GW-TELEFON")) | set(gateway_last_seen)):
            last_ts = gateway_last_seen.get(gw_id, 0.0)
            age = round(now - last_ts, 1) if last_ts > 0 else None
            gateways[gw_id] = {
                "online": last_ts > 0 and (now - last_ts) <= GATEWAY_ONLINE_SEC,
                "last_seen_sec": age,
            }

        tags_out = []
        for tag in tags_store.values():
            pc_rec = tag["readings"].get("PC-ODA")
            door_rec = tag["readings"].get("GW-KAPI")
            phone_rec = tag["readings"].get("GW-TELEFON")

            is_sim = tag.get("simulated", False)
            pc_fresh = pc_rec is not None and (is_sim or (now - pc_rec["ts"]) <= RSSI_TTL_SEC)
            door_fresh = door_rec is not None and (is_sim or (now - door_rec["ts"]) <= RSSI_TTL_SEC)
            phone_fresh = phone_rec is not None and (is_sim or (now - phone_rec["ts"]) <= RSSI_TTL_SEC)

            pc_rssi = pc_rec["rssi"] if pc_fresh else None
            door_rssi = door_rec["rssi"] if door_fresh else None
            phone_rssi = phone_rec["rssi"] if phone_fresh else None

            pc_dist = rssi_to_distance(pc_rssi, float(rssi_1m_map.get("PC-ODA", -59.0)), n_loss) if pc_rssi is not None else None
            door_dist = rssi_to_distance(door_rssi, float(rssi_1m_map.get("GW-KAPI", -62.0)), n_loss) if door_rssi is not None else None
            phone_dist = rssi_to_distance(phone_rssi, float(rssi_1m_map.get("GW-TELEFON", -59.0)), n_loss) if phone_rssi is not None else None

            xm = None
            ym = None
            trilaterated = False
            if pc_dist is not None and door_dist is not None and phone_dist is not None:
                anchors = [
                    (gw_pos["PC-ODA"][0], gw_pos["PC-ODA"][1], pc_dist),
                    (gw_pos["GW-KAPI"][0], gw_pos["GW-KAPI"][1], door_dist),
                    (gw_pos["GW-TELEFON"][0], gw_pos["GW-TELEFON"][1], phone_dist),
                ]
                coords = trilaterate_3gw(anchors)
                if coords is not None:
                    xm = round(max(0.0, min(coords[0], room_w)), 2)
                    ym = round(max(0.0, min(coords[1], room_h)), 2)
                    trilaterated = True

            tags_out.append({
                "mac": tag["mac"],
                "raw_name": tag["raw_name"],
                "label": tag["label"],
                "state": tag["state"],
                "simulated": tag.get("simulated", False),
                "pc_rssi": pc_rssi,
                "pc_dist": pc_dist,
                "door_rssi": door_rssi,
                "door_dist": door_dist,
                "phone_rssi": phone_rssi,
                "phone_dist": phone_dist,
                "xm": xm,
                "ym": ym,
                "trilaterated": trilaterated,
                "last_seen_sec": round(now - tag["last_any_seen_ts"], 1),
            })

        c3_ts = c3_pc_link.get("last_seen_ts", 0.0)
        c3_age = round(now - c3_ts, 1) if c3_ts > 0 else None
        c3_active = c3_ts > 0 and (now - c3_ts) <= RSSI_TTL_SEC
        c3_k_rssi = c3_pc_link["kalman_rssi"] if c3_active else None
        c3_rssi_1m = float(app_config.get("c3_rssi_1m", -60.0))
        c3_dist = rssi_to_distance(c3_k_rssi, c3_rssi_1m, n_loss) if c3_k_rssi is not None else None

        return {
            "gateways": gateways,
            "pc_ble": pc_ble_status,
            "room": {
                "w": room_w,
                "h": room_h,
                "gateway_positions": gw_pos,
            },
            "rssi_1m": rssi_1m_map,
            "c3_pc_link": {
                "active": c3_active,
                "mac": c3_pc_link.get("mac"),
                "raw_rssi": c3_pc_link.get("raw_rssi") if c3_active else None,
                "kalman_rssi": c3_k_rssi,
                "distance_m": c3_dist,
                "rssi_1m": c3_rssi_1m,
                "last_seen_sec": c3_age,
            },
            "config": {
                "door_threshold_dbm": app_config.get("door_threshold_dbm", -62.0),
                "exit_weak_dbm": app_config.get("exit_weak_dbm", -76.0),
            },
            "tags": tags_out,
            "events": event_log[:15],
        }


# ======================== PC BLUETOOTH TARAYICI (BLEAK) ========================
def _is_target_name(name: str) -> bool:
    if not name:
        return False
    u = name.upper()
    return ("JDY" in u) or ("TAG" in u) or ("HASTANE" in u)


async def _pc_ble_loop() -> None:
    def on_detect(device, adv_data):
        name = (adv_data.local_name or device.name or "").strip()
        mac = device.address.strip().upper()
        rssi = adv_data.rssi if adv_data and adv_data.rssi is not None else None
        if rssi is None:
            return
        if "GW-KAPI" in name.upper():
            now = time.monotonic()
            with state_lock:
                gateway_last_seen["PC-ODA"] = now
                smoothed = c3_pc_kalman.update(float(rssi))
                c3_pc_link["mac"] = mac
                c3_pc_link["raw_rssi"] = int(round(rssi))
                c3_pc_link["kalman_rssi"] = smoothed
                c3_pc_link["last_seen_ts"] = now
            return
        if _is_target_name(name) or mac in tags_store or mac in app_config.get("labels", {}):
            ingest_reading("PC-ODA", mac, name or "JDY-23", float(rssi), pre_filtered=False)

    while True:
        try:
            scanner = BleakScanner(detection_callback=on_detect)
            await scanner.start()
            pc_ble_status["running"] = True
            pc_ble_status["error"] = None
            while True:
                with state_lock:
                    gateway_last_seen["PC-ODA"] = time.monotonic()
                await asyncio.sleep(1.5)
        except Exception as exc:
            pc_ble_status["running"] = False
            pc_ble_status["error"] = f"PC Bluetooth kapalı veya erişilemiyor ({exc})"
            await asyncio.sleep(4.0)


def start_pc_ble_thread() -> None:
    if not BLEAK_AVAILABLE:
        print("[PC-BLE] 'bleak' kurulu değil -> Sadece Kapı ESP32-C3 + Simülasyon aktif.")
        print("         Bilgisayar Bluetooth'unu da kullanmak için: pip install bleak")
        return

    def runner():
        asyncio.run(_pc_ble_loop())

    t = threading.Thread(target=runner, daemon=True)
    t.start()
    print("[PC-BLE] Bilgisayar Bluetooth tarayıcısı başlatıldı.")


# ======================== ESP SERİ TELEMETRİ (USB YEDEK KANAL) ========================
# ESP, 'TLM ' önekli tek satırlık JSON basar (esp32_kapi_gateway.ino -> emitSerialTelemetry).
# Wi-Fi/hotspot çalışmadığında bu kanal devreye girer: --serial COMx veya --serial auto

def handle_gateway_payload(body: dict) -> int:
    """ESP telemetri paketini işler — HTTP POST ve seri hat bu ortak yolu kullanır."""
    gw_id = body.get("gateway_id", "GW-KAPI")
    tags = body.get("tags", [])
    with state_lock:
        gateway_last_seen[gw_id] = time.monotonic()  # tags==[] olsa da heartbeat
    for item in tags:
        mac = item.get("mac", "")
        if not mac:
            continue
        name = item.get("name", "JDY-23")
        rssi = item.get("kalman_rssi", item.get("raw_rssi", -65.0))
        ingest_reading(gw_id, mac, name, float(rssi), pre_filtered=True)
    return len(tags)


def _resolve_serial_port(spec: str) -> str:
    if spec.lower() != "auto":
        return spec.upper()
    candidates = []
    for p in list_ports.comports():
        desc = f"{p.description} {p.manufacturer} {p.device}".upper()
        # ESP32-C3 native USB 0x303A, CH340 0x1A86, CP210x 0x10C4, FTDI 0x0403
        if p.vid in (0x303A, 0x1A86, 0x10C4, 0x0403) or any(
                k in desc for k in ("USB", "CH340", "CP210", "SERIAL", "UART")):
            candidates.append(p.device)
    if not candidates:
        raise RuntimeError("Seri port bulunamadı — Aygıt Yöneticisi'nden COM numarasını bulup --serial COMx ile verin")
    print(f"[SERIAL] auto -> {candidates[0]}")
    return candidates[0]


def _serial_loop(port_spec: str) -> None:
    port = _resolve_serial_port(port_spec)
    with serial.Serial(port, 115200, timeout=1) as ser:
        print(f"[SERIAL] {port} açıldı (115200) — ESP telemetri bekleniyor…")
        buf = b""
        while True:
            buf += ser.read(256)
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                s = line.decode("utf-8", "replace").strip()
                if not s.startswith("TLM "):
                    continue  # debug basımlarını atla
                try:
                    payload = json.loads(s[4:])
                except json.JSONDecodeError:
                    continue
                n = handle_gateway_payload(payload)
                print(f"[SERIAL] telemetri: {payload.get('gateway_id')} etiket={n}")


def start_serial_thread(port_spec: str) -> None:
    if not PYSERIAL_AVAILABLE:
        print("[SERIAL] 'pyserial' kurulu değil — seri yedek kanal devre dışı.")
        print("         Kurmak için: pip install pyserial")
        return

    def runner():
        while True:
            try:
                _serial_loop(port_spec)
            except Exception as exc:
                print(f"[SERIAL] Hata ({exc}) — 3 sn sonra yeniden denenecek.")
                print("         İpucu: Arduino Serial Monitor açık olabilir (onu kapatın),")
                print("         doğru COM portu için: Aygıt Yöneticisi -> Bağlantılar (COMxx)")
                time.sleep(3.0)

    t = threading.Thread(target=runner, daemon=True)
    t.start()
    print(f"[SERIAL] USB seri telemetri başlatıldı ({port_spec}).")


# ======================== HTTP API SUNUCUSU ========================
class DemoHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(BASE_DIR), **kwargs)

    def log_message(self, format, *args):
        # Konsolu gereksiz GET /api/state satırlarıyla doldurma
        if args and "/api/state" in str(args[0]):
            return
        super().log_message(format, *args)

    def _read_json(self) -> dict:
        length = int(self.headers.get("Content-Length", 0))
        if length <= 0:
            return {}
        return json.loads(self.rfile.read(length).decode("utf-8"))

    def _send_json(self, data: dict, status: int = 200) -> None:
        payload = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()
        self.wfile.write(payload)

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def do_GET(self):
        parsed = urlparse(self.path)
        if parsed.path == "/":
            self.path = "/sunum_ekrani.html"
            return super().do_GET()
        if parsed.path == "/api/state":
            return self._send_json(build_state_snapshot())
        return super().do_GET()

    def do_POST(self):
        parsed = urlparse(self.path)
        try:
            body = self._read_json()
        except Exception as exc:
            return self._send_json({"ok": False, "error": str(exc)}, status=400)

        if parsed.path == "/api/gateway_telemetry":
            return self._send_json({"ok": True, "received": handle_gateway_payload(body)})

        if parsed.path == "/api/tag_rename":
            mac = str(body.get("mac", "")).strip().upper()
            label = str(body.get("label", "")).strip()
            if not mac or not label:
                return self._send_json({"ok": False, "error": "mac ve label gerekli"}, status=400)
            with state_lock:
                app_config["labels"][mac] = label
                save_config(app_config)
                if mac in tags_store:
                    tags_store[mac]["label"] = label
                add_event("info", mac, label, f"Etiket adı '{label}' olarak güncellendi")
            return self._send_json({"ok": True})

        if parsed.path == "/api/reset_alarm":
            mac = str(body.get("mac", "")).strip().upper()
            now = time.monotonic()
            with state_lock:
                targets = [tags_store[mac]] if (mac and mac in tags_store) else list(tags_store.values())
                for tag in targets:
                    tag["state"] = "ODADA"
                    tag["was_at_door"] = False
                    tag["last_any_seen_ts"] = now
                    add_event("ok", tag["mac"], tag["label"], "Durum sıfırlandı -> ODADA")
            return self._send_json({"ok": True})

        if parsed.path == "/api/config":
            with state_lock:
                if "door_threshold_dbm" in body:
                    app_config["door_threshold_dbm"] = float(body["door_threshold_dbm"])
                if "exit_weak_dbm" in body:
                    app_config["exit_weak_dbm"] = float(body["exit_weak_dbm"])
                save_config(app_config)
            return self._send_json({"ok": True, "config": app_config})

        if parsed.path == "/api/room_config":
            with state_lock:
                rw = max(2.0, min(float(body.get("room_w", app_config.get("room_w", 6.0))), 30.0))
                rh = max(2.0, min(float(body.get("room_h", app_config.get("room_h", 5.0))), 30.0))
                app_config["room_w"] = round(rw, 2)
                app_config["room_h"] = round(rh, 2)
                if isinstance(body.get("gateway_positions"), dict):
                    pos_map = app_config.setdefault("gateway_positions", {})
                    for gw_k, coords in body["gateway_positions"].items():
                        if isinstance(coords, (list, tuple)) and len(coords) >= 2:
                            gx = round(max(0.1, min(float(coords[0]), rw - 0.1)), 2)
                            gy = round(max(0.1, min(float(coords[1]), rh - 0.1)), 2)
                            pos_map[gw_k] = [gx, gy]
                save_config(app_config)
            return self._send_json({"ok": True, "room_w": app_config["room_w"], "room_h": app_config["room_h"], "gateway_positions": app_config["gateway_positions"]})

        if parsed.path == "/api/calibrate_gateway":
            gw_id = str(body.get("gateway_id", "")).strip()
            target_mac = str(body.get("mac", "")).strip().upper()
            if gw_id not in ("PC-ODA", "GW-KAPI", "GW-TELEFON", "GW-KORIDOR"):
                return self._send_json({"ok": False, "error": "Gecersiz gateway_id"}, status=400)
            now = time.monotonic()
            with state_lock:
                chosen = None
                if target_mac and target_mac in tags_store:
                    rec = tags_store[target_mac]["readings"].get(gw_id)
                    if rec and (now - rec["ts"]) <= RSSI_TTL_SEC:
                        chosen = float(rec["rssi"])
                else:
                    for t in tags_store.values():
                        rec = t["readings"].get(gw_id)
                        if rec and (now - rec["ts"]) <= RSSI_TTL_SEC:
                            chosen = float(rec["rssi"])
                            break
                if chosen is None:
                    return self._send_json({"ok": False, "error": f"{gw_id} son 4 sn icinde etiket gormedi"}, status=400)
                app_config.setdefault("rssi_1m", {})[gw_id] = round(chosen, 1)
                save_config(app_config)
                add_event("info", gw_id, gw_id, f"1m referans sinyali {app_config['rssi_1m'][gw_id]} dBm kalibre edildi")
            return self._send_json({"ok": True, "gateway_id": gw_id, "rssi_1m": app_config["rssi_1m"][gw_id]})

        if parsed.path == "/api/c3_calibrate":
            with state_lock:
                if "rssi_1m" in body:
                    new_ref = float(body["rssi_1m"])
                elif c3_pc_link.get("kalman_rssi") is not None:
                    new_ref = float(c3_pc_link["kalman_rssi"])
                else:
                    return self._send_json({"ok": False, "error": "C3 henuz Bluetooth'tan duyulmadi"}, status=400)
                app_config["c3_rssi_1m"] = round(new_ref, 1)
                save_config(app_config)
                add_event("info", c3_pc_link.get("mac") or "GW-KAPI", "ESP32-C3 <-> PC",
                          f"1m referans sinyali {app_config['c3_rssi_1m']} dBm olarak kalibre edildi")
            return self._send_json({"ok": True, "c3_rssi_1m": app_config["c3_rssi_1m"]})

        if parsed.path == "/api/simulate":
            action = body.get("action", "ODADA")
            sim_mac = "SIM-JDY23-01"
            now = time.monotonic()
            with state_lock:
                if action == "CLEAR_SIM":
                    tags_store.pop(sim_mac, None)
                    return self._send_json({"ok": True})
                tag = _ensure_tag(sim_mac, "JDY-23 (Demo)")
                tag["simulated"] = True
                tag["last_any_seen_ts"] = now
                if action == "ODADA":
                    tag["readings"]["PC-ODA"] = {"rssi": -56.0, "raw": -56, "ts": now}
                    tag["readings"]["GW-KAPI"] = {"rssi": -74.0, "raw": -74, "ts": now}
                    tag["state"] = "ODADA"
                    tag["was_at_door"] = False
                    add_event("ok", sim_mac, tag["label"], "[Demo] Masada / Oda içinde")
                elif action == "KAPIDA":
                    tag["readings"]["PC-ODA"] = {"rssi": -72.0, "raw": -72, "ts": now}
                    tag["readings"]["GW-KAPI"] = {"rssi": -55.0, "raw": -55, "ts": now}
                    tag["state"] = "KAPIDA"
                    tag["was_at_door"] = True
                    tag["last_door_ts"] = now
                    add_event("warn", sim_mac, tag["label"], "[Demo] Kapı eşiğine yaklaştı (-55 dBm)")
                elif action == "ODADAN_CIKTI":
                    tag["readings"].pop("PC-ODA", None)
                    tag["readings"]["GW-KAPI"] = {"rssi": -84.0, "raw": -84, "ts": now}
                    tag["state"] = "ODADAN_CIKTI"
                    tag["was_at_door"] = True
                    add_event("alarm", sim_mac, tag["label"], "[Demo] KRİTİK ALARM: Kapıdan çıkıp koridora geçti!")
            return self._send_json({"ok": True})

        return self._send_json({"ok": False, "error": "Bilinmeyen endpoint"}, status=404)


def _local_ipv4s() -> list:
    ips = set()
    try:
        for ai in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ips.add(ai[4][0])
    except OSError:
        pass
    try:
        # Daha güvenilir liste: ipconfig çıktısını tara (hotspot IP'si için)
        # — bayt olarak al, yumuşak decode et (Türkçe Windows OEM kod sayfası hata verir)
        proc = subprocess.run(["ipconfig"], capture_output=True,
                              creationflags=subprocess.CREATE_NO_WINDOW, timeout=5)
        out = proc.stdout.decode("utf-8", errors="replace")
        # "IPv4 Address: x" (EN) veya "IPv4 Adresi . . . : x" (TR) biçimlerinin ikisi de tutar
        for m in re.findall(r"IPv4[^\r\n:]*:\s*([\d.]+)", out):
            ips.add(m)
    except Exception:
        pass
    return sorted(ips)


def start_udp_discovery_thread(http_port: int, udp_port: int = 8001) -> None:
    """ESP32-C3 ve Android uygulamasının IP bilmeden sunucuyu bulabilmesi için UDP yanıtlayıcı."""
    def loop():
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        try:
            sock.bind(("0.0.0.0", udp_port))
        except OSError as exc:
            print(f"[UDP-KESIF] Port {udp_port} acilamadi ({exc})")
            return
        reply = f"BLE_SERVER_OK|{http_port}".encode("utf-8")
        print(f"[UDP-KESIF] Otomatik sunucu kesfi aktif (UDP :{udp_port})")
        while True:
            try:
                data, addr = sock.recvfrom(256)
                if b"DISCOVER_BLE_SERVER" in data:
                    sock.sendto(reply, addr)
            except Exception:
                time.sleep(0.2)

    threading.Thread(target=loop, daemon=True).start()


def run_server(port: int = 8000, serial_port: str = None) -> None:
    start_pc_ble_thread()
    start_udp_discovery_thread(port, 8001)
    if serial_port:
        start_serial_thread(serial_port)

    ips = _local_ipv4s()
    hot_ip = "192.168.137.1"

    print("\n=== HASTANE BLE ODA-KAPI SUNUM SUNUCUSU ===")
    print(f"Yerel IP'ler : {', '.join(ips) if ips else '(bulunamadı)'}")
    if hot_ip in ips:
        print(f"              {hot_ip} GÖRÜNÜYOR — hotspot modu hazır.")
    else:
        print(f"              UYARI: {hot_ip} görünmüyor — Windows mobil hotspot")
        print("              AÇIK DEĞİL veya IP farklı. ESP şu an Wi-Fi ile bağlanamaz!")
    print(f"Arayuz      : http://localhost:{port}/")
    print(f"ESP URL     : http://{hot_ip}:{port}/api/gateway_telemetry")
    print("[KONTROL LISTESI]")
    print(" [ ] Windows hotspot açık (SUNUM_WIFI / 12345678)")
    print(f" [ ] PC hotspot IP'si {hot_ip} (değilse hotspot'u yeniden açın)")
    print(" [ ] Firewall 8000 portu açık (README'deki netsh komutu)")
    print(" [ ] ESP yüklü ve USB takılı  (yedek: --serial COMx)")
    print(f" [ ] Tarayıcı: http://localhost:{port}/")
    print("Durdurmak için Ctrl+C.\n")

    ThreadingHTTPServer(("0.0.0.0", port), DemoHandler).serve_forever()


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Hastane BLE oda-kapi sunum sunucusu")
    parser.add_argument("--port", type=int, default=8000, help="HTTP portu (varsayılan: 8000)")
    parser.add_argument("--serial", metavar="COMx|auto", default=None,
                        help="ESP USB seri telemetri portu, ör. COM3 veya auto")
    args = parser.parse_args()
    run_server(args.port, args.serial)
