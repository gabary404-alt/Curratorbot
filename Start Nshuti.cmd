@echo off
setlocal
cd /d "%~dp0"
set "PY=.venv\Scripts\python.exe"
if not exist "%PY%" (
  echo The local Python environment is missing. See README.md for setup.
  pause
  exit /b 1
)
rem Stationary presentation only. Robot audio uses the browser's selected speaker.
set "ENABLE_MOTION=false"
set "ROBOT_TRANSPORT=mock"
set "GOOGLE_SEARCH_GROUNDING=false"
set "CURRATOR_MODE=rehearsal"
"%PY%" -c "from currator.config import GEMINI_KEY; raise SystemExit(0 if GEMINI_KEY else 1)"
if not errorlevel 1 set "CURRATOR_MODE=live"
echo Nshuti is starting in %CURRATOR_MODE% mode. Movement is disabled.
echo Open http://127.0.0.1:8000 in Chrome or Edge after startup.
echo Press Ctrl+C in this window to stop.
"%PY%" -m uvicorn currator.main:app --host 127.0.0.1 --port 8000 --no-access-log
if errorlevel 1 pause
