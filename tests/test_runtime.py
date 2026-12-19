import copy
import json
import pytest
from core.store import Fault,canonical
from core.security import HUMAN,MACHINE,Principal
from core.executor import Interrupted,Executor
from core.contracts import Workflow
from conftest import create,assembled,ready
from test_factory import apply


def test_no_gate_can_be_skipped_or_forged(h):
    t=create(h)
    with pytest.raises(Fault): h.execute(t['id'],MACHINE)
    with pytest.raises(Fault): h.choose_test(t['id'],t['version'],'skip',None,HUMAN)
    with pytest.raises(Fault): h.confirm_final(t['id'],t['version'],'fake',HUMAN)
    fake=Principal('fake','machine',HUMAN.permissions)
    with pytest.raises(Fault,match='human'): h.confirm_judgment(t['id'],t['version'],'draft-only',None,fake)
    with h.store.connect() as c: assert c.execute('SELECT count(*) FROM drafts').fetchone()[0]==0


def test_full_cross_module_loop_and_idempotency_capture_reuse(h):
    t=ready(h)
    trace=t['discovery']; assert any(x.get('module')=='disputes' for x in trace)
    assert any(x['action']=='assemble upward' for x in trace)
    result=h.execute(t['id'],MACHINE)
    assert result['state']=='succeeded'
    assert result['result']['business_verification']=={'valid':True,'draft_count':2,'amount_cents':140050}
    assert result['captured_workflow'].startswith('wf-')
    assert h.execute(t['id'],MACHINE)['state']=='succeeded'
    with h.store.connect() as c:
        rows=c.execute('SELECT * FROM drafts').fetchall(); assert len(rows)==2
        assert {r['customer_id'] for r in rows}=={'c1','c3'}
        assert all(r['status']=='draft' for r in rows)
    w=h.registry.list(MACHINE)[0];assert w['status']=='candidate' and w['verified_scope']
    t2=h.create('复用流程',{'date':'2026-12-20'},MACHINE,w['id'])
    assert t2['state']=='awaiting_judgment'
    t2=h.confirm_judgment(t2['id'],t2['version'],'draft-only',None,HUMAN)
    assert any(x['action']=='reuse' for x in t2['discovery'])
    with pytest.raises(Fault): h.execute(t2['id'],MACHINE)
    t2=h.choose_test(t2['id'],t2['version'],'skip',None,HUMAN)
    t2=h.confirm_final(t2['id'],t2['version'],h.summary(t2['id'],HUMAN)['binding'],HUMAN)
    assert h.execute(t2['id'],MACHINE)['state']=='succeeded'
    assert len(h.registry.list(MACHINE))==1  # Equivalent plans deduplicated.
    assert h.store.verify_chain()['ok']

@pytest.mark.parametrize('mode,environment',[('sandbox',None),('environment','test-local')])
def test_test_environment_isolation(h,mode,environment):
    t=assembled(h)
    t=h.choose_test(t['id'],t['version'],mode,environment,HUMAN)
    assert t['test']['result']=='passed' and 'no credentials' in t['test']['isolation']
    with h.store.connect() as c:
        assert c.execute('SELECT count(*) FROM drafts').fetchone()[0]==0
        assert c.execute('SELECT count(*) FROM steps').fetchone()[0]==0
    with pytest.raises(Fault): h.execute(t['id'],MACHINE)


def test_failed_test_requires_retest_or_explicit_skip_and_new_final(h):
    t=assembled(h,{'date':'2026-12-20','fault':'verify'})
    with pytest.raises(Fault): h.choose_test(t['id'],t['version'],'environment','production',HUMAN)
    t=h.choose_test(t['id'],t['version'],'sandbox',None,HUMAN)
    assert t['state']=='test_failed'
    with pytest.raises(Fault): h.confirm_final(t['id'],t['version'],h.summary(t['id'],HUMAN)['binding'],HUMAN)
    with pytest.raises(Fault): h.execute(t['id'],MACHINE)
    t=h.choose_test(t['id'],t['version'],'skip',None,HUMAN)
    assert t['state']=='awaiting_final' and t['test']['result']=='explicitly_skipped'
    with pytest.raises(Fault): h.execute(t['id'],MACHINE)
    t=h.confirm_final(t['id'],t['version'],h.summary(t['id'],HUMAN)['binding'],HUMAN)
    t=h.execute(t['id'],MACHINE)
    assert t['state']=='compensated' and len(t['compensation']['completed'])==2
    with h.store.connect() as c: assert {r[0] for r in c.execute('SELECT status FROM drafts')}=={'retracted'}


