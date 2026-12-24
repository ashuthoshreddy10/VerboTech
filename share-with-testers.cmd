@echo off
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0share-with-testers.ps1" %*
pause
