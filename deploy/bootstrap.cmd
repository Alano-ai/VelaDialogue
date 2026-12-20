@echo off
setlocal EnableExtensions DisableDelayedExpansion
cd /d "%~dp0.."
set "PYTHONNOUSERSITE=1"
set "PYTHONPATH="
set "PYTHONHOME="
set "UV_NO_CONFIG=1"
set "UV_PYTHON_INSTALL_DIR=%CD%\.tools\python"
set "UV_CACHE_DIR=%CD%\.tools\uv-cache"
set "UV_PYTHON_BIN_DIR=%CD%\.tools\bin"
set "UV_LINK_MODE=copy"
set "UV=%CD%\.tools\uv-0.13.15\uv.exe"
set "VENV=%CD%\.tools\desktop"
set "PY=%VENV%\Scripts\python.exe"
if not exist ".tools" mkdir ".tools" || exit /b 1
if exist "%UV%" goto :python
echo [1/4] Fetching portable uv 0.13.15 for Windows x64...
set "ZIP=%CD%\.tools\uv-0.13.15.zip"
if not exist "%ZIP%" curl.exe -q --fail --location --retry 4 --connect-timeout 20 --output "%ZIP%.part" "https://github.com/astral-sh/uv/releases/download/0.13.15/uv-x86_64-pc-windows-msvc.zip" || exit /b 1
if not exist "%ZIP%" move /Y "%ZIP%.part" "%ZIP%" >nul || exit /b 1
powershell.exe -NoLogo -NoProfile -NonInteractive -Command "$ErrorActionPreference='Stop'; $sha=[Security.Cryptography.SHA256]::Create(); if(([BitConverter]::ToString($sha.ComputeHash([IO.File]::ReadAllBytes($env:ZIP)))).Replace('-','') -ne 'acd56d3aa1f34368c52f7f5d3230abdf3e17f43247c396c0096821f5219b5c6c'){throw 'Invalid uv archive. Check .tools/uv-0.13.15.zip'}; Add-Type -AssemblyName System.IO.Compression.FileSystem; [IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($env:UV))|Out-Null; $a=[IO.Compression.ZipFile]::OpenRead($env:ZIP); try {[IO.Compression.ZipFileExtensions]::ExtractToFile($a.GetEntry('uv.exe'),$env:UV+'.tmp',$true);[IO.File]::Move($env:UV+'.tmp',$env:UV)} finally {$a.Dispose()}"
if errorlevel 1 exit /b 1
:python
echo [2/4] Preparing isolated Python 3.11...
if not exist "%PY%" "%UV%" venv --managed-python --python 3.11 "%VENV%" || exit /b 1
echo [3/4] Installing local Python packages...
"%UV%" pip install --python "%PY%" --only-binary :all: -r deploy\desktop.txt
if errorlevel 1 exit /b 1
echo [4/4] Checking model library and preparing the selected profile...
"%PY%" -I -B -X utf8 -u deploy\install.py %*
exit /b %ERRORLEVEL%
