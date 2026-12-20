@echo off
setlocal EnableExtensions DisableDelayedExpansion
cd /d "%~dp0"
set "PYTHONPATH="
set "PYTHONHOME="
set "PYTHONNOUSERSITE=1"
set "PY=.tools\runtime\cpython-3.11-windows-x86_64-none\pythonw.exe"
if exist "%PY%" goto :launch
set "PY=.tools\desktop\Scripts\pythonw.exe"
if exist ".tools\deployed" if exist "%PY%" goto :launch
call Setup.cmd --no-start
if errorlevel 1 (
    pause
    exit /b 1
)
:launch
start "" "%PY%" -B -X utf8 "live\voice_app.py"
