@echo off
setlocal
rem Install Python, FFmpeg, web and ASR (faster-whisper) dependencies into a local virtual environment.
rem The default 'web' profile now includes requirements/asr.txt, so the text-window sync stage works out of the box.
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\install.ps1" -InstallSystemDeps %*
set "install_exit=%ERRORLEVEL%"
if not "%install_exit%"=="0" echo Installation failed. See the error above.
pause
exit /b %install_exit%
