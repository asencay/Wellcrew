@echo off
rem Dil modeli secmek icin bilgisayarin bellegini (RAM) ve ekran kartini data\sistem_bilgisi.txt dosyasina yazar.
rem Sadece bilgi okur, hicbir ayari degistirmez.
cd /d "%~dp0.."
if not exist data mkdir data
set "OLLAMA=ollama"
where ollama >nul 2>nul || set "OLLAMA=%LOCALAPPDATA%\Programs\Ollama\ollama.exe"
(
  echo [RAM - GB]
  powershell -NoProfile -Command "[math]::Round((Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory / 1GB, 1)"
  echo [Islemci]
  powershell -NoProfile -Command "(Get-CimInstance Win32_Processor).Name"
  echo [Ekran karti]
  powershell -NoProfile -Command "(Get-CimInstance Win32_VideoController).Name"
  echo [NVIDIA ekran karti bellegi]
  nvidia-smi --query-gpu=name,memory.total,memory.used --format=csv,noheader
  echo [Ollama modelleri]
  "%OLLAMA%" list
) > data\sistem_bilgisi.txt 2>&1