def test_compensation_failure_keeps_pending_and_evidence(h):
    t=ready(h,{'date':'2026-12-20','fault':'compensation'},mode='skip')
    t=h.execute(t['id'],MACHINE)
    assert t['state']=='manual_required' and len(t['compensation']['pending'])==2
    assert not t['compensation']['completed']
    t=h.retry_compensation(t['id'],t['version'],HUMAN)
    assert t['state']=='manual_required'
    assert not h.registry.list(MACHINE)
    with h.store.connect() as c: assert {r[0] for r in c.execute('SELECT status FROM drafts')}=={'draft'}


def test_modified_plan_invalidates_old_final_and_optimistic_task_version(h):
    t=ready(h);old_binding=t['final_confirmation']['binding'];old_version=t['version']
    plan=copy.deepcopy(t['plan']);plan['steps'][1]['page_size']=1
    t=h.revise(t['id'],t['version'],MACHINE,plan=plan)
    assert t['state']=='awaiting_test' and t['final_confirmation'] is None and t['test'] is None
    with pytest.raises(Fault): h.execute(t['id'],MACHINE)
    with pytest.raises(Fault): h.choose_test(t['id'],old_version,'skip',None,HUMAN)
    t=h.choose_test(t['id'],t['version'],'skip',None,HUMAN)
    with pytest.raises(Fault,match='changed'): h.confirm_final(t['id'],t['version'],old_binding,HUMAN)


def test_changed_business_rules_invalidate_confirmations(h):
    t=ready(h)
    apply(h,[{'op':'update','entity':'node','id':'billing','expected_version':1,'value':{'summary':'changed rules'}}])
    changed=h.get(t['id'],HUMAN)
    assert changed['state']=='model_failed' and changed['final_confirmation'] is None
    with pytest.raises(Fault): h.execute(t['id'],MACHINE)
    t=h.revise(t['id'],changed['version'],HUMAN,params=changed['params'])
    assert t['state']=='awaiting_judgment' and t['understanding']['rules']['billing']==2


def test_document_version_mismatch_warns_and_blocks_assembly(h):
    doc=h.factory.inspect('billing',HUMAN)['documentation'];doc['implementation_version']='2'
    apply(h,[{'op':'update','entity':'node','id':'billing','expected_version':1,'value':{'documentation':doc}}])
    t=create(h);assert t['understanding']['warnings']
    t=h.confirm_judgment(t['id'],t['version'],'draft-only',None,HUMAN)
    assert t['state']=='failed' and 'unverified' in t['error']


def test_checkpoint_recovery_and_concurrent_execution_lease(h):
    t=ready(h)
    with pytest.raises(Interrupted): h.execute(t['id'],MACHINE,interrupt_after=2)
    with h.store.connect() as c:
        assert c.execute('SELECT count(*) FROM drafts').fetchone()[0]==1
    with h.store.tx() as c:
        t=h._load(c,t['id']);t['lease_until']=10**20;h._save(c,t)
    with pytest.raises(Fault,match='lease'): h.execute(t['id'],MACHINE)
    with h.store.tx() as c:
        t=h._load(c,t['id']);t['lease_until']=0;h._save(c,t)
    t=h.execute(t['id'],MACHINE)
    assert t['state']=='succeeded'
    with h.store.connect() as c: assert c.execute('SELECT count(*) FROM drafts').fetchone()[0]==2


def test_preconditions_rechecked_after_confirmation(h):
    t=ready(h)
    with pytest.raises(Interrupted): h.execute(t['id'],MACHINE,interrupt_after=1)
    with h.store.tx() as c: c.execute("UPDATE invoices SET disputed=1,version=version+1 WHERE id='i1'")
    t=h.execute(t['id'],MACHINE)
    assert t['state']=='failed' and 'eligibility changed' in t['error']
    with h.store.connect() as c: assert c.execute('SELECT count(*) FROM drafts').fetchone()[0]==0


