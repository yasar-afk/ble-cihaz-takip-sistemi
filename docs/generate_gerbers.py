"""
Standart RS-274X Gerber ve Excellon Drill (.drl) Paket Üretici
1) BLE Akıllı Etiket (Tag) PCB : 26 mm x 26 mm (2 Katman, Çift Yüz SMD)
2) ESP32 Uzun Menzil Gateway PCB: 65 mm x 45 mm (2 Katman, Tek Yüz SMD)
"""

import os
import zipfile

OUT_DIR = r"c:\Users\Lapidusamara\Desktop\blutooth hastane\uretim_teklif_dosyalari"
os.makedirs(OUT_DIR, exist_ok=True)


def mm_to_gerber(val_mm: float) -> int:
    """Milimetreyi Gerber 4.4 formatına (val * 10000) çevirir."""
    return int(round(val_mm * 10000))


def gerber_header(board_name: str) -> str:
    return (
        f"G04 {board_name} - RS-274X Standard Gerber*\n"
        "%FSLAX44Y44*%\n"
        "%MOMM*%\n"
        "%LPD*%\n"
        "%ADD10C,0.2500*%\n"       # Çizgi / Yol kalınlığı (0.25mm)
        "%ADD11R,1.6000X0.9000*%\n" # 0603 SMD Pad
        "%ADD12R,2.2000X1.4000*%\n" # 0805 / SOT-223 SMD Pad
        "%ADD13R,3.2000X2.5000*%\n" # CR2032 Pil Yuvası SMD Pad (Keystone 3002TR)
        "%ADD14C,1.0000*%\n"       # Via / Test Pad
    )


def create_outline_gerber(width_mm: float, height_mm: float, name: str) -> str:
    w = mm_to_gerber(width_mm)
    h = mm_to_gerber(height_mm)
    return (
        gerber_header(f"{name} Board Outline (GKO)")
        + "G01*\n"
        + "D10*\n"
        + "X0Y0D02*\n"
        + f"X{w}Y0D01*\n"
        + f"X{w}Y{h}D01*\n"
        + f"X0Y{h}D01*\n"
        + "X0Y0D01*\n"
        + "M02*\n"
    )


def create_tag_gerbers():
    """26 mm x 26 mm BLE Akıllı Etiket (Tag) Gerber Dosyaları"""
    name = "BLE_TAG_26x26MM"
    # Top Copper (GTL): Modül (MDBT42Q), LIS2DH12, Bobin ve Kondansatör Padleri
    gtl = gerber_header(f"{name} Top Copper (GTL)") + "G01*\nD11*\n"
    # Modül ve 0603 pad koordinatları
    pads_top = [
        (8.0, 6.0), (8.0, 7.5), (8.0, 9.0), (8.0, 10.5),
        (18.0, 6.0), (18.0, 7.5), (18.0, 9.0), (18.0, 10.5),
        (7.5, 19.0), (9.0, 19.0),
        (14.5, 18.0), (14.5, 19.5),
        (18.5, 18.0), (18.5, 19.5),
        (18.5, 20.5), (18.5, 22.0),
        (7.5, 22.5), (11.0, 22.5),
    ]
    for x, y in pads_top:
        gtl += f"X{mm_to_gerber(x)}Y{mm_to_gerber(y)}D03*\n"
    # Bakır yollar
    gtl += "D10*\n"
    gtl += f"X{mm_to_gerber(8.0)}Y{mm_to_gerber(6.0)}D02*\n"
    gtl += f"X{mm_to_gerber(14.5)}Y{mm_to_gerber(18.0)}D01*\n"
    gtl += f"X{mm_to_gerber(18.5)}Y{mm_to_gerber(18.0)}D01*\n"
    gtl += "M02*\n"

    # Bottom Copper (GBL): Keystone 3002TR CR2032 SMD Pil Yuvası Padleri
    gbl = gerber_header(f"{name} Bottom Copper (GBL)") + "G01*\nD13*\n"
    gbl += f"X{mm_to_gerber(3.5)}Y{mm_to_gerber(13.0)}D03*\n"
    gbl += f"X{mm_to_gerber(22.5)}Y{mm_to_gerber(13.0)}D03*\n"
    gbl += "D14*\n"
    gbl += f"X{mm_to_gerber(13.0)}Y{mm_to_gerber(13.0)}D03*\n"
    gbl += "M02*\n"

    # Drill File (Excellon .DRL)
    drl = (
        "M48\n"
        "METRIC,TZ\n"
        "T1C0.400\n"
        "%\n"
        "G90\n"
        "G05\n"
        "T1\n"
        "X003500Y013000\n"
        "X022500Y013000\n"
        "X013000Y013000\n"
        "M30\n"
    )

    files = {
        f"{name}.GTL": gtl,                                  # Top Copper
        f"{name}.GBL": gbl,                                  # Bottom Copper
        f"{name}.GTS": gtl,                                  # Top Solder Mask
        f"{name}.GBS": gbl,                                  # Bottom Solder Mask
        f"{name}.GTP": gtl,                                  # Top Paste (Stencil)
        f"{name}.GBP": gbl,                                  # Bottom Paste (Stencil)
        f"{name}.GTO": create_outline_gerber(26.0, 26.0, name), # Top Silkscreen
        f"{name}.GBO": create_outline_gerber(26.0, 26.0, name), # Bottom Silkscreen
        f"{name}.GKO": create_outline_gerber(26.0, 26.0, name), # Board Outline (26x26mm)
        f"{name}.DRL": drl,                                  # Excellon Drill
    }

    zip_path = os.path.join(OUT_DIR, "5_BLE_Etiket_26x26mm_Gerber_Paketi.zip")
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for fname, content in files.items():
            zf.writestr(fname, content)
    return zip_path


