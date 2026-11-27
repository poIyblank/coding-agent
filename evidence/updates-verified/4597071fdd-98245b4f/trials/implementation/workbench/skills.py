from pathlib import Path
import re
import yaml

from .common import sha

def parse_skill(path):
    path = Path(path)
    if path.is_symlink() or path.parent.is_symlink(): raise ValueError('Skill symlinks are forbidden')
    text = path.read_text()
    if len(text.encode()) > 64000: raise ValueError('Skill exceeds 64 KB')
    parts = text.split('---', 2)
    if len(parts) != 3 or parts[0].strip(): raise ValueError('Expected YAML frontmatter')
    meta = yaml.safe_load(parts[1])
    if not isinstance(meta, dict): raise ValueError('Frontmatter must be a mapping')
    name, desc = meta.get('name'), meta.get('description')
    if not isinstance(name, str) or not re.fullmatch(r'[a-z0-9]+(?:-[a-z0-9]+)*', name) or len(name)>64:
        raise ValueError('Invalid skill name')
    if path.parent.name != name: raise ValueError('Skill name must match directory name')
    if not isinstance(desc, str) or not 1 <= len(desc.strip()) <= 1024: raise ValueError('Invalid description')
    if not parts[2].strip(): raise ValueError('Skill instructions are empty')
    metadata=meta.get('metadata',{})
    if not isinstance(metadata,dict) or any(not isinstance(k,str) or not isinstance(v,str) for k,v in metadata.items()):
        raise ValueError('metadata must map strings to strings')
    return dict(name=name, description=desc, text=text, hash=sha(text), metadata=meta.get('metadata', {}))

def discover(roots, disabled=()):
    found, errors = {}, []
    for root in roots:
        root = Path(root)
        if not root.exists(): continue
        for path in sorted(root.glob('*/SKILL.md'))[:200]:
            try:
                item = parse_skill(path)
                if item['name'] not in disabled:
                    found.setdefault(item['name'], item)
            except (ValueError, OSError, yaml.YAMLError) as exc:
                errors.append(dict(path=str(path), error=type(exc).__name__+': '+str(exc)))
    return found, errors
