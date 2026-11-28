@echo off
chcp 65001 >nul
echo ========================================================================
echo  EcoPulse Karar Destek Paneli - Yerel Cevrimdisi Sunucu Baslatiliyor...
echo ========================================================================
echo Tarayici aciliyor: http://127.0.0.1:8765
start "" "http://127.0.0.1:8765"
python -m http.server 8765 --bind 127.0.0.1 --directory "%~dp0"
pause
