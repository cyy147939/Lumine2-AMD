@echo off
setlocal
cd /d "%~dp0"
python -B live_session.py --game nishuihan --dry-run --focus-mode resume
if errorlevel 1 pause
