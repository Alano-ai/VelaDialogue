@echo off
setlocal EnableExtensions DisableDelayedExpansion
cd /d "%~dp0"
call deploy\bootstrap.cmd %*
if errorlevel 1 (
    echo Setup did not complete. Check the error above and retry.
    if /i not "%~1"=="--no-start" if /i not "%~2"=="--no-start" pause
    exit /b 1
)
if /i "%~1"=="--no-start" exit /b 0
if /i "%~2"=="--no-start" exit /b 0
call Start-Voice.cmd
exit /b %ERRORLEVEL%
