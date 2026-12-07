@echo off
rem Opens the Relay Co-op app window (no console window stays open).
cd /d "%~dp0"
if not exist ".venv\Scripts\pythonw.exe" (
    echo The app is not set up yet. Run setup.bat first.
    pause
    exit /b 1
)
start "" ".venv\Scripts\pythonw.exe" -m detroit_coop app
