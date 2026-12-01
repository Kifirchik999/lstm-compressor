@echo off
setlocal
cd /d "%~dp0"
if /I "%~1"=="--no-pause" set "LAB_NO_PAUSE=1"
set "PYTHON310="
if defined LAB_PYTHON call :try_python "%LAB_PYTHON%"
if defined LAB_PYTHON if not defined PYTHON310 goto not_found
if defined PYTHON310 goto found
for /f "delims=" %%P in ('py -3.10 -c "import sys; print(sys.executable)" 2^>nul') do call :try_python "%%P"
if defined PYTHON310 goto found
for /f "delims=" %%P in ('where python 2^>nul') do call :try_python "%%P"
if defined PYTHON310 goto found
call :try_python "%LOCALAPPDATA%\Programs\Python\Python310\python.exe"
if defined PYTHON310 goto found
call :try_python "%ProgramFiles%\Python310\python.exe"
if defined PYTHON310 goto found
call :try_python "%SystemDrive%\Python310\python.exe"
if defined PYTHON310 goto found
if defined pythonLocation call :try_python "%pythonLocation%\python.exe"
if not defined PYTHON310 goto not_found

:found
echo Python 3.10: "%PYTHON310%"
if exist ".venv\Scripts\python.exe" goto install
"%PYTHON310%" -m venv .venv
if errorlevel 1 goto failed

:install
".venv\Scripts\python.exe" -I -c "import sys; sys.exit(sys.version_info[:2] != (3, 10))"
if errorlevel 1 goto wrong_venv
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto failed
".venv\Scripts\python.exe" -c "import torch, numpy; assert torch.__version__ == '2.5.1+cpu'; assert numpy.__version__ == '1.26.4'"
if errorlevel 1 goto failed
echo Ready. Start run.bat to compress and restore enwik5.
if not defined LAB_NO_PAUSE pause
exit /b 0

:try_python
if defined PYTHON310 exit /b 0
if not exist "%~1" exit /b 0
"%~1" -I -c "import sys; sys.exit(sys.version_info[:2] != (3, 10))" >nul 2>&1
if not errorlevel 1 set "PYTHON310=%~1"
exit /b 0

:not_found
echo ERROR: Python 3.10 was not found. Install Python 3.10, then retry.
echo Or set LAB_PYTHON to the full path of your Python 3.10 executable.
goto failed

:wrong_venv
echo ERROR: .venv uses another Python version. Extract the lab into a new folder.

:failed
echo Setup failed. Read the error above. First installation requires internet.
if not defined LAB_NO_PAUSE pause
exit /b 1
