#!/bin/bash
set -eu
DEST="$HOME/Applications/OLL Digitizing Suite"
if [ ! -d "$DEST" ] || [ -L "$DEST" ]; then echo 'No supported OLL installation found.'; exit 1; fi
if /usr/bin/pgrep -f "$DEST/.*(launcher|suite)\.py" >/dev/null; then echo 'Close OLL before uninstalling.'; exit 1; fi
read -r -p 'Finish all recordings and close OLL. Remove application launchers and files? [y/N] ' answer
case "$answer" in y|Y|yes|YES) ;; *) exit 0;; esac
APP="$HOME/Desktop/OLL Digitizing Suite.app"
if [ -f "$APP/Contents/Info.plist" ] && [ "$(/usr/libexec/PlistBuddy -c 'Print CFBundleIdentifier' "$APP/Contents/Info.plist" 2>/dev/null || true)" = com.ourlegacylives.digitizing.launcher ]; then
  /bin/rm -rf "$APP"
fi
# Preserve the entire installation in a recovery folder, including any recordings.
BACKUP="$HOME/Applications/OLL Digitizing Suite - Removed $(date +%Y%m%d-%H%M%S)"
[ ! -e "$BACKUP" ] || exit 1
/bin/mv "$DEST" "$BACKUP"
echo "OLL removed from its installation location. All files retained at: $BACKUP"
echo 'Shared tools were not removed. Review the recovery folder before deleting it.'
read -r -p 'Press Enter to close' || true
