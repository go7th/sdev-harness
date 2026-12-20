"""Maintainer-produced baseline. Business operations cannot regenerate it."""
import hashlib
import json
from pathlib import Path
from core.store import ROOT
PROTECTED=('core','adapters','schemas','web','scripts','tests','docs')
EXTRA=('project-blueprint.json','business/project_extension.py','README.md','.env.example','.gitignore','business/extension.py','business/tools/registry.py','AGENTS.md','business/AGENTS.md','pyproject.toml','requirements.lock','scripts/maintain-baseline.py')

def protected_files(root=ROOT):
    paths=set()
    for directory in PROTECTED:
        for p in (root/directory).rglob('*'):
            if p.is_file() and '__pycache__' not in p.parts and p.suffix not in ('.pyc',): paths.add(p.relative_to(root).as_posix())
    for name in EXTRA:
        if (root/name).is_file(): paths.add(name)
    return sorted(paths)

def hashes(root=ROOT):
    return {p:hashlib.sha256((root/p).read_bytes()).hexdigest() for p in protected_files(root)}

def check(root=ROOT):
    try: baseline=json.loads((root/'integrity-baseline.json').read_text())['files']
    except (FileNotFoundError,ValueError,KeyError): return {'ok':False,'error':'trusted baseline missing/invalid'}
    actual=hashes(root)
    changed=[p for p in baseline if p in actual and baseline[p]!=actual[p]]
    missing=sorted(set(baseline)-actual.keys()); added=sorted(actual.keys()-baseline.keys())
    return {'ok':not(changed or missing or added),'changed':changed,'missing':missing,'added':added,'covered':len(baseline),
            'limitation':'same-identity process can alter both code and baseline; use read-only deployment and externally trusted baseline head'}

def scope_check(paths,root=ROOT):
    allowed=('business/modules/','business/relations/','business/workflows/','business/fixtures/')
    denied=[]
    for raw in paths:
        p=Path(raw)
        try: relative=(root/p).resolve().relative_to(root.resolve()).as_posix()
        except ValueError: denied.append(raw); continue
        # Tool implementation code is independently maintained, business data edits only.
        if relative!='business/tools/contracts.json' and not any(relative.startswith(x) for x in allowed): denied.append(raw)
        elif not relative.endswith('.json'): denied.append(raw)
    return {'ok':not denied,'denied':denied,'allowed':'structured business JSON only; schemas/allowlisted implementation contracts still enforced by factory'}
