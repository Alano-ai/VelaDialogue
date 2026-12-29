@echo off
setlocal EnableExtensions DisableDelayedExpansion
cd /d "%~dp0.."
set "PYTHONNOUSERSITE=1"
set "PYTHONPATH="
set "PYTHONHOME="
set "UV_NO_CONFIG=1"
set "UV_HTTP_TIMEOUT=120"
set "UV_HTTP_RETRIES=5"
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
set "tries=0"
:download
if exist "%ZIP%" goto :verify
if exist "%ZIP%.part" for %%A in ("%ZIP%.part") do if "%%~zA"=="16060919" goto :complete
set /a tries+=1 >nul
if %tries% GTR 5 exit /b 1
echo Download attempt %tries% of 5. Resuming any partial download...
curl.exe -q -fLSs --proto "=https" --connect-timeout 20 --speed-limit 1024 --speed-time 90 -C - --output "%ZIP%.part" "https://github.com/astral-sh/uv/releases/download/0.13.15/uv-x86_64-pc-windows-msvc.zip"
if "%ERRORLEVEL%"=="33" goto :restart
if "%ERRORLEVEL%"=="36" goto :restart
goto :download
:restart
if exist "%ZIP%.part" type nul > "%ZIP%.part"
goto :download
:complete
move /Y "%ZIP%.part" "%ZIP%" >nul || exit /b 1
:verify
powershell.exe -NoLogo -NoProfile -NonInteractive -Command "$ErrorActionPreference='Stop'; $sha=[Security.Cryptography.SHA256]::Create(); if(([BitConverter]::ToString($sha.ComputeHash([IO.File]::ReadAllBytes($env:ZIP)))).Replace('-','') -ne 'acd56d3aa1f34368c52f7f5d3230abdf3e17f43247c396c0096821f5219b5c6c'){throw 'Invalid uv archive. Check .tools/uv-0.13.15.zip'}; Add-Type -AssemblyName System.IO.Compression.FileSystem; [IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($env:UV))|Out-Null; $a=[IO.Compression.ZipFile]::OpenRead($env:ZIP); try {[IO.Compression.ZipFileExtensions]::ExtractToFile($a.GetEntry('uv.exe'),$env:UV+'.tmp',$true);[IO.File]::Move($env:UV+'.tmp',$env:UV)} finally {$a.Dispose()}"
if errorlevel 1 exit /b 1
:python
echo [2/4] Preparing isolated Python 3.11...
if not exist "%PY%" "%UV%" venv --managed-python --python 3.11.18 "%VENV%" || exit /b 1
echo [3/4] Installing local Python packages...
"%UV%" pip install --python "%PY%" --only-binary :all: --require-hashes -r deploy\desktop.lock
if errorlevel 1 exit /b 1
echo [4/4] Checking model library and preparing the selected profile...
"%PY%" -I -B -X utf8 -u deploy\install.py %*
exit /b %ERRORLEVEL%
