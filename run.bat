@echo off
setlocal
cd /d "%~dp0"
if /I "%~1"=="--no-pause" set "LAB_NO_PAUSE=1"
echo LSTM lab: starting from "%CD%"
if not exist ".venv\Scripts\python.exe" goto setup
".venv\Scripts\python.exe" -I -c "import sys, torch, numpy; assert sys.version_info[:2] == (3, 10); assert torch.__version__ == '2.5.1+cpu'; assert numpy.__version__ == '1.26.4'" >nul 2>&1
if not errorlevel 1 goto run

:setup
echo Installing the Python 3.10 environment. This may take several minutes.
call "%~dp0setup.bat" --no-pause
if errorlevel 1 goto failed

:run
set "PYTHONUTF8=1"
if /I "%~1"=="--no-pause" goto demo
if "%~1"=="" goto demo
".venv\Scripts\python.exe" -u main.py %*
if errorlevel 1 goto failed
goto done

:demo
".venv\Scripts\python.exe" -u main.py
if errorlevel 1 goto failed

:done
echo Completed successfully. See the result folder.
if not defined LAB_NO_PAUSE pause
exit /b 0

:failed
echo ERROR: the lab did not finish. Read the error above.
if not defined LAB_NO_PAUSE pause
exit /b 1
