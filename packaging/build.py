import os, sys, shutil, zipfile, subprocess
from pathlib import Path
version=sys.argv[1]
root=Path.cwd(); out=root/'release-output'; stage=root/'setup-stage'
common=['launcher.py','update-config.json','requirements.txt','create_shortcut.py','logo.ico','logo.icns','install_handbrake.py','Install tools.command','Start.command']
for platform in ('windows','mac'):
    dest=stage/platform/('Application' if platform=='mac' else '')
    dest.mkdir(parents=True,exist_ok=True)
    with zipfile.ZipFile(out/'release.zip') as z: z.extractall(dest)
    for name in common: shutil.copy2(root/name,dest/name)
    if platform=='windows':
        shutil.copy2(root/'packaging/windows-setup.bat',dest/'Install tools.bat')
        shutil.copy2(root/'packaging/windows-start.bat',dest/'Start.bat')
    else:
        for name in ('Install tools.command','Start.command'): (dest/name).chmod(0o755)
        p=stage/'mac'/'Install OLL.command'; shutil.copy2(root/'packaging/mac-setup.command',p); p.chmod(0o755)
        u=stage/'mac'/'Uninstall OLL.command'; shutil.copy2(root/'packaging/mac-uninstall.command',u); u.chmod(0o755)
        shutil.copy2(u,dest/'Uninstall OLL.command')
        subprocess.run([sys.executable, str(root/'packaging/build_mac.py'), str(stage/'mac'), str(out/'OLL-Setup.dmg'), version],check=True)
subprocess.run(['makensis','packaging/windows.nsi'],check=True)
