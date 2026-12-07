@echo off
rem One-time setup: creates the Python environment and installs the libraries.
cd /d "%~dp0"
rem Without this, vgamepad's installer would try to put an older ViGEmBus driver over yours.
set VGAMEPAD_SKIP_VIGEMBUS_INSTALL=true
if not exist ".venv\Scripts\python.exe" python -m venv .venv
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -r requirements.txt
echo.
echo Setup finished.
if "%1"=="" pause
