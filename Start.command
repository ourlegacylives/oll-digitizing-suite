#!/bin/bash
cd "$(dirname "$0")"
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
if [ ! -x .venv/bin/python ]; then
  echo 'First-time setup required. Open Install tools.command.'
  read -r -p 'Press Enter to close'; exit 1
fi
.venv/bin/python launcher.py
