@echo off
rem Demo against a FAKE market on your computer (made-up data). Dashboard: http://127.0.0.1:8787
cd /d "%~dp0"
call .venv\Scripts\activate.bat
start "fake market (close this window to stop it)" cmd /k ".venv\Scripts\python.exe tools\fake_market.py"
timeout /t 3 >nul
start "" http://127.0.0.1:8787
python -m memebot --config config.demo.yaml run
pause
