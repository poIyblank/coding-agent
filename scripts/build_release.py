"""Build a source/evidence archive; private env, caches and personal sessions excluded."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
import zipfile

sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
from workbench.common import ROOT,load_env

p=argparse.ArgumentParser();p.add_argument('--private-env');args=p.parse_args()
if args.private_env:load_env(args.private_env)
folders=['agent','workbench','mcp_servers','skills','market','datasets','tests','docs','examples','workspace','.github','scripts','evidence']
names=['README.md','requirements.txt','requirements.lock','policy.json','policy-hw2.json','workbench.json','.env.example','.gitignore','START-HW2.command']
files=[ROOT/name for name in names]
for folder in folders:
    files.extend(p for p in (ROOT/folder).rglob('*') if p.is_file() and '__pycache__' not in p.parts and p.suffix not in {'.pyc','.pyo'} and p.name!='.DS_Store' and not p.name.startswith('.agent-lock-'))
secrets=[value.encode() for name,value in os.environ.items() if any(word in name for word in ['API_KEY','TOKEN','PASSWORD','SECRET']) and len(value)>=8]
for file in files:
    if file.is_symlink():raise ValueError('Symlink in release: '+str(file))
    if file.name.startswith('.env') and file.name!='.env.example':raise ValueError('Private environment file in release')
    if any(secret in file.read_bytes() for secret in secrets):raise ValueError('Credential in release: '+str(file.relative_to(ROOT)))
manifest={str(file.relative_to(ROOT)):hashlib.sha256(file.read_bytes()).hexdigest() for file in sorted(files)}
destination=ROOT/'release';destination.mkdir(exist_ok=True)
(destination/'manifest.json').write_text(json.dumps(manifest,indent=2))
with zipfile.ZipFile(destination/'coding-agent-hw2.zip','w',compression=zipfile.ZIP_DEFLATED,compresslevel=9) as archive:
    for file in sorted(files):archive.write(file,file.relative_to(ROOT))
    archive.write(destination/'manifest.json','MANIFEST-HW2.json')
print('Files:',len(files),'ZIP MiB:',round((destination/'coding-agent-hw2.zip').stat().st_size/1048576,2),'credential scan: passed')
