@echo off
cd /d "%~dp0"
".venv\Scripts\python.exe" -m backend.local
if errorlevel 1 pause
