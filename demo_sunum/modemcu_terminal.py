"""
MODEMCU v3 CANLI SERI TERMINAL
================================
ModemCU v3 (ESP8266) cihazi USB ile bagliyken canli durum terminali.

Ozellikler:
  - Cihazdan gelen HER satiri zaman damgali basar (TLM/SYS/debug)
  - Ana panel HER SANİYE bir kez canlenir — terminal asla bos/durgun durmaz
  - SYS/TLM JSON'larini okuyup wifi/ip/rssi/uptime bilgisini panele isler
  - Klavyeden yazi yazip ENTER = cihaza komut gonder
      (PING, STATUS, WIFI, IP, SCAN, REBOOT, HELP)
  - Port otomatik bulur (CH340 / USB-SERIAL)

Kullanim:
  python modemcu_terminal.py              # otomatik port
  python modemcu_terminal.py --port COM3  # elle port
  python modemcu_terminal.py --baud 115200

Cikis: Ctrl+C
"""

import argparse
import json
import sys
import threading
import time
from datetime import datetime

try:
    import serial
    from serial.tools import list_ports
except ImportError:
    print("[HATA] pyserial kurulu degil. Kurulum:  pip install pyserial")
    sys.exit(1)


# ======================== PORT BULMA ========================
def find_port(spec: str) -> str:
    if spec:
        return spec.upper()
    # CH340 (0x1a86), CP210x (0x10c4), FTDI (0x0403), native USB
    for p in list_ports.comports():
        if p.vid in (0x1A86, 0x10C4, 0x0403, 0x303A):
            print(f"[PORT] Otomatik bulundu: {p.device} ({p.description})")
            return p.device
    for p in list_ports.comports():
        desc = f"{p.description} {p.device}".upper()
        if "USB" in desc or "SERIAL" in desc or "CH340" in desc:
            print(f"[PORT] Otomatik bulundu: {p.device} ({p.description})")
            return p.device
    print("[HATA] Seri port bulunamadi. Cihaz USB'li mi? --port COMx ile elle verin.")
    print("       Mevcut portlar:", [p.device for p in list_ports.comports()] or "yok")
    sys.exit(1)


def now_str() -> str:
    return datetime.now().strftime("%H:%M:%S.%f")[:-3]


# ======================== DURUM (panel paylasimi) ========================
class CihazDurumu:
    def __init__(self):
        self.lock = threading.Lock()
        self.port = "?"
        self.rx_lines = 0        # cihazdan gelen toplam satir
        self.tx_cmds = 0         # gonderilen komut sayisi
        self.last_rx_ts = 0.0    # son veri zamani (monotonic)
        self.last_rx_line = ""   # son alinan satir (kisaltilmis)
        self.last_send_ts = 0.0
        self.last_send_cmd = ""
        self.wifi = None         # SYS/TLM'den parsed dict
        self.json_count = 0
        self.error = None

    def rx(self, line: str) -> None:
        with self.lock:
            self.rx_lines += 1
            self.last_rx_ts = time.monotonic()
            self.last_rx_line = line if len(line) <= 70 else line[:67] + "..."
            if line.startswith("TLM ") or line.startswith("SYS "):
                body = line[4:].strip()
                try:
                    data = json.loads(body)
                    self.json_count += 1
                    if isinstance(data.get("sys"), dict):
                        self.wifi = data["sys"]
                        self.wifi["gateway_id"] = data.get("gateway_id", "?")
                except (json.JSONDecodeError, IndexError):
                    pass

    def tx(self, cmd: str) -> None:
        with self.lock:
            self.tx_cmds += 1
            self.last_send_ts = time.monotonic()
            self.last_send_cmd = cmd

    def panel_line(self) -> str:
        with self.lock:
            t = time.monotonic()
            rx_age = f"{t - self.last_rx_ts:.1f}sn once" if self.last_rx_ts else "veri yok"
            tx_age = f"{t - self.last_send_ts:.1f}sn once" if self.last_send_ts else "-"
            w = self.wifi or {}
            wifi_txt = (
                f"wifi={w.get('ip', '?')} rssi={w.get('rssi', '?')}dBm "
                f"heap={w.get('heap', '?')} up={w.get('uptime_s', '?')}s "
                f"http_ok={w.get('http_ok', '?')} http_hata={w.get('http_fail', '?')}"
                if w else "wifi bilgisi bekleniyor (SYS satiri yok)"
            )
            return (
                f"[PANEL ] {now_str()} | port={self.port} | "
                f"alınan={self.rx_lines} (json={self.json_count}) gonderilen={self.tx_cmds} | "
                f"son veri: {rx_age} | son komut: '{self.last_send_cmd}' ({tx_age})\n"
                f"         {wifi_txt}\n"
                f"         son satir: {self.last_rx_line or '-'}"
            )


