@echo off
rem Double-click launcher. All logic lives in start.ps1.
rem Arguments are passed through: start.bat -Dev, start.bat -Reindex
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0start.ps1" %*
if errorlevel 1 pause
