"""
HASTANE VARLIK VE BLE KONUMLANDIRMA SİSTEMİ
Merkezi Backend Sunucusu (Python Standard / FastAPI Uyumlu Hibrit Sunucu)
Hem gerçek ESP32 Gateway HTTP POST paketlerini hem de Canlı Web Simülasyonunu yönetir.
"""

import json
import sys
import time
from http.server import HTTPServer, SimpleHTTPRequestHandler
from pathlib import Path
from urllib.parse import urlparse

APP_DIR = Path(__file__).resolve().parent
FRONTEND_DIR = APP_DIR.parents[1] / "frontend"
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

from algorithms import KalmanFilter1D, rssi_to_distance, detect_zone_2gw, trilaterate_3gw

# Varsayılan Pilot Hastane Kat Planı Gateway Konumları (Metre Cinsinden X, Y)
GATEWAYS = {
    "GW-ROOM-101": {"name": "Yoğun Bakım-1 Kapısı", "zone": "ODA-101 (Yoğun Bakım)", "type": "ROOM", "x": 4.0, "y": 4.0},
    "GW-ROOM-102": {"name": "Ameliyathane-2 Kapısı", "zone": "ODA-102 (Ameliyathane)", "type": "ROOM", "x": 14.0, "y": 4.0},
    "GW-CORRIDOR-01": {"name": "Ana Koridor Merkez", "zone": "KORİDOR-A", "type": "CORRIDOR", "x": 9.0, "y": 9.0},
    "GW-CHOKE-ELEV": {"name": "Asansör Holü Choke-Point", "zone": "ASANSÖR ÇIKIŞI (CHOKE-POINT)", "type": "CHOKEPOINT", "x": 18.0, "y": 11.0},
    "GW-CHOKE-EXIT": {"name": "Hastane Ana Çıkış Kapısı", "zone": "ANA ÇIKIŞ KAPISI (CHOKE-POINT)", "type": "CHOKEPOINT", "x": 22.0, "y": 14.0},
}

kalman_bank = {}
assets_state = {
    "TAG-DEFIB-01": {
        "id": "TAG-DEFIB-01",
        "name": "Zoll M-Series Defibrilatör #01",
        "assigned_room": "ODA-101 (Yoğun Bakım)",
        "current_zone": "ODA-101 (Yoğun Bakım)",
        "status": "GÜVENLİ",
        "battery_mv": 2990,
        "x": 4.2,
        "y": 3.8,
        "moving": False,
        "rssi_map": {"GW-ROOM-101": -55, "GW-ROOM-102": -79, "GW-CORRIDOR-01": -74}
    }
}


def process_telemetry(gateway_id: str, scans: list):
    """ESP32 Gateway'den veya Simülatörden gelen BLE tarama verisini işler."""
    gw_zones = {k: v["zone"] for k, v in GATEWAYS.items()}

    for scan in scans:
        tag_id = scan.get("tag_id", "TAG-DEFIB-01")
        raw_rssi = float(scan.get("rssi", -65))
        battery_mv = int(scan.get("battery_mv", 2980))
        moving = bool(scan.get("moving", False))

        key = (gateway_id, tag_id)
        if key not in kalman_bank:
            kalman_bank[key] = KalmanFilter1D()

        smoothed_rssi = kalman_bank[key].update(raw_rssi)

        if tag_id not in assets_state:
            assets_state[tag_id] = {
                "id": tag_id,
                "name": f"Tıbbi Cihaz ({tag_id})",
                "assigned_room": "ODA-101 (Yoğun Bakım)",
                "current_zone": "BİLİNMİYOR",
                "status": "GÜVENLİ",
                "battery_mv": battery_mv,
                "x": 5.0,
                "y": 5.0,
                "moving": moving,
                "rssi_map": {},
            }

        asset = assets_state[tag_id]
        asset["battery_mv"] = battery_mv
        asset["moving"] = moving
        asset["rssi_map"][gateway_id] = smoothed_rssi

        # 1) 2-Gateway Bölge Tespiti
        zone, status = detect_zone_2gw(
            asset["rssi_map"], gw_zones, current_zone=asset["current_zone"]
        )
        asset["current_zone"] = zone
        asset["status"] = status

        # 2) 3-Gateway Trilaterasyon (Eğer >= 3 Gateway okuyorsa)
        anchors = []
        for gw_k, rssi_v in asset["rssi_map"].items():
            if gw_k in GATEWAYS:
                dist = rssi_to_distance(rssi_v)
                anchors.append((GATEWAYS[gw_k]["x"], GATEWAYS[gw_k]["y"], dist))

        coords = trilaterate_3gw(anchors)
        if coords:
            asset["x"], asset["y"] = coords


