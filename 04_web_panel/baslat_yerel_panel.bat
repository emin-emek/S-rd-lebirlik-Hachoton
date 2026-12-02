@echo off
chcp 65001 >nul
echo ========================================================================
echo  EcoPulse Karar Destek Paneli - Yerel Cevrimdisi Sunucu Baslatiliyor...
echo ========================================================================
pushd "%~dp0" || exit /b 1
echo Sunucu basladiginda tarayicida acin: http://127.0.0.1:8765
python -m http.server 8765 --bind 127.0.0.1
popd
pause
