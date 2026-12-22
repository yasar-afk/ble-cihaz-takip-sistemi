"""
ESP32-C3 SuperMini vs ESP32 DevKit (WROOM-32) vs DevKitC-32UE
— 6 m x 5 m sunum odası, 3 gateway trilaterasyon simülasyonu.

Datalardan türetilen parametreler (ESP32-C3 / ESP32 datasheet + anten verimliliği):
  - BLE RX eşik   : -97 dBm  (ESP32-C3 / ESP32 BLE)
  - Telefon TX    :  0 dBm   (tipik BLE reklam)
  - SuperMini PCB anten : rssi_1m ≈ -64 dBm  (zayıf anten, ~5 dB ceza)
  - WROOM-32 DevKit     : rssi_1m ≈ -59 dBm  (projenin kalibre değeri)
  - WROOM-32UE + 2dBi   : rssi_1m ≈ -57 dBm
  - İç ortam RSSI gürültüsü (sigma): SuperMini 5.5 dB | DevKit 4.0 dB | UE 3.5 dB

Çıktı: docs/sim_c3_vs_devkit.png + konsol özeti
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

# --- Proje sabitleri (backend/app/main.py + algorithms.py ile aynı) ---
ROOM_W, ROOM_H = 6.0, 5.0
GATEWAYS = {
    "GW-1": (0.4, 0.4),
    "GW-2": (5.6, 0.4),
    "GW-3": (3.0, 4.6),
}
RX_THRESHOLD = -97.0  # dBm, bu altı "duyulmadı"
PATH_LOSS_N = 2.4
RNG = np.random.default_rng(42)


@dataclass
class Radio:
    name: str
    rssi_1m: float
    sigma_db: float
    color: str


RADIOS = [
    Radio("C3 SuperMini", -64.0, 5.5, "#f59e0b"),
    Radio("DevKit WROOM-32", -59.0, 4.0, "#3b82f6"),
    Radio("DevKitC-32UE +2dBi", -57.0, 3.5, "#10b981"),
]


def path_loss_rssi(rssi_1m: float, dist: float) -> float:
    """algorithms.rssi_to_distance'ın tersi: d → RSSI."""
    d = max(0.25, dist)
    return rssi_1m - 10.0 * PATH_LOSS_N * math.log10(d)


def rssi_to_distance(rssi: float, rssi_1m: float) -> float:
    exp = (rssi_1m - rssi) / (10.0 * PATH_LOSS_N)
    return max(0.25, min(10.0**exp, 35.0))


def kalman_smooth(samples: list[float], q: float = 0.065, r: float = 1.8) -> float:
    """algorithms.KalmanFilter1D ile aynı parametreler."""
    estimate = None
    error_cov = 1.0
    for measurement in samples:
        if estimate is None:
            estimate = measurement
            continue
        error_cov += q
        gain = error_cov / (error_cov + r)
        estimate = estimate + gain * (measurement - estimate)
        error_cov = (1.0 - gain) * error_cov
    return float(estimate)


def zone_of(x: float, y: float) -> str:
    """6x5 oda → 3 basit bölge (sunumda 'hangi taraf' doğruluğu)."""
    if y > ROOM_H * 0.55:
        return "ALT"
    if x < ROOM_W / 3:
        return "SOL-ÜST"
    if x > 2 * ROOM_W / 3:
        return "SAĞ-ÜST"
    return "ORTA-ÜST"


def trilaterate_3gw(anchors: list[tuple[float, float, float]]) -> tuple[float, float] | None:
    if len(anchors) < 3:
        return None
    a = sorted(anchors, key=lambda t: t[2])[:3]
    (x1, y1, d1), (x2, y2, d2), (x3, y3, d3) = a
    a11, a12 = 2.0 * (x2 - x1), 2.0 * (y2 - y1)
    b1 = (d1**2 - d2**2) - (x1**2 - x2**2) - (y1**2 - y2**2)
    a21, a22 = 2.0 * (x3 - x1), 2.0 * (y3 - y1)
    b2 = (d1**2 - d3**2) - (x1**2 - x3**2) - (y1**2 - y3**2)
    det = a11 * a22 - a12 * a21
    if abs(det) < 1e-5:
        return None
    ex = (b1 * a22 - b2 * a12) / det
    ey = (a11 * b2 - a21 * b1) / det
    return ex, ey


