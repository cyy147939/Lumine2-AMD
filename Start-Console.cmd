@echo off
setlocal
cd /d "%~dp0"
where python.exe >nul 2>&1
if errorlevel 1 (
  echo Python was not found. Install Python 3.13 or newer with Tcl/Tk.
  pause
  exit /b 1
)
python -B Lumine-Console.pyw
if errorlevel 1 pause
