@echo off
cd /d "%~dp0"
py -3 -m pip install --prefer-binary -r requirements.txt
if errorlevel 1 (
 echo Python package installation failed.
 pause
 exit /b 1
)
py -3 -c "import cv2, numpy, PIL"
if errorlevel 1 (
 pause
 exit /b 1
)
winget install --id Gyan.FFmpeg -e --accept-package-agreements --accept-source-agreements
py -3 install_handbrake.py
if errorlevel 1 (
 echo HandBrakeCLI installation failed. Check your internet connection and retry setup.
 pause
 exit /b 1
)
py -3 create_shortcut.py
if errorlevel 1 (
 echo Desktop shortcut creation failed. You can still use Start.bat.
 pause
 exit /b 1
)
echo Setup complete. Open OLL Digitizing Suite on your desktop.
pause
