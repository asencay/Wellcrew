@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo Once kurulum.bat dosyasini calistir.
    pause
    exit /b 1
)
set "OLLAMA="
where ollama >nul 2>nul && set "OLLAMA=ollama"
if not defined OLLAMA set "OLLAMA=%LOCALAPPDATA%\Programs\Ollama\ollama.exe"
"%OLLAMA%" list >nul 2>nul
if errorlevel 1 (
    echo Ollama baslatiliyor...
    start "" /min "%OLLAMA%" serve
    timeout /t 8 /nobreak >nul
)
rem Daha once acilmis bir WellCrew acik kaldiysa kapat (8501 portunu dinleyen surec)
powershell -NoProfile -Command "Get-NetTCPConnection -LocalPort 8501 -State Listen -ErrorAction SilentlyContinue | ForEach-Object { Stop-Process -Id $_.OwningProcess -Force }" >nul 2>nul
echo WellCrew aciliyor: http://localhost:8501
echo Kapatmak icin bu pencereyi kapat.
start "" cmd /c "timeout /t 8 /nobreak >nul & start http://localhost:8501"
".venv\Scripts\python.exe" -m streamlit run app.py
pause
