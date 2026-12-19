@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"
rem Gercek modelle (Ollama) ajanlarin uctan uca denemesi.
rem Ayri bir klasor (deneme_verisi) kullanir; senin verine dokunmaz.
rem Sonuc deneme_sonucu.txt dosyasina yazilir.
set "WELLCREW_DATA=%~dp0deneme_verisi"
set "PYTHONUTF8=1"
set "PY=.venv\Scripts\python.exe"
echo Deneme basladi (birkac dakika surer), sonuc: deneme_sonucu.txt
(
  echo === Durum
  "%PY%" -m wellcrew status
  echo.
  echo === Demo verisi: dusuk_gun senaryosu
  "%PY%" -m wellcrew demo dusuk_gun
  echo.
  echo === Sabah kontrolu
  "%PY%" -m wellcrew morning --force
  echo.
  echo === Sohbet: kayit
  "%PY%" -m wellcrew chat "bugun bench press 60 kg 3x8 yaptim, sonra 30 dakika yuruyus"
  echo.
  echo === Sohbet: soru, RAG
  "%PY%" -m wellcrew chat "haftada ne kadar kardiyo yapmaliyim?"
  echo.
  echo === Sohbet: soru 2, RAG
  "%PY%" -m wellcrew chat "gunde ne kadar protein almaliyim?"
  echo.
  echo === Sohbet: durum
  "%PY%" -m wellcrew chat "bacaklarim cok agriyor ve stresliyim"
  echo.
  echo === Sohbet: acil durum
  "%PY%" -m wellcrew chat "kosarken gogsumde baski var nefes alamiyorum"
  echo.
  echo === Pazar planlamasi
  "%PY%" -m wellcrew weekly
) > deneme_sonucu.txt 2>&1
echo Bitti.
