@echo off
setlocal
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\health-check.ps1"
exit /b %ERRORLEVEL%
