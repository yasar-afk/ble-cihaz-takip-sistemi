"""
HASTANE VARLIK VE BLE KONUMLANDIRMA SİSTEMİ
Merkezi Konumlandırma Algoritmaları Motoru:
1. 1D Kalman Filtresi (RSSI Gürültü Süzgeci)
2. Log-Distance Path Loss Modeli (RSSI -> Metre Dönüşümü)
3. 2-Gateway Bölge Tespiti (Zone Detection & 6 dBm Histerezis)
4. 3-Gateway Trilaterasyon (En Küçük Kareler / Least Squares 2B Koordinat Çözücü)
"""

import math
from typing import Dict, List, Tuple, Optional


class KalmanFilter1D:
    """Her bir (Gateway, Tag) çifti için anlık RSSI gürültüsünü filtreler."""

    def __init__(self, process_noise_q: float = 0.065, measurement_noise_r: float = 1.8):
        self.q = process_noise_q
        self.r = measurement_noise_r
        self.estimate: Optional[float] = None
        self.error_cov: float = 1.0

    def update(self, measurement: float) -> float:
        if self.estimate is None:
            self.estimate = measurement
            return self.estimate

        # Prediction
        self.error_cov += self.q
        # Kalman Gain
        kalman_gain = self.error_cov / (self.error_cov + self.r)
        # Update
        self.estimate = self.estimate + kalman_gain * (measurement - self.estimate)
        self.error_cov = (1.0 - kalman_gain) * self.error_cov
        return round(self.estimate, 2)


def rssi_to_distance(rssi: float, rssi_1m: float = -59.0, path_loss_n: float = 2.4) -> float:
    """
    Log-Distance Path Loss denklemi ile filtrelenmiş RSSI değerini metreye çevirir:
    d = 10 ^ ((RSSI_1m - RSSI) / (10 * n))
    """
    exponent = (rssi_1m - rssi) / (10.0 * path_loss_n)
    distance = math.pow(10.0, exponent)
    return round(max(0.25, min(distance, 35.0)), 2)


def detect_zone_2gw(
    gateway_readings: Dict[str, float],
    gateway_zones: Dict[str, str],
    current_zone: Optional[str] = None,
    hysteresis_dbm: float = 6.0,
) -> Tuple[str, str]:
    """
    2-Gateway Bölge Tespiti (Zone Detection):
    En güçlü RSSI'a sahip gateway ile mevcut bölge gateway'ini 6 dBm histerezis ile karşılaştırır.
    Dönüş: (tespit_edilen_bolge, guvenlik_durumu)
    """
    if not gateway_readings:
        return (current_zone or "BİLİNMİYOR", "KAYIP")

    sorted_gws = sorted(gateway_readings.items(), key=lambda x: x[1], reverse=True)
    best_gw, best_rssi = sorted_gws[0]
    best_zone = gateway_zones.get(best_gw, "KORİDOR")

    # Histerezis kontrolü: Cihaz zaten bir odadaysa, yeni bölgenin en az 6 dBm daha güçlü olması gerekir
    if current_zone and len(sorted_gws) >= 2:
        for gw_id, rssi_val in sorted_gws[1:]:
            if gateway_zones.get(gw_id) == current_zone:
                if (best_rssi - rssi_val) < hysteresis_dbm:
                    best_zone = current_zone
                break

    # Choke-Point / Koridor / Oda güvenlik durumu belirleme
    if "ÇIKIŞ" in best_zone or "ASANSÖR" in best_zone or "CHOKE" in best_zone:
        status = "KRİTİK_ALARM"
    elif "KORİDOR" in best_zone:
        status = "SINIR_İHLALİ"
    else:
        status = "GÜVENLİ"

    return best_zone, status


def trilaterate_3gw(
    anchors: List[Tuple[float, float, float]]
) -> Optional[Tuple[float, float]]:
    """
    3 veya daha fazla Gateway ((x1, y1, d1), (x2, y2, d2), (x3, y3, d3)) ile
    2 Boyutlu Trilaterasyon (En Küçük Kareler / Linear Least Squares çözümü).
    """
    if len(anchors) < 3:
        return None

    # En güçlü (en yakın) 3 gateway'i baz al
    anchors_sorted = sorted(anchors, key=lambda a: a[2])[:3]
    x1, y1, d1 = anchors_sorted[0]
    x2, y2, d2 = anchors_sorted[1]
    x3, y3, d3 = anchors_sorted[2]

    # Doğrusallaştırılmış sistem: A * [x, y]^T = b
    a11 = 2.0 * (x2 - x1)
    a12 = 2.0 * (y2 - y1)
    b1 = (d1**2 - d2**2) - (x1**2 - x2**2) - (y1**2 - y2**2)

    a21 = 2.0 * (x3 - x1)
    a22 = 2.0 * (y3 - y1)
    b2 = (d1**2 - d3**2) - (x1**2 - x3**2) - (y1**2 - y3**2)

    det = a11 * a22 - a12 * a21
    if abs(det) < 1e-5:
        return None

    est_x = (b1 * a22 - b2 * a12) / det
    est_y = (a11 * b2 - a21 * b1) / det
    return (round(est_x, 2), round(est_y, 2))

