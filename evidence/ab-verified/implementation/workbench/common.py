import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import uuid

from agent.storage import atomic_bytes

ROOT = Path(__file__).resolve().parent.parent

def ident(prefix):
    return prefix + '-' + uuid.uuid4().hex[:12]

def safe_id(value):
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,80}', value):
        raise ValueError('Invalid ID')
    return value

def read_json(path, default=None):
    path = Path(path)
    return json.loads(path.read_text()) if path.exists() else default

def save_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_bytes(path, json.dumps(value, ensure_ascii=False, indent=2).encode())

def sha(value):
    return hashlib.sha256(value if isinstance(value, bytes) else value.encode()).hexdigest()

def load_env(path):
    # Explicit opt-in. No shell execution, substitutions, or tracing of secrets.
    for line in Path(path).read_text().splitlines():
        if not line.strip() or line.lstrip().startswith('#'):
            continue
        if line.startswith('unset '):
            for name in line[6:].split():
                os.environ.pop(name, None)
            continue
        text = line[7:] if line.startswith('export ') else line
        name, value = text.split('=', 1)
        if not re.fullmatch(r'[A-Z][A-Z0-9_]*', name):
            raise ValueError('Invalid environment variable')
        words = shlex.split(value)
        if len(words) != 1:
            raise ValueError('Invalid environment value')
        os.environ[name] = words[0]

def redact(value):
    def fields(x):
        if isinstance(x,dict):return {k:('[REDACTED]' if any(s in k.upper() for s in ['API_KEY','PASSWORD','SECRET','AUTHORIZATION']) else fields(v)) for k,v in x.items()}
        if isinstance(x,list):return [fields(v) for v in x]
        return x
    value=fields(value)
    text = json.dumps(value, ensure_ascii=False)
    for name, secret in os.environ.items():
        if any(x in name for x in ['API_KEY', 'TOKEN', 'PASSWORD', 'SECRET']) and len(secret) >= 8:
            text = text.replace(secret, '[REDACTED]')
    return json.loads(text)
