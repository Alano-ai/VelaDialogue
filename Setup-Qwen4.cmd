@echo off
setlocal
cd /d "%~dp0"
echo Qwen4 + Serena. NVIDIA CUDA only. Allow 75 GB free for a fresh install.
echo This selects the full profile. For the lightweight CPU edition use Setup.cmd.
if "%~1"=="" pause
call Setup.cmd --full %*
exit /b %ERRORLEVEL%