def test_permissions_tool_contracts_and_scope(h):
    t=ready(h)
    limited=Principal('read-only','machine',frozenset({'execute','inspect','business.read'}))
    with pytest.raises(Fault) as e: h.execute(t['id'],limited)
    assert e.value.status==403
    exe=Executor(h.store)
    with pytest.raises(Fault): exe.validate_io({'type':'object','additionalProperties':False,'properties':{}},{'sql':'DROP TABLE'})
    with pytest.raises(Fault): exe.validate_io({'$ref':'https://example.org/steal'}, {})


def test_declarative_dag_bounds_pause_branch_paging_assertions(h):
    def modify(p):
        p['steps'][1]['page_size']=1;p['steps'][1]['approval']=True
        p['steps'][1]['when']={'path':'$steps.eligible.customers','op':'not_empty'}
        p['steps'][0]['assertions']=[{'path':'$result.customers','op':'count_lte','value':1000}]
    t=ready(h,mode='skip',plan_change=modify)
    t=h.execute(t['id'],MACHINE)
    assert t['state']=='awaiting_step_approval'
    with h.store.connect() as c: assert c.execute('SELECT count(*) FROM drafts').fetchone()[0]==0
    with pytest.raises(Fault): h.approve_step(t['id'],t['version'],MACHINE)
    t=h.approve_step(t['id'],t['version'],HUMAN)
    assert t['state']=='succeeded'
    with pytest.raises(Exception):
        p=copy.deepcopy(t['plan']);p['steps'][0]['depends_on']=['verify'];Workflow.model_validate(p)
    with pytest.raises(Exception):
        p=copy.deepcopy(t['plan']);p['steps'][1]['max_items']=10**9;Workflow.model_validate(p)


def test_bounded_loop_failure_no_silent_execution(h):
    t=ready(h,mode='skip',plan_change=lambda p:p['steps'][1].update(max_items=1))
    t=h.execute(t['id'],MACHINE)
    assert t['state']=='failed' and 'bounded loop' in t['error']


def test_reject_cancel_and_parameter_change(h):
    t=create(h); t=h.reject(t['id'],t['version'],HUMAN)
    assert t['state']=='rejected'
    t=h.revise(t['id'],t['version'],HUMAN,params={'date':'2026-12-02','customer_ids':['c1']})
    assert t['state']=='awaiting_judgment' and t['judgment_confirmation'] is None
    t=h.reject(t['id'],t['version'],HUMAN,True)
    assert t['state']=='cancelled'
    with pytest.raises(Fault): h.execute(t['id'],MACHINE)


def test_missing_atomic_capability_is_explicit_gap(h):
    apply(h,[{'op':'archive','entity':'tool','id':'create-draft','expected_version':1}])
    t=create(h);t=h.confirm_judgment(t['id'],t['version'],'draft-only',None,HUMAN)
    assert t['state']=='failed' and 'capability gap' in t['error']


def test_workflow_version_publication_and_dependency_compatibility(h):
    t=ready(h);t=h.execute(t['id'],MACHINE);w=h.registry.list(MACHINE)[0]
    with pytest.raises(Fault): h.registry.status(w['id'],'enabled',w['version'],MACHINE)
    w=h.registry.status(w['id'],'enabled',w['version'],HUMAN)
    assert w['version']==2
    with pytest.raises(Fault): h.registry.status(w['id'],'deprecated',1,HUMAN)
    w=h.registry.status(w['id'],'deprecated',2,HUMAN)
    t=h.create('复用流程',{'date':'2026-12-20'},MACHINE,w['id']);t=h.confirm_judgment(t['id'],t['version'],'draft-only',None,HUMAN)
    assert t['state']=='failed' and 'incompatible' in t['error']


