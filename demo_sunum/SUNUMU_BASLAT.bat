@echo off
title Hastane BLE Sunum Sunucusu
cd /d "%~dp0"
echo ========================================================
echo   HASTANE BLE ODA-KAPI SUNUM SUNUCUSU BASLATILIYOR
echo   Tarayici adresi: http://localhost:8000
echo ========================================================
start "" "http://localhost:8000"
python pc_sunucu_ve_tarayici.py
pause