# 3-Gateway Oda İçi Sunum Demo Durumu (6.0m x 5.0m Oda)
# GW-1 & GW-2: ESP32 30-Pin (rssi_1m ≈ -59 dBm) | GW-3: ESP32-C3 Süper Mini (rssi_1m ≈ -64 dBm)
DEMO_ROOM_W = 6.0
DEMO_ROOM_H = 5.0
DEMO_PATH_LOSS_N = 2.4
DEMO_TTL_SEC = 5.0

DEMO_GATEWAYS = {
    "GW-1": {"pos": (0.4, 0.4), "rssi_1m": -59.0},  # Sol Üst Köşe (ESP32 30-Pin)
    "GW-2": {"pos": (5.6, 0.4), "rssi_1m": -59.0},  # Sağ Üst Köşe (ESP32 30-Pin)
    "GW-3": {"pos": (3.0, 4.6), "rssi_1m": -64.0},  # Alt Orta Duvar (ESP32-C3 Süper Mini)
}
# {gw_id: {"rssi": float, "ts": float}}
demo_rssi_readings = {}


def _fresh_demo_readings() -> dict:
    """TTL süresi dolmamış (son 5 sn içinde güncellenen) demo gateway ölçümlerini döner."""
    now = time.monotonic()
    expired = [k for k, v in demo_rssi_readings.items() if (now - v["ts"]) > DEMO_TTL_SEC]
    for k in expired:
        del demo_rssi_readings[k]
    return {k: v["rssi"] for k, v in demo_rssi_readings.items()}


class HospitalAPIHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        directory = str(FRONTEND_DIR) if FRONTEND_DIR.is_dir() else None
        super().__init__(*args, directory=directory, **kwargs)

    def do_GET(self):
        parsed = urlparse(self.path)
        if parsed.path == "/":
            self.path = "/oda_sunum_demo.html"
            return super().do_GET()
        if parsed.path == "/api/v1/assets":
            self._send_json(list(assets_state.values()))
        elif parsed.path == "/api/v1/gateways":
            self._send_json(GATEWAYS)
        elif parsed.path == "/api/v1/demo_state":
            fresh_rssi = _fresh_demo_readings()
            anchors = []
            distances = {}
            for gw_id, rssi_val in fresh_rssi.items():
                if gw_id in DEMO_GATEWAYS:
                    cfg = DEMO_GATEWAYS[gw_id]
                    gx, gy = cfg["pos"]
                    dist = rssi_to_distance(
                        rssi_val, rssi_1m=cfg["rssi_1m"], path_loss_n=DEMO_PATH_LOSS_N
                    )
                    distances[gw_id] = dist
                    anchors.append((gx, gy, dist))

            coords = trilaterate_3gw(anchors)
            if coords:
                xm = round(max(0.0, min(coords[0], DEMO_ROOM_W)), 2)
                ym = round(max(0.0, min(coords[1], DEMO_ROOM_H)), 2)
                self._send_json({
                    "live": True,
                    "xm": xm,
                    "ym": ym,
                    "rssi": fresh_rssi,
                    "distances": distances,
                    "active_gateways": len(anchors),
                })
            else:
                self._send_json({
                    "live": False,
                    "rssi": fresh_rssi,
                    "distances": distances,
                    "active_gateways": len(anchors),
                })
        else:
            super().do_GET()

    def do_POST(self):
        parsed = urlparse(self.path)
        if parsed.path == "/api/v1/telemetry":
            length = int(self.headers.get("Content-Length", 0))
            body = json.loads(self.rfile.read(length).decode("utf-8"))
            process_telemetry(body.get("gateway_id", "GW-ROOM-101"), body.get("scans", []))
            self._send_json({"ok": True, "assets": list(assets_state.values())})
        elif parsed.path == "/api/v1/demo_telemetry":
            length = int(self.headers.get("Content-Length", 0))
            body = json.loads(self.rfile.read(length).decode("utf-8"))
            gw_id = body.get("gateway_id", "GW-1")
            demo_rssi_readings[gw_id] = {
                "rssi": float(body.get("kalman_rssi", -65.0)),
                "ts": time.monotonic(),
            }
            self._send_json({"ok": True, "rssi": _fresh_demo_readings()})
        else:
            self.send_error(404)

    def _send_json(self, data):
        payload = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(payload)


if __name__ == "__main__":
    print("Hastane BLE Konumlandırma Sunucusu http://localhost:8000 adresinde çalışıyor...")
    HTTPServer(("0.0.0.0", 8000), HospitalAPIHandler).serve_forever()

