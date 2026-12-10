import plistlib, shutil, subprocess, sys, tempfile
from pathlib import Path
stage, output = map(Path, sys.argv[1:3]); version = sys.argv[3]
with tempfile.TemporaryDirectory() as temp:
    root = Path(temp)
    app = root / 'Install OLL Digitizing Suite.app'
    contents = app / 'Contents'
    resources = contents / 'Resources'
    resources.mkdir(parents=True)
    (contents / 'MacOS').mkdir()
    shutil.copytree(stage / 'Application', resources / 'Application')
    shutil.copy2(stage / 'Application' / 'logo.icns', resources / 'logo.icns')
    shutil.copy2(stage / 'Install OLL.command', resources / 'Install OLL.command')
    shutil.copy2(stage / 'Uninstall OLL.command', root / 'Uninstall OLL.command')
    (root / 'Uninstall OLL.command').chmod(0o755)
    (contents / 'Info.plist').write_bytes(plistlib.dumps(dict(CFBundleName='Install OLL Digitizing Suite', CFBundleIdentifier='com.ourlegacylives.digitizing.setup', CFBundleExecutable='setup', CFBundleIconFile='logo.icns', CFBundlePackageType='APPL', CFBundleVersion=version, CFBundleShortVersionString=version)))
    exe = contents / 'MacOS' / 'setup'
    exe.write_text('#!/bin/bash\nset -e\nRES="$(cd "$(dirname "$0")/../Resources" && pwd)"\nexec /usr/bin/open -a Terminal "$RES/Install OLL.command"\n')
    exe.chmod(0o755)
    subprocess.run(['codesign','--force','--sign','-',str(app)],check=True)
    subprocess.run(['hdiutil','create','-ov','-volname','OLL Digitizing Suite','-srcfolder',str(root),'-format','UDZO',str(output)],check=True)
    subprocess.run(['hdiutil','verify',str(output)],check=True)
