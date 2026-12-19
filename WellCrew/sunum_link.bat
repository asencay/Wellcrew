@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"
title WellCrew link
rem Sunum icin: WellCrew'u sunum modunda acar ve Cloudflare ile gecici bir internet adresi (link) verir.
rem Link sadece bu pencere ve WellCrew penceresi acikken calisir. Sunumdan sonra ikisini de kapat.
rem Icinde sadece ornek veri olur (sunum_verisi klasoru); gercek verine dokunmaz. Her acilista link degisir.
if not exist ".venv\Scripts\python.exe" (
    echo Once kurulum.bat dosyasini calistir.
    pause
    exit /b 1
)
set "PYTHONUTF8=1"
set "CF=tools\cloudflared.exe"
set "CF_URL=https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-windows-amd64.exe"
if not exist "tools" mkdir tools
if exist "%CF%" goto indirildi
echo cloudflared indiriliyor: Cloudflare'in resmi programi, 60 MB civari, sadece ilk seferde...
if exist "tools\cloudflared.part" del "tools\cloudflared.part"
curl.exe -L --fail --retry 2 -o "tools\cloudflared.part" "%CF_URL%" || del "tools\cloudflared.part" >nul 2>nul
if not exist "tools\cloudflared.part" powershell -NoProfile -Command "$ProgressPreference='SilentlyContinue'; [Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12; Invoke-WebRequest -UseBasicParsing -Uri $env:CF_URL -OutFile 'tools\cloudflared.part'" || del "tools\cloudflared.part" >nul 2>nul
if exist "tools\cloudflared.part" move /y "tools\cloudflared.part" "%CF%" >nul
:indirildi
if not exist "%CF%" (
    echo HATA: cloudflared indirilemedi. Internete bagli oldugunu kontrol edip bu dosyaya yeniden cift tikla.
    pause
    exit /b 1
)
rem Onceki seferden acik kalan link ve uygulama varsa kapat
taskkill /im cloudflared.exe /f >nul 2>nul
powershell -NoProfile -Command "Get-NetTCPConnection -LocalPort 8501 -State Listen -ErrorAction SilentlyContinue | ForEach-Object { Stop-Process -Id $_.OwningProcess -Force }" >nul 2>nul
del /q "tools\link_log.txt" "tools\link_konsol.txt" "tools\link_durum.txt" "tools\port_8501.txt" "sunum_link.txt" >nul 2>nul
echo WellCrew sunum modunda aciliyor (ayri pencerede)...
start "WellCrew" cmd /c sunum_baslat.bat
start /b "" ".venv\Scripts\python.exe" scripts\sunum_link_bul.py
"%CF%" tunnel --no-autoupdate --url http://127.0.0.1:8501 --logfile "tools\link_log.txt" 2> "tools\link_konsol.txt"
echo.
echo Link kapandi. Yeniden acmak icin sunum_link.bat'a tekrar cift tikla.
pause
exit /b 0
