@echo off
cd /d "%~dp0"
echo [BASLAT] Hastane BLE sunum sunucusu baslatiliyor...
python pc_sunucu_ve_tarayici.py %*
if errorlevel 1 (
  echo.
  echo [HATA] Sunucu baslatilamadi.
  echo   - Python kurulu mu? https://www.python.org/downloads/  (Add to PATH kutusu acik!)
  echo   - Kutuphaneler kurulu mu?  pip install -r requirements.txt
  echo.
  pause
)
