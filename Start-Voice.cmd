@echo off
setlocal
cd /d "%~dp0"
set "PY=%~dp0.tools\runtime\cpython-3.11-windows-x86_64-none\pythonw.exe"
if not exist "%PY%" (
    echo VelaDialogue needs the local runtime and model files.
    echo See docs\SETUP.md for the reference layout and model-free checks.
    pause
    exit /b 1
)
start "" "%PY%" -B "%~dp0live\voice_app.py"
endlocal
