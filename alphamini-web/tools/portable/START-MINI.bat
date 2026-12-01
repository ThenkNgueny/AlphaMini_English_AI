@echo off
setlocal
cd /d "%~dp0"
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\start-portable.ps1"
if errorlevel 1 echo See logs folder for details.
echo.
pause
