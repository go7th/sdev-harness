#!/usr/bin/env python3
"""Explicit framework maintenance command. Never exposed by the business factory."""
import sys
import json
import hashlib
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from core.integrity import hashes
from core.store import ROOT,canonical
if '--framework-maintenance' not in sys.argv:
    raise SystemExit('Requires --framework-maintenance. Review protected changes independently before running.')
files=hashes(); head=hashlib.sha256(canonical(files).encode()).hexdigest()
(ROOT/'integrity-baseline.json').write_text(json.dumps({'schema_version':1,'algorithm':'sha256','head':head,'files':files},indent=2)+'\n')
print('Baseline written for',len(files),'files; publish head to an external trusted channel:',head)
