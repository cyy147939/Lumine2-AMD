@echo off
setlocal
cd /d "%~dp0"
python -B training/capture_step.py --gui
if errorlevel 1 pause