# ======================== SERI OKUYUCU THREAD ========================
def reader_loop(ser: serial.Serial, durum: CihazDurumu) -> None:
    buf = b""
    last_data_ts = time.monotonic()
    while True:
        try:
            chunk = ser.read(256)
            if chunk:
                buf += chunk
                last_data_ts = time.monotonic()
                while b"\n" in buf:
                    raw, buf = buf.split(b"\n", 1)
                    line = raw.decode("utf-8", errors="replace").strip("\r")
                    if not line:
                        continue
                    durum.rx(line)
                    print(f"[{now_str()}] << {line}")
            elif buf and (time.monotonic() - last_data_ts) > 0.6:
                # \n gelmeyen yarim satirlari da bas (bazı firmware'ler \n atmaz)
                line = buf.decode("utf-8", errors="replace").strip("\r").strip()
                buf = b""
                if line:
                    durum.rx(line)
                    print(f"[{now_str()}] << {line}")
        except serial.SerialException as exc:
            durum.error = f"Port kapandi: {exc}"
            print(f"[{now_str()}] [HATA] {durum.error} — cihaz cekildi mi? 5 sn sonra yeniden dene")
            time.sleep(5)
            try:
                ser.open()
                durum.error = None
                print(f"[{now_str()}] Port yeniden acildi: {ser.port}")
            except Exception as exc2:
                print(f"[{now_str()}] Yeniden acilamadi ({exc2})")
                time.sleep(3)
        except Exception as exc:
            print(f"[{now_str()}] [HATA] okuma: {exc}")
            time.sleep(1)


# ======================== KOMUT GIRIS THREAD ========================
def input_loop(ser: serial.Serial, durum: CihazDurumu) -> None:
    print()
    print("=" * 72)
    print(" Komut yazin ve ENTER'a basin:  PING  STATUS  WIFI  IP  SCAN  REBOOT  HELP")
    print(" Cikis: Ctrl+C    (herhangi bir metin de cihaza aynen gonderilir)")
    print("=" * 72)
    while True:
        try:
            cmd = input()
        except EOFError:
            break
        cmd = cmd.strip()
        if not cmd:
            continue
        try:
            ser.write((cmd + "\n").encode("utf-8"))
            ser.flush()
            durum.tx(cmd)
            print(f"[{now_str()}] >> {cmd}")
        except Exception as exc:
            print(f"[{now_str()}] [HATA] gonderilemedi: {exc}")


# ======================== ANA ========================
def main() -> None:
    ap = argparse.ArgumentParser(description="ModemCU v3 canli seri terminal")
    ap.add_argument("--port", default=None, help="COM portu (otomatik bulmak icin birakın)")
    ap.add_argument("--baud", type=int, default=115200, help="Baud hizi (varsayilan 115200)")
    args = ap.parse_args()

    port = find_port(args.port)
    print(f"[PORT] {port} aciliyor ({args.baud})...")
    try:
        # timeout=0.15 + inter_byte_timeout=0.1: CH340 sürücüsü byte geldikçe
        # toplam timeout'u uzatabiliyor (noktalar 250 ms arayla → 300 ms asla
        # tetiklenmiyordu, read 8 sn bloklıyordu). Inter-byte timeout noktalar
        # arasındaki 100 ms sessizlikte read'i hemen geri verir.
        ser = serial.Serial(port, args.baud, timeout=0.15, inter_byte_timeout=0.1)
    except serial.SerialException as exc:
        print(f"[HATA] {port} acilamadi: {exc}")
        print("       Baska bir program (Arduino Serial Monitor) portu tutuyor olabilir.")
        sys.exit(1)

    time.sleep(0.3)
    ser.reset_input_buffer()

    durum = CihazDurumu()
    durum.port = port

    threading.Thread(target=reader_loop, args=(ser, durum), daemon=True).start()
    threading.Thread(target=input_loop, args=(ser, durum), daemon=True).start()

    print()
    print("=== MODEMCU v3 CANLI TERMINAL ===")
    print(f"Port: {port} @ {args.baud} | Cihaza PING yazip deneyin.")
    print("Panel her saniye guncellenir. Cikis: Ctrl+C\n")

    try:
        while True:
            # Panel her 1 SANİYE bir kez — terminal hic durmaz
            print(f"[{now_str()}] {durum.panel_line()}")
            time.sleep(1.0)
    except KeyboardInterrupt:
        print("\n[CIKIS] Terminal kapatildi.")
        try:
            ser.close()
        except Exception:
            pass


if __name__ == "__main__":
    main()
