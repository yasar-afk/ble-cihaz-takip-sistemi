import zipfile
import struct
import os

def create_xlsx(filepath, sheet_name, rows):
    """Saf Python ile tam standartlara uygun Excel (.xlsx) dosyası üretir."""
    os.makedirs(os.path.dirname(filepath), exist_ok=True)

    content_types = '''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
  <Default Extension="xml" ContentType="application/xml"/>
  <Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>
  <Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>
</Types>'''

    rels = '''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>
</Relationships>'''

    wb_rels = '''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>
</Relationships>'''

    workbook = f'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">
  <sheets>
    <sheet name="{sheet_name}" sheetId="1" r:id="rId1"/>
  </sheets>
</workbook>'''

    def col_letter(idx):
        return chr(65 + idx)

    def esc(val):
        return str(val).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")

    sheet_rows_xml = []
    for r_idx, row in enumerate(rows, start=1):
        cells_xml = []
        for c_idx, val in enumerate(row):
            cell_ref = f"{col_letter(c_idx)}{r_idx}"
            if isinstance(val, (int, float)):
                cells_xml.append(f'<c r="{cell_ref}"><v>{val}</v></c>')
            else:
                cells_xml.append(f'<c r="{cell_ref}" t="inlineStr"><is><t>{esc(val)}</t></is></c>')
        sheet_rows_xml.append(f'<row r="{r_idx}">{"".join(cells_xml)}</row>')

    sheet1 = f'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
  <sheetData>
    {"".join(sheet_rows_xml)}
  </sheetData>
</worksheet>'''

    with zipfile.ZipFile(filepath, 'w', zipfile.ZIP_DEFLATED) as zf:
        zf.writestr('[Content_Types].xml', content_types)
        zf.writestr('_rels/.rels', rels)
        zf.writestr('xl/_rels/workbook.xml.rels', wb_rels)
        zf.writestr('xl/workbook.xml', workbook)
        zf.writestr('xl/worksheets/sheet1.xml', sheet1)

# 1. BLE ETİKET (TAG) BOM LİSTESİ (1 Kart Başına ve 2.000 Adet İçin)
tag_bom_rows = [
    ["Sira No", "Designator (Referans)", "Manufacturer Part Number (MPN)", "Uretici (Manufacturer)", "Aciklama (Description)", "Paket / Kilif (Package)", "Montaj Tipi", "Birim Kart Adedi (Qty)", "Toplam Siparis Adedi (2000 Kart)"],
    [1, "U1", "MDBT42Q-512KV2", "Raytac / Nordic", "nRF52832 BLE 5.0 Module (Alternatif: Holyiot-17095 veya E73-2G4M04S1A)", "SMD Module 10x16mm", "SMD", 1, 2000],
    [2, "U2", "LIS2DH12TR", "STMicroelectronics", "3-Axis Ultra Low Power Accelerometer (Hareket Sensoru)", "LGA-12 (2x2mm)", "SMD", 1, 2000],
    [3, "BT1", "3002TR", "Keystone Electronics", "CR2032 Coin Cell SMD Battery Holder (Alternatif: EEMB BH201-TR)", "SMD CR2032 Holder", "SMD", 1, 2000],
    [4, "L1", "LQM18PN100MFR", "Murata", "10uH DC/DC Buck Inductor 0603", "0603", "SMD", 1, 2000],
    [5, "L2", "LQG15HS15NJ02D", "Murata", "15nH High Frequency Inductor 0402/0603", "0603", "SMD", 1, 2000],
    [6, "C1", "CL10A106MQ8NNNC", "Samsung Electro-Mechanics", "10uF 6.3V X5R Ceramic Capacitor 0603 (Pil Voltaj Destegi)", "0603", "SMD", 1, 2000],
    [7, "C2, C3", "CL10B104KB8NNNC", "Samsung Electro-Mechanics", "100nF 50V X7R Decoupling Capacitor 0603", "0603", "SMD", 2, 4000],
    [8, "D1", "KPT-1608SGC", "Kingbright", "Green SMD LED 0603 (Kurulum Onay LED)", "0603", "SMD", 1, 2000],
    [9, "R1", "RC0603FR-071KL", "Yageo", "1k Ohm 1% SMD Resistor 0603", "0603", "SMD", 1, 2000],
]

