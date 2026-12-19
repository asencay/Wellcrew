@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0.."
rem Sunumdan once hizli kontrol: Ollama ve Gemma 3 12B cevap veriyor mu, testler geciyor mu?
rem Ayri bir klasor (deneme_verisi) kullanir; senin verine dokunmaz.
rem Sonuc results\sunum_kontrol.txt dosyasina yazilir.
set "OLLAMA="
where ollama >nul 2>nul && set "OLLAMA=ollama"
if not defined OLLAMA set "OLLAMA=%LOCALAPPDATA%\Programs\Ollama\ollama.exe"
"%OLLAMA%" list >nul 2>nul
if errorlevel 1 (
    echo Ollama baslatiliyor...
    start "" /min "%OLLAMA%" serve
    timeout /t 8 /nobreak >nul
)
if not exist results mkdir results
set "WELLCREW_DATA=%~dp0..\deneme_verisi"
set "WELLCREW_MODEL=gemma3:12b"
set "PYTHONUTF8=1"
set "PY=.venv\Scripts\python.exe"
echo Kontrol basladi (birkac dakika surer), sonuc: results\sunum_kontrol.txt
(
  echo === Zaman: %date% %time%
  echo.
  echo === Ollama modelleri
  "%OLLAMA%" list
  echo.
  echo === Durum
  "%PY%" -m wellcrew status
  echo.
  echo === Demo verisi
  "%PY%" -m wellcrew demo dusuk_gun
  echo.
  echo === Sohbet: kayit
  "%PY%" -m wellcrew chat "bugun bench press 60 kg 3x8 yaptim, sonra 30 dakika yuruyus"
  echo.
  echo === Sohbet: soru
  "%PY%" -m wellcrew chat "haftada ne kadar kardiyo yapmaliyim?"
  echo.
  echo === Birim testleri
  "%PY%" -m pytest -q tests
  echo.
  echo SON
) > results\sunum_kontrol.txt 2>&1
echo Bitti.
