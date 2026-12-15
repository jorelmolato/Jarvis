@echo off
cd /d "%~dp0"
set "JARVIS_PYTHON=.venv\Scripts\python.exe"
if exist ".venv-kokoro\Scripts\python.exe" set "JARVIS_PYTHON=.venv-kokoro\Scripts\python.exe"
if not exist "%JARVIS_PYTHON%" (
  echo Python environment not found. See README.md for setup.
  pause
  exit /b 1
)
"%JARVIS_PYTHON%" -m jarvis.app
if errorlevel 1 pause
