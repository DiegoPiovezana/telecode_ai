@echo off
setlocal
cd /d "%~dp0"
".venv\Scripts\python.exe" -B run.py --register-account
pause
