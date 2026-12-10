"""Create a per-user desktop launcher pointing to this installation."""
import os, sys, subprocess, plistlib, shlex
from pathlib import Path
ART = Path(__file__).resolve().parent
ROOT = Path(os.environ.get("OLL_INSTALL_ROOT", ART))
NAME = 'OLL Digitizing Suite'
if sys.platform == 'win32':
    env = dict(os.environ, OLL_SHORTCUT_ROOT=str(ROOT), OLL_ICON_ROOT=str(ART))
    script = r'''
$ErrorActionPreference = 'Stop'
$root = $env:OLL_SHORTCUT_ROOT
$desktop = [Environment]::GetFolderPath('DesktopDirectory')
$w = New-Object -ComObject WScript.Shell
$s = $w.CreateShortcut((Join-Path $desktop 'OLL Digitizing Suite.lnk'))
$s.TargetPath = Join-Path $root 'Start.bat'
$s.WorkingDirectory = $root
$s.IconLocation = (Join-Path $env:OLL_ICON_ROOT 'logo.ico') + ',0'
$s.Save()
'''
    subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-Command',script],env=env,check=True)
elif sys.platform == 'darwin':
    app = Path.home() / 'Desktop' / (NAME + '.app')
    contents = app / 'Contents'
    if app.exists():
        info = contents / 'Info.plist'
        if not info.exists() or plistlib.loads(info.read_bytes()).get('CFBundleIdentifier') != 'com.ourlegacylives.digitizing.launcher':
            raise RuntimeError('Desktop application already exists; move it before retrying.')
    for folder in ('MacOS','Resources'):
        (contents/folder).mkdir(parents=True,exist_ok=True)
    import shutil
    shutil.copyfile(ART/'logo.icns',contents/'Resources'/'logo.icns')
    (contents/'Info.plist').write_bytes(plistlib.dumps({'CFBundleName':NAME,'CFBundleDisplayName':NAME,'CFBundleIdentifier':'com.ourlegacylives.digitizing.launcher','CFBundleExecutable':'launch','CFBundleIconFile':'logo.icns','CFBundlePackageType':'APPL','CFBundleVersion':'1','NSCameraUsageDescription':'Capture videotapes','NSMicrophoneUsageDescription':'Capture tape audio'}))
    launch=contents/'MacOS'/'launch'
    launch.write_text('#!/bin/bash\nexport PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"\ncd '+shlex.quote(str(ROOT))+' || exit 1\nexec .venv/bin/python launcher.py\n')
    launch.chmod(0o755)
    subprocess.run(['/usr/bin/touch',str(app)],check=True)
else:
    raise SystemExit('Desktop shortcut setup supports Windows and macOS only.')
print('Desktop shortcut created: '+NAME)
