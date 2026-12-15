@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"
rem Sunum icin WellCrew'u acar: ornek veri ("Bugun hazirlik dusuk" senaryosu) ve kurulu en iyi dil modeli.
rem Ayri bir klasor (sunum_verisi) kullanir; senin gercek verine (data klasoru) dokunmaz.
rem Her acilista ornek veri bastan yuklenir, yani her prova ayni yerden baslar.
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
"%OLLAMA%" list 2>nul | findstr /c:"gemma3:12b" >nul && set "WELLCREW_MODEL=gemma3:12b"
rem Daha once acilmis bir WellCrew acik kaldiysa kapat (8501 portunu dinleyen surec)
powershell -NoProfile -Command "Get-NetTCPConnection -LocalPort 8501 -State Listen -ErrorAction SilentlyContinue | ForEach-Object { Stop-Process -Id $_.OwningProcess -Force }" >nul 2>nul
set "WELLCREW_DATA=%~dp0sunum_verisi"
set "PYTHONUTF8=1"
echo Ornek veri yukleniyor...
".venv\Scripts\python.exe" -m wellcrew demo dusuk_gun
".venv\Scripts\python.exe" -c "from wellcrew import db; db.init_db(); db.set_setting('profile_confirmed', True)"
echo WellCrew aciliyor (sunum modu): http://localhost:8501
echo Kapatmak icin bu pencereyi kapat.
start "" cmd /c "timeout /t 8 /nobreak >nul & start http://localhost:8501"
".venv\Scripts\python.exe" -m streamlit run app.py --server.address 127.0.0.1
pause
