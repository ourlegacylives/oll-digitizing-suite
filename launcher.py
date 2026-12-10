import json, os, subprocess, sys, tempfile, shutil, time
from pathlib import Path
import updater
R=Path(__file__).resolve().parent; U=R/'.updates'; U.mkdir(exist_ok=True)
os.environ['OLL_INSTALL_ROOT']=str(R); os.environ['PATH']=str(R/'bin')+os.pathsep+os.environ.get('PATH','')
active=U/'active'; ready=U/'ready'; pending=U/'pending'; lock=U/'lock'
# OS-held lock is released even if the launcher crashes.
f=open(lock,'a+b'); f.write(b'0'); f.flush(); f.seek(0)
try:
    if os.name=='nt':
        import msvcrt; msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1)
    else:
        import fcntl; fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
except OSError: sys.exit('OLL is already running.')
def selected():
    if active.exists():
        v=active.read_text().strip(); updater.version(v); p=U/v
        if (p/'suite.py').is_file(): return p
    return R
def launch(p, trial=False):
    ready.unlink(missing_ok=True)
    child=subprocess.Popen([sys.executable,str(p/'suite.py')],cwd=R)
    if trial:
        while child.poll() is None and not ready.exists(): time.sleep(.2)
        if ready.exists():
            tmp=U/'active.tmp'; tmp.write_text(p.name); os.replace(tmp,active)
    return child.wait()
def install(old):
    config=json.loads((R/'update-config.json').read_text()); m=updater.verify((pending/'manifest').read_bytes(),config)
    if updater.version(m['version'])<=updater.version((old/'version.txt').read_text().strip()): raise ValueError('Not a newer release')
    temp=Path(tempfile.mkdtemp(dir=U)); dest=temp/'payload'
    try:
        updater.unpack((pending/'release.zip').read_bytes(),m,dest)
        target=U/m['version']
        if target.exists(): shutil.rmtree(target)
        dest.rename(target); return target
    finally: shutil.rmtree(temp,ignore_errors=True)
p=selected(); rc=launch(p)
while rc==42 and pending.exists():
    old=p
    try: p=install(old)
    except Exception as e:
        (U/'notice').write_text('Update could not be installed: '+str(e)); shutil.rmtree(pending,ignore_errors=True); p=old; rc=launch(p); continue
    shutil.rmtree(pending,ignore_errors=True)
    rc=launch(p,trial=True)
    if not ready.exists():
        (U/('failed-'+p.name)).touch(); (U/'notice').write_text('Update failed to start. Previous version restored.'); p=old; rc=launch(p)
    else:
        tmp=U/'active.tmp'; tmp.write_text(p.name); os.replace(tmp,active)
sys.exit(rc)
