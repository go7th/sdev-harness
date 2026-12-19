import json
from pathlib import Path
from core.store import canonical,ROOT
from core.integrity import check,scope_check,hashes
from core.security import HUMAN


def test_audit_hash_lookup_chain_redaction_and_tamper(h):
    with h.store.tx() as c:
        hash=h.store.audit(c,'tester','check',{'nested':{'password':'private'},'safe':'visible'},'task-example')
    records=h.store.trail(hash)
    assert records[0]['payload']['nested']['password']=='[REDACTED]'
    assert h.store.verify_chain()['ok']
    with h.store.tx() as c: c.execute("UPDATE audit SET payload=? WHERE hash=?",(canonical({'safe':'tampered'}),hash))
    assert not h.store.verify_chain()['ok']


def test_framework_integrity_covers_checker_and_scope_boundary(tmp_path):
    for directory in ('core','adapters','scripts','schemas','web','tests'): (tmp_path/directory).mkdir()
    for name in ('AGENTS.md','business/AGENTS.md','pyproject.toml','requirements.lock','core/integrity.py','scripts/maintain-baseline.py'):
        p=tmp_path/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_text('original')
    base=hashes(tmp_path)
    assert 'core/integrity.py' in base and 'scripts/maintain-baseline.py' in base
    (tmp_path/'integrity-baseline.json').write_text(json.dumps({'files':base}))
    assert check(tmp_path)['ok']
    (tmp_path/'core/integrity.py').write_text('tampered')
    result=check(tmp_path)
    assert not result['ok'] and result['changed']==['core/integrity.py']
    (tmp_path/'adapters/hidden.py').write_text('new')
    assert 'adapters/hidden.py' in check(tmp_path)['added']
    assert scope_check(['business/modules/example.json','business/tools/contracts.json'])['ok']
    assert not scope_check(['core/service.py','business/../adapters/http.py','business/tools/registry.py','/tmp/outside.json'])['ok']


def test_current_baseline():
    result=check();assert result['ok'],result
