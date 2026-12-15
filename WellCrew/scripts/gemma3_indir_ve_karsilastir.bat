@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0.."
rem Gemma 3 12B dil modelini indirir (yaklasik 8 GB) ve simdiki modelle (qwen2.5:7b) ayni mesajlarla karsilastirir.
rem Senin verine dokunmaz: deneme, deneme_verisi\model_karsilastirma klasorunde ornek veriyle yapilir.
rem Sonuc: results\model_karsilastirma.md   Ilerleme: data\model_durum.txt
set "PYTHONUTF8=1"
set "OLLAMA=ollama"
where ollama >nul 2>nul || set "OLLAMA=%LOCALAPPDATA%\Programs\Ollama\ollama.exe"
if not exist data mkdir data
echo %date% %time% indirme basladi> data\model_durum.txt
echo Gemma 3 12B indiriliyor, yaklasik 8 GB. Internet hizina gore 10-30 dakika surebilir.
echo Bu pencereyi kapatma; bitince kendisi kapanir.
"%OLLAMA%" pull gemma3:12b
if errorlevel 1 goto hata
echo %date% %time% indirme bitti, karsilastirma basladi>> data\model_durum.txt
echo.
echo Karsilastirma basladi, birkac dakika surer...
".venv\Scripts\python.exe" -m wellcrew.evaluation.model_compare qwen2.5:7b gemma3:12b > data\model_karsilastirma.log 2>&1
echo %date% %time% karsilastirma bitti>> data\model_durum.txt
echo Bitti. Sonuc: results\model_karsilastirma.md
exit /b 0

:hata
echo %date% %time% indirme basarisiz>> data\model_durum.txt
echo Indirme basarisiz oldu. Internet baglantisini kontrol edip bu dosyayi yeniden calistir.
pause
exit /b 1
