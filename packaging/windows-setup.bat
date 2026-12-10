@echo off
setlocal
cd /d "%~dp0"
set "PATH=%LOCALAPPDATA%\Microsoft\WindowsApps;%LOCALAPPDATA%\Microsoft\WinGet\Links;%PATH%"
set "PY=%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
if not exist "%PY%" (
  winget install --id Python.Python.3.12 -e --scope user --accept-package-agreements --accept-source-agreements --disable-interactivity
)
if not exist "%PY%" goto fail
"%PY%" -m venv .venv || goto fail
.venv\Scripts\python.exe -m pip install --prefer-binary -r "%~dp0requirements.txt" || goto fail
.venv\Scripts\python.exe -c "import tkinter, cv2, numpy, PIL, cryptography" || goto fail
where ffmpeg >nul 2>&1
if errorlevel 1 winget install --id Gyan.FFmpeg -e --accept-package-agreements --accept-source-agreements --disable-interactivity
where ffmpeg >nul 2>&1 || goto fail
where ffprobe >nul 2>&1 || goto fail
.venv\Scripts\python.exe install_handbrake.py || goto fail
.venv\Scripts\python.exe create_shortcut.py || goto fail
exit /b 0
:fail
echo Setup could not finish. Check your internet connection and WinGet availability, then retry.
pause
exit /b 1
