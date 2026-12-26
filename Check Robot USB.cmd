@echo off
setlocal
cd /d "%~dp0"
set "PY=.venv\Scripts\python.exe"
if not exist "%PY%" (
  echo The local Python environment is missing. See README.md for setup.
  pause
  exit /b 1
)
echo Unplug the motor drive before running this USB telemetry check.
echo This check reads controller telemetry only. Audio setup is separate.
"%PY%" -m currator.usb_check --choose
set "CHECK_EXIT=%ERRORLEVEL%"
pause
exit /b %CHECK_EXIT%