def expected_rssi_curve(radio: Radio, distances: np.ndarray) -> np.ndarray:
    return np.array([path_loss_rssi(radio.rssi_1m, d) for d in distances])


def monte_carlo(radio: Radio, n_points: int = 300, n_trials: int = 40, n_meas: int = 5) -> dict:
    """Oda içi rastgele konumlar × gürültü → trilaterasyon hatası + kopma + bölge doğruluğu.

    n_meas = sunumdaki gibi 5 örneklik RSSI penceresi → Kalman → mesafe → trilaterasyon.
    """
    xs = RNG.uniform(0.6, ROOM_W - 0.6, n_points)
    ys = RNG.uniform(0.6, ROOM_H - 0.6, n_points)
    errors = []
    zone_hits = 0
    zone_total = 0
    fails = 0
    for x, y in zip(xs, ys):
        true_zone = zone_of(x, y)
        trial_errs = []
        for _ in range(n_trials):
            anchors = []
            heard = 0
            for gx, gy in GATEWAYS.values():
                d_true = math.hypot(x - gx, y - gy)
                rssi_clean = path_loss_rssi(radio.rssi_1m, d_true)
                samples = [rssi_clean + RNG.normal(0.0, radio.sigma_db) for _ in range(n_meas)]
                rssi = kalman_smooth(samples)
                if rssi < RX_THRESHOLD:
                    continue
                heard += 1
                d_est = rssi_to_distance(rssi, radio.rssi_1m)
                anchors.append((gx, gy, d_est))
            if heard < 3:
                fails += 1
                continue
            est = trilaterate_3gw(anchors)
            if est is None:
                fails += 1
                continue
            ex, ey = est
            # Oda dışına taşan saçma tahminleri sınırla (gerçek demo UI da çizer)
            ex_c = min(max(ex, 0.0), ROOM_W)
            ey_c = min(max(ey, 0.0), ROOM_H)
            trial_errs.append(math.hypot(ex_c - x, ey_c - y))
            zone_total += 1
            if zone_of(ex_c, ey_c) == true_zone:
                zone_hits += 1
        errors.extend(trial_errs)

    err = np.array(errors) if errors else np.array([float("inf")])
    total = n_points * n_trials
    return {
        "mean": float(np.mean(err)),
        "p50": float(np.percentile(err, 50)),
        "p95": float(np.percentile(err, 95)),
        "fail_rate": fails / total,
        "zone_acc": (zone_hits / zone_total) if zone_total else 0.0,
        "success_samples": len(errors),
    }


