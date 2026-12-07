@echo off
rem Builds the packaged app into dist\Relay Co-op (needs setup.bat to have run once).
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" call setup.bat nopause
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check pyinstaller
".venv\Scripts\python.exe" packaging\make_icon.py
".venv\Scripts\python.exe" -m PyInstaller --noconfirm --clean --distpath dist --workpath build packaging\relay-coop.spec
if errorlevel 1 exit /b 1
if not exist "dist\Relay Co-op\portraits" mkdir "dist\Relay Co-op\portraits"
copy /y "portraits\README.txt" "dist\Relay Co-op\portraits\" >nul
copy /y "README.md" "dist\Relay Co-op\" >nul
echo.
echo Built: dist\Relay Co-op\Relay Co-op.exe
if "%1"=="" pause