def test_transient_retry_is_bounded_and_output_failure_rolls_back(h,monkeypatch):
    from business.tools.registry import IMPLEMENTATIONS
    original=IMPLEMENTATIONS['demo.eligibility.v1']['fn'];calls=[]
    def transient(c,inputs,ctx):
        calls.append(1)
        if len(calls)==1: raise Fault('transient adapter unavailable',503)
        return original(c,inputs,ctx)
    monkeypatch.setitem(IMPLEMENTATIONS['demo.eligibility.v1'],'fn',transient)
    t=ready(h,mode='skip',plan_change=lambda p:p['steps'][0].update(retries=1))
    t=h.execute(t['id'],MACHINE)
    assert t['state']=='succeeded' and len(calls)==2
    assert any(r['kind']=='tool.retry' for r in h.store.trail(task_id=t['id']))


def test_invalid_tool_output_rolls_back_business_write(h,monkeypatch):
    from business.tools.registry import IMPLEMENTATIONS
    original=IMPLEMENTATIONS['demo.create_draft.v1']['fn']
    def invalid(c,inputs,ctx):
        original(c,inputs,ctx)
        return {'invalid':'not a contract output'}
    monkeypatch.setitem(IMPLEMENTATIONS['demo.create_draft.v1'],'fn',invalid)
    t=ready(h,mode='skip');t=h.execute(t['id'],MACHINE)
    assert t['state']=='failed' and 'schema validation' in t['error']
    with h.store.connect() as c: assert c.execute('SELECT count(*) FROM drafts').fetchone()[0]==0


def test_interrupted_compensation_recovers_completed_checkpoints(h,monkeypatch):
    from core.executor import Executor
    t=ready(h,{'date':'2026-12-20','fault':'verify'},mode='skip')
    original=Executor.compensate
    def crash(executor,task,actor,epoch):
        raise Interrupted()
    monkeypatch.setattr(Executor,'compensate',crash)
    with pytest.raises(Interrupted): h.execute(t['id'],MACHINE)
    t=h.get(t['id'],MACHINE);assert t['state']=='compensating'
    with pytest.raises(Fault,match='lease'): h.execute(t['id'],MACHINE)
    with h.store.tx() as c:
        t=h._load(c,t['id']);t['lease_until']=0;h._save(c,t)
    monkeypatch.setattr(Executor,'compensate',original)
    t=h.execute(t['id'],MACHINE)
    assert t['state']=='compensated' and len(t['compensation']['completed'])==2


def test_fabricated_workflow_evidence_cannot_enable(h):
    t=assembled(h)
    w=copy.deepcopy(t['plan']);w['id']='fake-evidence';w['verified_scope']=[{'evidence_hash':'f'*64}]
    with h.store.tx() as c: h.registry.save(c,w,HUMAN)
    with pytest.raises(Fault,match='evidence'): h.registry.status(w['id'],'enabled',1,HUMAN)


def test_deferred_preparation_recovery_and_live_progress(h):
    t=h.create('逾期草稿',{'date':'2026-12-20'},MACHINE,defer=True)
    assert t['state']=='understanding'
    with pytest.raises(Fault,match='lease'): h.recover_preparation(t['id'],MACHINE)
    with h.store.tx() as c:
        current=h._load(c,t['id']);current['lease_until']=0;h._save(c,current)
    t=h.recover_preparation(t['id'],MACHINE)
    assert t['state']=='awaiting_judgment'
    t=h.confirm_judgment(t['id'],t['version'],'draft-only',None,HUMAN,defer=True)
    assert t['state']=='assembling'
    t=h.assemble_pending(t['id'],MACHINE)
    assert t['state']=='awaiting_test'
    assert any(r['kind']=='plan.discovery' for r in h.store.trail(task_id=t['id']))


def test_bootstrap_can_recover_and_does_not_reset_business_data(h):
    from core.service import Harness
    with h.store.tx() as c:
        c.execute("DELETE FROM meta WHERE key='business_initialized'")
        c.execute("UPDATE invoices SET balance_cents=12345 WHERE id='i1'")
    restored=Harness(h.store.path)
    with restored.store.connect() as c:
        assert c.execute("SELECT balance_cents FROM invoices WHERE id='i1'").fetchone()[0]==12345
        assert c.execute('SELECT count(*) FROM invoices').fetchone()[0]==5
        assert c.execute("SELECT value FROM meta WHERE key='business_initialized'").fetchone()[0]==1
