@echo off
setlocal EnableExtensions DisableDelayedExpansion
cd /d "%~dp0"
set "RUST=%CD%\.tools\orb-rust"
set "CARGO_TARGET_DIR=%CD%\orb\target"
if not exist "%RUST%\bin\cargo.exe" goto :compile
set "PATH=%RUST%\bin;%RUST%\lib\rustlib\x86_64-pc-windows-gnu\bin\self-contained;%RUST%\mingw64\bin;%PATH%"
set "CARGO_HOME=%RUST%\cache"
set "CARGO_TARGET_DIR=%RUST%\target"
:compile
rem Source locations in Rust panic messages should not expose the local Cargo cache.
rem Encoded flags retain paths with spaces. Preserve any explicit caller flags.
if defined CARGO_ENCODED_RUSTFLAGS goto :build
if defined RUSTFLAGS goto :build
set "REGISTRY=%CARGO_HOME%"
if not defined REGISTRY set "REGISTRY=%USERPROFILE%\.cargo"
for %%D in ("%REGISTRY%") do set "CARGO_ENCODED_RUSTFLAGS=--remap-path-prefix=%%~fD=/cargo"
:build
echo Building VelaDialogue desktop components...
cargo build --locked --release --workspace --manifest-path orb\Cargo.toml
if errorlevel 1 (
    echo Build failed. Use a Windows x64 Rust toolchain or a package containing dist\Vela-Orb.exe.
    exit /b 1
)
if not exist "dist" mkdir "dist"
copy /y "%CARGO_TARGET_DIR%\release\vela-orb.exe" "dist\Vela-Orb.exe" >nul
if errorlevel 1 (
    echo Close the preview and voice orb before rebuilding.
    exit /b 1
)
copy /y "%CARGO_TARGET_DIR%\release\vela-settings.exe" "dist\Vela-Settings.exe" >nul || exit /b 1
copy /y "%CARGO_TARGET_DIR%\release\vela_audio.dll" "dist\vela_audio.dll" >nul || exit /b 1
echo Ready: Vela-Orb.exe, Vela-Settings.exe and vela_audio.dll
exit /b 0
