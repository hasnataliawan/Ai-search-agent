@echo off
rem Paper trading on REAL launches with fake money. Dashboard: http://127.0.0.1:8787
cd /d "%~dp0"
call .venv\Scripts\activate.bat
start "" http://127.0.0.1:8787
python -m memebot run --record
pause
