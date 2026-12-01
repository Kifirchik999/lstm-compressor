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
if defined PYTHON310 goto found

:bootstrap
echo Python 3.10 was not found. Downloading the official Python 3.10.11 installer...
set "INSTALLER=%TEMP%\lstm-python-3.10.11-%RANDOM%-%RANDOM%.exe"
set "PYTHON_TARGET=%LOCALAPPDATA%\Programs\Python\Python310"
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -Command "$ErrorActionPreference='Stop'; $ProgressPreference='SilentlyContinue'; [Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12; Invoke-WebRequest -UseBasicParsing -TimeoutSec 180 -Uri 'https://www.python.org/ftp/python/3.10.11/python-3.10.11-amd64.exe' -OutFile $env:INSTALLER; Import-Module (Join-Path $PSHOME 'Modules\Microsoft.PowerShell.Security\Microsoft.PowerShell.Security.psd1'); $sig=Get-AuthenticodeSignature -LiteralPath $env:INSTALLER; if ($sig.Status -ne 'Valid' -or $sig.SignerCertificate.Subject -notlike '*Python Software Foundation*') { throw 'Python installer signature check failed.' }"
if errorlevel 1 goto download_failed
echo Installing Python 3.10.11 for the current user. Please wait...
start "" /wait "%INSTALLER%" /quiet /norestart InstallAllUsers=0 PrependPath=0 Include_launcher=0 Include_test=0 Include_doc=0 AssociateFiles=0 Shortcuts=0 TargetDir="%PYTHON_TARGET%"
set "INSTALL_EXIT=%ERRORLEVEL%"
del /q "%INSTALLER%" >nul 2>&1
if not "%INSTALL_EXIT%"=="0" if not "%INSTALL_EXIT%"=="3010" goto install_failed
call :try_python "%PYTHON_TARGET%\python.exe"
if not defined PYTHON310 goto install_failed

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
set "CANDIDATE=%~1"
if not "%CANDIDATE:WindowsApps=%"=="%CANDIDATE%" exit /b 0
"%~1" -I -c "import sys; sys.exit(sys.version_info[:2] != (3, 10))" >nul 2>&1
if not errorlevel 1 set "PYTHON310=%~1"
exit /b 0

:not_found
echo ERROR: LAB_PYTHON does not point to a working Python 3.10 executable.
goto failed

:download_failed
if exist "%INSTALLER%" del /q "%INSTALLER%" >nul 2>&1
echo ERROR: Could not download or verify Python from python.org. Check your internet connection.
echo You can install Python 3.10 manually and retry run.bat.
goto failed

:install_failed
echo ERROR: Python installation failed, exit code %INSTALL_EXIT%.
echo Install Python 3.10 manually or set LAB_PYTHON to its executable, then retry.
goto failed

:wrong_venv
echo ERROR: .venv uses another Python version. Extract the lab into a new folder.

:failed
echo Setup failed. Read the error above. First installation requires internet.
if not defined LAB_NO_PAUSE pause
exit /b 1
