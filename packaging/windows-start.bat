@echo off
cd /d "%~dp0"
set "PATH=%LOCALAPPDATA%\Microsoft\WinGet\Links;%PATH%"
.venv\Scripts\python.exe launcher.py
if errorlevel 1 pause
