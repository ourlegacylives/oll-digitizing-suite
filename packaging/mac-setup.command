#!/bin/bash
set -e
cd "$(dirname "$0")"
DEST="$HOME/Applications/OLL Digitizing Suite"
mkdir -p "$HOME/Applications"
if [ -e "$DEST" ]; then
  echo 'An installation already exists. To retry dependency setup, open Install tools.command in that folder.'
  read -r -p 'Press Enter to close'; exit 1
fi
mkdir "$DEST"
cp -R "$(pwd)/Application/." "$DEST/"
exec /bin/bash "$DEST/Install tools.command"
