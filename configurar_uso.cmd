@echo off
setlocal
cd /d "%~dp0"
".venv\Scripts\python.exe" -B run.py --usage-login
pause
