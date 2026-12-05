@echo off
setlocal
cd /d "%~dp0"
python -B training/time_stats.py %*