def main() -> None:
    distances = np.linspace(0.5, 10.0, 200)

    fig, axes = plt.subplots(2, 2, figsize=(12, 9))
    fig.suptitle(
        "ESP32-C3 SuperMini vs DevKit — 6×5 m Sunum Odası Simülasyonu\n"
        "(datasheet link budget + log-distance path loss n=2.4 + Monte Carlo)",
        fontsize=12,
    )

    # 1) RSSI–mesafe
    ax = axes[0, 0]
    for radio in RADIOS:
        ax.plot(
            distances,
            expected_rssi_curve(radio, distances),
            color=radio.color,
            label=radio.name,
            lw=2,
        )
    ax.axhline(RX_THRESHOLD, color="red", ls="--", label=f"RX eşik {RX_THRESHOLD:.0f} dBm")
    ax.set_xlabel("Mesafe (m)")
    ax.set_ylabel("Beklenen RSSI (dBm)")
    ax.set_title("RSSI vs Mesafe")
    ax.grid(True, alpha=0.3)
    ax.legend(fontsize=8)

    # 2) Oda geometri
    ax = axes[0, 1]
    for name, (gx, gy) in GATEWAYS.items():
        ax.scatter([gx], [gy], s=120, marker="s", zorder=3)
        ax.text(gx, gy + 0.25, name, ha="center", fontsize=9, fontweight="bold")
    ax.set_xlim(0, ROOM_W)
    ax.set_ylim(0, ROOM_H)
    ax.set_aspect("equal")
    ax.set_title("Gateway yerleşimi (demo kodu ile aynı)")
    ax.set_xlabel("X (m)")
    ax.set_ylabel("Y (m)")
    ax.grid(True, alpha=0.3)

    # 3) Monte Carlo özet çubukları
    ax = axes[1, 0]
    stats = []
    for radio in RADIOS:
        s = monte_carlo(radio)
        stats.append((radio, s))
        print(f"\n=== {radio.name} ===")
        print(f"  ort. hata : {s['mean']:.2f} m")
        print(f"  medyan    : {s['p50']:.2f} m")
        print(f"  p95       : {s['p95']:.2f} m")
        print(f"  kopma %   : {100 * s['fail_rate']:.1f} %  (3/3 gateway duyulamadı)")
        print(f"  bölge doğru: %{100 * s['zone_acc']:.1f}  (sol/orta/sağ-alt)")

    names = [r.name for r, _ in stats]
    means = [s["mean"] for _, s in stats]
    p95s = [s["p95"] for _, s in stats]
    x_idx = np.arange(len(names))
    ax.bar(x_idx - 0.18, means, 0.36, label="ortalama hata", color="#60a5fa")
    ax.bar(x_idx + 0.18, p95s, 0.36, label="p95 hata", color="#f87171")
    ax.axhline(1.5, color="green", ls=":", label="sunum için kabul ~1.5 m")
    ax.set_xticks(x_idx)
    ax.set_xticklabels(names, fontsize=8, rotation=12)
    ax.set_ylabel("Konum hatası (m)")
    ax.set_title("Trilaterasyon hatası (Kalman + Monte Carlo)")
    ax.legend(fontsize=8)
    ax.grid(True, alpha=0.3, axis="y")

    # 4) Kopma oranı
    ax = axes[1, 1]
    fails = [100 * s["fail_rate"] for _, s in stats]
    zones = [100 * s["zone_acc"] for _, s in stats]
    ax.bar(x_idx - 0.18, fails, 0.36, label="kopma %", color="#f87171")
    ax.bar(x_idx + 0.18, zones, 0.36, label="bölge doğruluğu %", color="#34d399")
    ax.axhline(5, color="red", ls="--", label="kopma hedefi %5")
    ax.axhline(90, color="green", ls=":", label="bölge hedefi %90")
    ax.set_xticks(x_idx)
    ax.set_xticklabels(names, fontsize=8, rotation=12)
    ax.set_ylabel("Yüzde (%)")
    ax.set_title("Kopma oranı ve 'hangi bölge' doğruluğu")
    ax.legend(fontsize=8)
    ax.grid(True, alpha=0.3, axis="y")

    fig.tight_layout()
    out = r"C:\Users\Lapidusamara\Desktop\blutooth hastane\docs\sim_c3_vs_devkit.png"
    fig.savefig(out, dpi=140)
    print(f"\nGrafik yazıldı: {out}")

    # Karar metni
    print("\n--- KARAR ÖZETİ ---")
    for radio, s in stats:
        # Sunum kriteri: kopma az + 'hangi bölge' sorusunu doğru cevaplasın
        ok = s["fail_rate"] <= 0.05 and s["zone_acc"] >= 0.85
        print(
            f"{'[OLUR ]' if ok else '[RİSK]'}  {radio.name}: "
            f"medyan={s['p50']:.2f} m, bölge=%{100*s['zone_acc']:.0f}, kopma=%{100*s['fail_rate']:.1f}"
        )


if __name__ == "__main__":
    main()
