@echo off
echo This empties the rehearsal data and starts again. Press Ctrl+C to cancel.
pause
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0uat.ps1" reset
pause
