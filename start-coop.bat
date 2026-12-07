@echo off
rem Start this BEFORE the game. Close it with Ctrl+C when you are done.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" call setup.bat nopause
".venv\Scripts\python.exe" -m detroit_coop run %*
pause
