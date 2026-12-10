"""Administrator only. Keep the private key off stations and out of Git."""
import argparse,base64,json,hashlib,zipfile
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives import serialization
import updater
b64=lambda b:base64.b64encode(b).decode()
REPO="https://github.com/ourlegacylives/oll-digitizing-suite"
FEED=REPO+"/releases/latest/download/manifest.json"
p=argparse.ArgumentParser(); sub=p.add_subparsers(dest='cmd',required=True)
i=sub.add_parser('init'); i.add_argument('key',type=Path)
r=sub.add_parser('release'); r.add_argument('version'); r.add_argument('key',type=Path); r.add_argument('output',type=Path)
a=p.parse_args(); root=Path(__file__).resolve().parent
if a.cmd=='init':
    a.feed=FEED
    a.key=a.key.expanduser().resolve()
    if a.key.is_relative_to(root):p.error('Keep the private key outside the suite folder')
    k=Ed25519PrivateKey.generate()
    with a.key.open('xb') as f:f.write(k.private_bytes(serialization.Encoding.Raw,serialization.PrivateFormat.Raw,serialization.NoEncryption()))
    a.key.chmod(0o600); (root/'update-config.json').write_text(json.dumps({'feed':a.feed,'public_key':b64(k.public_key().public_bytes(serialization.Encoding.Raw,serialization.PublicFormat.Raw))},indent=2))
else:
    updater.version(a.version)
    a.url=REPO+'/releases/download/v'+a.version+'/release.zip'
    a.key=a.key.expanduser().resolve()
    config=json.loads((root/'update-config.json').read_text())
    key=Ed25519PrivateKey.from_private_bytes(a.key.read_bytes())
    if b64(key.public_key().public_bytes(serialization.Encoding.Raw,serialization.PublicFormat.Raw))!=config.get('public_key'):p.error('Signing key does not match configured public key')
    a.output.mkdir(parents=True,exist_ok=True); z=a.output/'release.zip'
    with zipfile.ZipFile(z,'w',zipfile.ZIP_DEFLATED) as f:
        for name in sorted(updater.FILES):
            if name=='version.txt':f.writestr(name,a.version+'\n')
            else:f.write(root/name,name)
    payload=json.dumps({'version':a.version,'url':a.url,'sha256':hashlib.sha256(z.read_bytes()).hexdigest()}).encode(); k=Ed25519PrivateKey.from_private_bytes(a.key.read_bytes()); (a.output/'manifest.json').write_text(json.dumps({'payload':b64(payload),'signature':b64(k.sign(payload))}))
