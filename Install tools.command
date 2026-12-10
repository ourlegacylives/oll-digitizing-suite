#!/bin/bash
set -e
cd "$(dirname "$0")"
trap 'rc=$?; if [ "$rc" -ne 0 ]; then echo "Setup did not finish. Review the error above and reopen this installer to retry."; read -r -p "Press Enter to close" || true; fi' EXIT
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
if ! command -v brew >/dev/null 2>&1; then
  echo 'Homebrew is needed to install the digitizing tools.'
  echo 'The official Homebrew installer may request your Mac password and approval to install developer tools.'
  installer=$(mktemp -t oll-homebrew)
  /usr/bin/curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh -o "$installer"
  /bin/bash "$installer"
  rm -f "$installer"
fi
if [ "$(uname -m)" = arm64 ] && [ -x /opt/homebrew/bin/brew ]; then
  eval "$(/opt/homebrew/bin/brew shellenv)"
elif [ -x /usr/local/bin/brew ]; then
  eval "$(/usr/local/bin/brew shellenv)"
fi
command -v brew >/dev/null || { echo 'Homebrew was not found after installation.'; exit 1; }
echo 'Installing Python and digitizing tools...'
brew install python@3.12 python-tk@3.12 ffmpeg handbrake
"$(brew --prefix python@3.12)/bin/python3.12" -m venv .venv
.venv/bin/python -m pip install --prefer-binary -r requirements.txt
.venv/bin/python -c 'import tkinter, cv2, numpy, PIL'
command -v ffmpeg >/dev/null
command -v ffprobe >/dev/null
command -v HandBrakeCLI >/dev/null
.venv/bin/python create_shortcut.py
echo 'Setup complete. Open OLL Digitizing Suite on your desktop.'
read -r -p 'Press Enter to close' || true
