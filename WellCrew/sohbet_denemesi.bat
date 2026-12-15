@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"
rem Saglik, takviye ve ilac sorularini gercek modelle dener. Senin verine dokunmaz.
rem Sonuc sohbet_denemesi.txt dosyasina yazilir.
set "WELLCREW_DATA=%~dp0deneme_verisi_sohbet"
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
set "PY=.venv\Scripts\python.exe"
"%PY%" scripts\sohbet_denemesi.py > sohbet_denemesi.txt 2>&1
echo SON>> sohbet_denemesi.txt
