"""Install official Windows HandBrakeCLI into the local bin directory."""
import json, platform, re, subprocess, tempfile, urllib.request, zipfile, shutil, os
from pathlib import Path

ROOT = Path(__file__).resolve().parent

def request(url):
    return urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent':'OLL-Digitizing-Suite','Accept':'application/vnd.github+json'}), timeout=90)

def works(path):
    try:
        return subprocess.run([str(path), '--version'], capture_output=True, timeout=30).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False

def main():
    if platform.system() != 'Windows':
        raise RuntimeError('This installer is for Windows only.')
    dest = ROOT / 'bin' / 'HandBrakeCLI.exe'
    if works(dest):
        print('HandBrakeCLI already installed.'); return
    machine = (os.environ.get('PROCESSOR_ARCHITEW6432') or os.environ.get('PROCESSOR_ARCHITECTURE') or platform.machine()).lower()
    arch = {'amd64':'x86_64','x86_64':'x86_64','arm64':'arm64','aarch64':'arm64'}.get(machine)
    if not arch: raise RuntimeError('Unsupported Windows architecture: '+machine)
    with request('https://api.github.com/repos/HandBrake/HandBrake/releases/latest') as response:
        release = json.load(response)
    pattern = r'HandBrakeCLI-[\d.]+-win-'+arch+r'\.zip'
    assets = [a for a in release['assets'] if re.fullmatch(pattern,a['name'],re.I)]
    if len(assets)!=1: raise RuntimeError('No matching official HandBrakeCLI ZIP found for '+arch)
    asset=assets[0]; url=asset['browser_download_url']
    if not url.startswith('https://github.com/HandBrake/HandBrake/releases/download/'):
        raise RuntimeError('Unexpected download URL')
    dest.parent.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as temp:
        temp=Path(temp); archive=temp/'download.zip'
        print('Downloading '+asset['name']+' ...',flush=True)
        with request(url) as response, archive.open('wb') as out: shutil.copyfileobj(response,out)
        import hashlib
        digest=asset.get('digest')
        if digest and digest.startswith('sha256:'):
            with archive.open('rb') as f: actual=hashlib.file_digest(f,'sha256').hexdigest()
            if actual != digest[7:]: raise RuntimeError('Download checksum mismatch')
        with zipfile.ZipFile(archive) as z:
            matches=[n for n in z.namelist() if Path(n).name.lower()=='handbrakecli.exe']
            if len(matches)!=1: raise RuntimeError('Unexpected archive contents')
            candidate=temp/'HandBrakeCLI.exe'
            with z.open(matches[0]) as src, candidate.open('wb') as out: shutil.copyfileobj(src,out)
        if not works(candidate): raise RuntimeError('Downloaded HandBrakeCLI could not start')
        os.replace(candidate,dest)
    print('HandBrakeCLI installed successfully.')

if __name__=='__main__':
    try: main()
    except Exception as exc:
        raise SystemExit('HandBrakeCLI setup failed: '+str(exc))