# 2. UZUN MENZİLLİ ESP32 GATEWAY BOM LİSTESİ (1 Kart Başına ve 150 Adet İçin)
gw_bom_rows = [
    ["Sira No", "Designator (Referans)", "Manufacturer Part Number (MPN)", "Uretici (Manufacturer)", "Aciklama (Description)", "Paket / Kilif (Package)", "Montaj Tipi", "Birim Kart Adedi (Qty)", "Toplam Siparis Adedi (150 Kart)"],
    [1, "U1", "ESP32-WROOM-32UE-N4", "Espressif Systems", "Wi-Fi + Bluetooth BLE 4.2 Module with U.FL IPEX Connector (Uzun Menzil)", "SMD Module 18x19.2mm", "SMD", 1, 150],
    [2, "ANT1", "YF0002AA", "Quectel", "2.4GHz External FPC Antenna with IPEX U.FL Connector (veya 3dBi SMA)", "IPEX / U.FL", "Harici/Montaj", 1, 150],
    [3, "U2", "AMS1117-3.3", "Advanced Monolithic Systems", "3.3V 1A LDO Voltage Regulator SOT-223", "SOT-223", "SMD", 1, 150],
    [4, "U3", "CH340C", "WCH", "USB to Serial UART Interface SOP-16 (Dahili Kristalli)", "SOP-16", "SMD", 1, 150],
    [5, "J1", "TYPE-C-31-M-12", "HRO Electronics", "USB Type-C 16-Pin SMD Power & Programming Connector", "SMD USB-C", "SMD", 1, 150],
    [6, "BZ1", "MLT-8530", "Jiangsu Huaneng", "85dB SMD Piezo Buzzer 8.5x8.5mm (Kapi Alarmi)", "SMD 8.5x8.5mm", "SMD", 1, 150],
    [7, "Q1", "SS8050-G", "Comchip", "NPN Transistor SOT-23 (Buzzer Surucu)", "SOT-23", "SMD", 1, 150],
    [8, "D1", "SMBJ5.0A", "Littelfuse", "5.0V TVS Surge Protection Diode SMB", "DO-214AA (SMB)", "SMD", 1, 150],
    [9, "F1", "MF-MSMF050-2", "Bourns", "500mA Resettable PTC Fuse 1812", "1812", "SMD", 1, 150],
    [10, "LED1", "WS2812B-2020", "Worldsemi", "Smart RGB Status LED SMD", "2020 / 5050", "SMD", 1, 150],
    [11, "C1, C2", "CL21A226MAQNNNE", "Samsung Electro-Mechanics", "22uF 25V X5R Capacitor 0805", "0805", "SMD", 2, 300],
    [12, "C3, C4", "CL10B104KB8NNNC", "Samsung Electro-Mechanics", "100nF 50V X7R Capacitor 0603", "0603", "SMD", 2, 300],
    [13, "R1, R2, R3", "RC0603FR-0710KL", "Yageo", "10k Ohm 1% SMD Resistor 0603 (EN/IO0 Pull-up)", "0603", "SMD", 3, 450],
]

out_dir = r"c:\Users\Lapidusamara\Desktop\blutooth hastane\uretim_teklif_dosyalari"
create_xlsx(os.path.join(out_dir, "1_BLE_Etiket_Tag_BOM_Listesi_2000_Adet.xlsx"), "BLE_Tag_BOM", tag_bom_rows)
create_xlsx(os.path.join(out_dir, "2_ESP32_Uzun_Menzil_Gateway_BOM_Listesi_150_Adet.xlsx"), "ESP32_Gateway_BOM", gw_bom_rows)

# Ayrıca CSV versiyonlarını da üretelim (bazı portallar CSV de kabul eder)
import csv
with open(os.path.join(out_dir, "1_BLE_Etiket_Tag_BOM_Listesi.csv"), "w", newline="", encoding="utf-8-sig") as f:
    csv.writer(f).writerows(tag_bom_rows)

with open(os.path.join(out_dir, "2_ESP32_Uzun_Menzil_Gateway_BOM_Listesi.csv"), "w", newline="", encoding="utf-8-sig") as f:
    csv.writer(f).writerows(gw_bom_rows)

print("BOM Excel ve CSV dosyalari basariyla olusturuldu!")

