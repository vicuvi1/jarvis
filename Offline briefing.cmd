@echo off
cd /d "%~dp0"
".venv\Scripts\python.exe" -B -m ui.offline_brief
if errorlevel 1 pause
