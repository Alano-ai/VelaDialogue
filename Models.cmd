@echo off
setlocal EnableExtensions DisableDelayedExpansion
cd /d "%~dp0"
set "PYTHONPATH="
set "PYTHONHOME="
set "PYTHONNOUSERSITE=1"
set "PY=.tools\runtime\cpython-3.11-windows-x86_64-none\python.exe"
if exist "%PY%" goto :launch
set "PY=.tools\desktop\Scripts\python.exe"
if exist ".tools\deployed" if exist "%PY%" goto :launch
echo Run Setup.cmd or Setup-Qwen4.cmd first.
pause
exit /b 1
:launch
"%PY%" -B -X utf8 "live\manage.py" %*
if errorlevel 1 (
    if "%~1"=="" pause
    exit /b 1
)
