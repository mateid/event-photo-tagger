@echo off
rem Double-clicking a .ps1 opens an editor, so this opens run.ps1 for you.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0run.ps1" %*
if errorlevel 1 pause