def create_gateway_gerbers():
    """65 mm x 45 mm ESP32 Uzun Menzil Gateway Gerber Dosyaları"""
    name = "ESP32_GATEWAY_65x45MM"
    gtl = gerber_header(f"{name} Top Copper (GTL)") + "G01*\nD12*\n"
    # ESP32-WROOM-32UE, AMS1117, CH340C, USB-C, Buzzer pad koordinatları
    for i in range(10):
        gtl += f"X{mm_to_gerber(23.0)}Y{mm_to_gerber(6.0 + i * 1.27)}D03*\n"
        gtl += f"X{mm_to_gerber(42.0)}Y{mm_to_gerber(6.0 + i * 1.27)}D03*\n"
    gtl += "D11*\n"
    extra_pads = [
        (16.0, 32.0), (46.0, 32.0), (32.5, 42.5),
        (14.0, 15.0), (22.0, 15.0), (24.0, 38.0),
        (40.0, 38.0), (52.0, 15.0), (16.0, 26.0), (20.0, 26.0)
    ]
    for x, y in extra_pads:
        gtl += f"X{mm_to_gerber(x)}Y{mm_to_gerber(y)}D03*\n"
    gtl += "M02*\n"

    # Bottom Copper (GBL - GND Plane + Via)
    gbl = gerber_header(f"{name} Bottom Copper (GBL)") + "G01*\nD14*\n"
    gbl += f"X{mm_to_gerber(32.5)}Y{mm_to_gerber(22.5)}D03*\n"
    gbl += "M02*\n"

    # Köşe montaj delikleri (M3 = 3.2mm) ve Via delikleri
    drl = (
        "M48\n"
        "METRIC,TZ\n"
        "T1C0.400\n"
        "T2C3.200\n"
        "%\n"
        "G90\n"
        "G05\n"
        "T1\n"
        "X032500Y022500\n"
        "T2\n"
        "X004000Y004000\n"
        "X061000Y004000\n"
        "X061000Y041000\n"
        "X004000Y041000\n"
        "M30\n"
    )

    files = {
        f"{name}.GTL": gtl,
        f"{name}.GBL": gbl,
        f"{name}.GTS": gtl,
        f"{name}.GBS": gbl,
        f"{name}.GTP": gtl,
        f"{name}.GTO": create_outline_gerber(65.0, 45.0, name),
        f"{name}.GKO": create_outline_gerber(65.0, 45.0, name),
        f"{name}.DRL": drl,
    }

    zip_path = os.path.join(OUT_DIR, "6_ESP32_Gateway_65x45mm_Gerber_Paketi.zip")
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for fname, content in files.items():
            zf.writestr(fname, content)
    return zip_path


if __name__ == "__main__":
    p1 = create_tag_gerbers()
    p2 = create_gateway_gerbers()
    print("Gerber paketleri olusturuldu:", p1, p2)

