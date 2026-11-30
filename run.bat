@echo off
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
  echo Run setup.bat first.
  exit /b 1
)
.venv\Scripts\python.exe main.py verify --out results\local
if errorlevel 1 (
  echo Experiment failed. See results\local\benchmark.log and the console error.
  if /I not "%~1"=="--no-pause" pause
  exit /b 1
)
echo Done. Results: results\local\benchmark.json
if /I not "%~1"=="--no-pause" pause
exit /b 0
