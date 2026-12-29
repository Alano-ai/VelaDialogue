@echo off
setlocal EnableExtensions DisableDelayedExpansion
cd /d "%~dp0"
if exist "dist\Vela-Orb.exe" (
    start "" "dist\Vela-Orb.exe"
    exit /b
)
if exist "orb\target\release\vela-orb.exe" (
    start "" "orb\target\release\vela-orb.exe"
    exit /b
)
echo Build the standalone Rust preview first. See orb\README.md.
pause
exit /b 1
