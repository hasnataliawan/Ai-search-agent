@echo off
rem One-time setup on Windows: creates .venv, installs packages, runs the offline tests.
cd /d "%~dp0"
where py >nul 2>nul
if %errorlevel%==0 (py -3 -m venv .venv) else (python -m venv .venv)
if not exist ".venv\Scripts\python.exe" (
  echo.
  echo Python 3.10 or newer is required. Install it from https://www.python.org/downloads/
  echo and tick "Add python.exe to PATH" during install. Then run setup.bat again.
  pause
  exit /b 1
)
call .venv\Scripts\activate.bat
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
if errorlevel 1 (
  echo Package install failed. Check your internet connection and run setup.bat again.
  pause
  exit /b 1
)
python -m pytest -q
echo.
echo Setup done. Next: double-click check.bat, then paper.bat
pause
