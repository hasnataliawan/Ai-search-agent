@echo off
rem Tests every API (feed, RPC, metadata, prices, X if configured) and prints the raw evidence.
cd /d "%~dp0"
call .venv\Scripts\activate.bat
python -m memebot check
pause
