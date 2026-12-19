@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo Birim testleri:
".venv\Scripts\python.exe" -m pytest -q tests
echo.
echo Kayit ajani dogrulugu (model + kural tabanli):
".venv\Scripts\python.exe" -m wellcrew.evaluation.logging_eval --models qwen2.5:7b --zero-shot
echo.
echo Guvenlik denetcisi:
".venv\Scripts\python.exe" -m wellcrew.evaluation.safety_eval --models qwen2.5:7b
echo.
echo Ogrenme deneyi (simulasyon):
".venv\Scripts\python.exe" -m wellcrew.evaluation.learning_experiment
echo.
echo Sonuclar results klasorunde.
pause
