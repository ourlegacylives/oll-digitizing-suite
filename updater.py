"""Signed release feed; no network activity until an administrator configures it."""
import base64, hashlib, io, json, os, re, ssl, urllib.request, zipfile
from pathlib import Path
ROOT=Path(os.environ.get('OLL_INSTALL_ROOT',Path(__file__).resolve().parent))
FILES={'suite.py','tape_digitizer.py','disc_ripper.py','native_cd.py','embedded.py','logo.png','updater.py','version.txt'}
LEGACY_FILES=FILES.copy()
FILES.update({'logo.ico','logo.icns','create_shortcut.py'})
LIMIT=25*1024*1024

def fetch(url,limit):
    if not url.startswith('https://'): raise ValueError('HTTPS required')
    with urllib.request.urlopen(url,timeout=20,context=ssl.create_default_context()) as r:
        if not r.geturl().startswith('https://'): raise ValueError('HTTPS required')
        data=r.read(limit+1)
    if len(data)>limit: raise ValueError('Download too large')
    return data

def version(s):
    if not re.fullmatch(r'\d+\.\d+\.\d+',s): raise ValueError('Invalid version')
    return tuple(map(int,s.split('.')))

def verify(raw,config):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    envelope=json.loads(raw); payload=base64.b64decode(envelope['payload'],validate=True)
    Ed25519PublicKey.from_public_bytes(base64.b64decode(config['public_key'],validate=True)).verify(base64.b64decode(envelope['signature'],validate=True),payload)
    m=json.loads(payload); version(m['version']); return m

def unpack(data,m,dest):
    if hashlib.sha256(data).hexdigest()!=m['sha256']: raise ValueError('Release checksum mismatch')
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        names=set(z.namelist())
        if names not in (FILES,LEGACY_FILES) or len(z.infolist())!=len(names) or sum(i.file_size for i in z.infolist())>LIMIT: raise ValueError('Unexpected release contents')
        dest.mkdir(parents=True,exist_ok=False)
        for name in names: (dest/name).write_bytes(z.read(name))
    if (dest/'version.txt').read_text().strip()!=m['version']: raise ValueError('Version mismatch')
    for p in dest.glob('*.py'): compile(p.read_bytes(),str(p),'exec')

def check(current):
    config=json.loads((ROOT/'update-config.json').read_text())
    if not config.get('feed') or not config.get('public_key'): return None
    raw=fetch(config['feed'],65536); m=verify(raw,config)
    if version(m['version'])<=version(current): return None
    if (ROOT/'.updates'/('failed-'+m['version'])).exists(): return None
    data=fetch(m['url'],LIMIT)
    if hashlib.sha256(data).hexdigest()!=m['sha256']: raise ValueError('Release checksum mismatch')
    return raw,data,m['version']
