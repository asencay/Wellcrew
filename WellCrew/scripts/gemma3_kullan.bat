@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0.."
rem Kocun dil modelini Gemma 3 12B yapar (Ayarlar sayfasindaki Sistem / Dil modeli ayari ile ayni).
rem Eski modele donmek icin Ayarlar sayfasinda Sistem / Dil modeli kismina qwen2.5:7b yaz.
set "PYTHONUTF8=1"
if not exist data mkdir data
".venv\Scripts\python.exe" -m wellcrew model gemma3:12b > data\model_secimi.txt 2>&1
type data\model_secimi.txt
timeout /t 5 >nul
