@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"
echo ============================================
echo   WellCrew kurulumu (bir kez calistir)
echo ============================================
echo.

echo [1/6] Bilgisayar bilgisi
powershell -NoProfile -Command "$r=[math]::Round((Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory/1GB); Write-Host ('RAM: ' + $r + ' GB'); Get-CimInstance Win32_VideoController | ForEach-Object { Write-Host ('Ekran karti: ' + $_.Name) }; if ($r -lt 12) { Write-Host 'Not: RAM 12 GB altinda. Model yavas olabilir; Ayarlar sekmesinden qwen2.5:3b secebilirsin.' }"
echo.

echo [2/6] Python kontrol ediliyor
set "PY="
py -3.12 --version >nul 2>nul && set "PY=py -3.12"
if not defined PY py -3.13 --version >nul 2>nul && set "PY=py -3.13"
if not defined PY py -3.11 --version >nul 2>nul && set "PY=py -3.11"
if not defined PY if exist "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" set PY="%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
if not defined PY (
    echo Python bulunamadi, winget ile Python 3.12 kuruluyor...
    winget install -e --id Python.Python.3.12 --scope user --accept-package-agreements --accept-source-agreements
)
if not defined PY set PY="%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
echo Python: %PY%
echo.

echo [3/6] Sanal ortam ve kutuphaneler (birkac dakika surer)
if not exist ".venv\Scripts\python.exe" %PY% -m venv .venv
if not exist ".venv\Scripts\python.exe" (
    echo HATA: sanal ortam olusturulamadi. Python kurulumunu kontrol et.
    pause
    exit /b 1
)
".venv\Scripts\python.exe" -m pip install --upgrade pip >nul
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 (
    echo HATA: kutuphaneler kurulamadi. Yukaridaki hata mesajini kopyalayip Claude'a gonder.
    pause
    exit /b 1
)
echo.

echo [4/6] Ollama kontrol ediliyor
set "OLLAMA="
where ollama >nul 2>nul && set "OLLAMA=ollama"
if not defined OLLAMA if exist "%LOCALAPPDATA%\Programs\Ollama\ollama.exe" set "OLLAMA=%LOCALAPPDATA%\Programs\Ollama\ollama.exe"
if not defined OLLAMA (
    echo Ollama bulunamadi, winget ile kuruluyor...
    winget install -e --id Ollama.Ollama --accept-package-agreements --accept-source-agreements
)
if not defined OLLAMA set "OLLAMA=%LOCALAPPDATA%\Programs\Ollama\ollama.exe"
"%OLLAMA%" list >nul 2>nul
if errorlevel 1 (
    echo Ollama sunucusu baslatiliyor...
    start "" /min "%OLLAMA%" serve
    timeout /t 8 /nobreak >nul
)
echo.

echo [5/6] Modeller indiriliyor (ilk seferde 5 GB kadar, internet hizina gore surer)
"%OLLAMA%" pull qwen2.5:7b
"%OLLAMA%" pull nomic-embed-text
echo.

echo [6/6] Bilgi tabani ve hizli test
".venv\Scripts\python.exe" scripts\download_knowledge.py
".venv\Scripts\python.exe" -m wellcrew kb
".venv\Scripts\python.exe" -m pytest -q tests
echo.
echo ============================================
echo   Kurulum bitti. Baslatmak icin baslat.bat
echo ============================================
pause
