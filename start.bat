@echo off
setlocal
rem Double-click launcher. All logic lives in start.ps1.
rem Arguments are passed through: start.bat -Dev, start.bat -Reindex
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0start.ps1" %*
set "START_EXIT=%ERRORLEVEL%"
if not "%START_EXIT%"=="0" pause
exit /b %START_EXIT%
