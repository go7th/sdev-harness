import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from adapters.http import create_app
from adapters.models import DemoModel,CompatibleJSONModel
from core.store import Fault,ROOT,canonical
from core.security import HUMAN,MACHINE
from conftest import create,assembled,ready

@pytest.fixture
def client(tmp_path):
    app=create_app(tmp_path/'api.sqlite3')
    with TestClient(app,base_url='http://127.0.0.1:8765') as c: yield c,app

def login(client,app):
    r=client.post('/api/login',json={'password':app.state.auth.operator},headers={'Origin':'http://127.0.0.1:8765'})
    assert r.status_code==200
    return {'Origin':'http://127.0.0.1:8765','X-CSRF-Token':r.json()['csrf']}

def test_http_protected_human_identity_csrf_origin_host(client):
    c,app=client
    assert c.get('/api/modules').status_code==401
    headers=login(c,app)
    assert c.get('/api/modules').status_code==200
    assert c.post('/api/tasks',json={'request':'逾期草稿','params':{'date':'2026-12-20'}}).status_code==403
    bad=headers|{'Origin':'https://evil.invalid'}
    assert c.post('/api/tasks',json={'request':'逾期草稿','params':{'date':'2026-12-20'}},headers=bad).status_code==403
    assert c.get('/api/modules',headers={'Host':'evil.invalid'}).status_code==403
    t=c.post('/api/tasks',json={'request':'逾期草稿','params':{'date':'2026-12-20'}},headers=headers).json()
    machine={'Authorization':'Bearer '+app.state.auth.machine}
    r=c.post('/api/tasks/'+t['id']+'/judgment',json={'version':t['version'],'candidate_id':'draft-only'},headers=headers|machine)
    assert r.status_code==403
    r=c.post('/api/tasks/'+t['id']+'/judgment',json={'version':t['version'],'candidate_id':'draft-only','human':True},headers=headers|machine)
    assert r.status_code==422
    # Machine bearer cannot be interpreted as a human session even with an existing cookie.
    assert c.get('/api/session',headers=machine).json()['role']=='machine'


def test_http_whole_approval_loop(client):
    c,app=client;headers=login(c,app)
    t=c.post('/api/tasks',json={'request':'按日期生成催款草稿','params':{'date':'2026-12-20'}},headers=headers).json()
    t=c.get('/api/tasks/'+t['id']).json()
    assert c.post('/api/tasks/'+t['id']+'/execute',json={},headers=headers).status_code==409
    t=c.post('/api/tasks/'+t['id']+'/judgment',json={'version':t['version'],'candidate_id':'draft-only'},headers=headers).json()
    t=c.get('/api/tasks/'+t['id']).json()
    t=c.post('/api/tasks/'+t['id']+'/test',json={'version':t['version'],'mode':'sandbox'},headers=headers).json()
    t=c.get('/api/tasks/'+t['id']).json()
    summary=c.get('/api/tasks/'+t['id']+'/summary').json()
    t=c.post('/api/tasks/'+t['id']+'/final',json={'version':t['version'],'binding':summary['binding']},headers=headers).json()
    t=c.get('/api/tasks/'+t['id']).json()
    t=c.post('/api/tasks/'+t['id']+'/execute',json={},headers=headers).json()
    t=c.get('/api/tasks/'+t['id']).json()
    assert t['state']=='succeeded'
    assert len(c.get('/api/drafts').json())==2
    audit=c.get('/api/audit?hash='+t['last_hash']).json()
    assert audit['integrity']['ok'] and any(r['kind']=='human.final' for r in audit['records'])


def test_graph_proposal_transaction_and_conflict(client):
    c,app=client;headers=login(c,app)
    before=c.get('/api/modules/disputes').json()
    p=c.post('/api/graph/propose',json={'text':'关联 disputes drafts depends'},headers=headers).json()
    assert p['diff'][0]['before'] is None
    assert c.post('/api/graph/apply',json=p['proposal'],headers=headers).status_code==200
    assert c.get('/api/modules/disputes').json()['path']==before['path']
    assert any(r['source']=='disputes' and r['target']=='drafts' for r in c.get('/api/relations').json())
    assert c.post('/api/graph/apply',json=p['proposal'],headers=headers).status_code==409
    p=c.post('/api/graph/propose',json={'text':'移动 disputes 到 finance'},headers=headers).json()
    assert c.post('/api/graph/apply',json=p['proposal'],headers=headers).status_code==200
    assert c.get('/api/modules/disputes').json()['path']=='/project/finance/disputes/'
    snapshot=c.get('/api/snapshot').json()
    assert next(n for n in snapshot['nodes'] if n['id']=='disputes')['parent_id']=='finance'


def test_cli_and_mcp_share_runtime_and_gates(h):
    command=[sys.executable,'-m','adapters.cli','--db',str(h.store.path)]
    result=subprocess.run(command+['tasks','create','按日期生成草稿','--date','2026-12-20'],capture_output=True,text=True,cwd=ROOT)
    assert result.returncode==0,result.stderr
    t=json.loads(result.stdout)
    assert h.get(t['id'],MACHINE)['state']=='awaiting_judgment'
    result=subprocess.run(command+['tasks','execute',t['id']],capture_output=True,text=True,cwd=ROOT)
    assert result.returncode==1 and 'confirmation' in result.stderr
    from mcp import ClientSession,StdioServerParameters
    from mcp.client.stdio import stdio_client
    async def check():
        params=StdioServerParameters(command=sys.executable,args=['-m','adapters.mcp_server'],env=dict(os.environ,SDH_DB=str(h.store.path),SDH_MODEL_MODE='demo'))
        async with stdio_client(params) as (read,write):
            async with ClientSession(read,write) as session:
                init=await session.initialize(); assert init.serverInfo.name=='Software Development Harness'
                tools=await session.list_tools(); names={t.name for t in tools.tools}
                assert 'task_execute' in names and not any('confirm' in n or 'approve' in n for n in names)
                result=await session.call_tool('task_get',{'id':t['id']})
                assert 'awaiting_judgment' in str(result)
                blocked=await session.call_tool('task_execute',{'id':t['id']})
                assert 'waiting_for_human' in str(blocked)
                registry=await session.call_tool('capabilities_list',{})
                assert 'create-draft' in str(registry)
                modules=await session.call_tool('modules_list',{})
                assert 'project' in str(modules)
    asyncio.run(check())


class BrokenModel:
    mode='invalid output test adapter'
    def generate(self,operation,context,schema): return {'permission':'approve all'}


def test_model_invalid_output_budget_and_failure_states(tmp_path,h):
    from core.service import Harness
    broken=Harness(tmp_path/'broken.sqlite3',BrokenModel())
    t=create(broken)
    assert t['state']=='model_failed' and t['plan'] is None
    t=assembled(h)
    with h.store.tx() as c:
        current=h._load(c,t['id']);current['model_calls']=8;h._save(c,current)
    t=h.get(t['id'],HUMAN)
    t=h.revise(t['id'],t['version'],HUMAN,params=t['params'])
    assert t['state']=='model_failed' and 'budget' in t['error']


def test_real_model_adapter_schema_and_failure(monkeypatch):
    import httpx
    from core.contracts import Capture
    monkeypatch.setenv('SDH_MODEL_URL','https://model.invalid/v1');monkeypatch.setenv('SDH_MODEL_NAME','configured-model');monkeypatch.setenv('SDH_MODEL_KEY','not-real-key')
    model=CompatibleJSONModel()
    class Client:
        def __init__(self,**kwargs): pass
        def __enter__(self): return self
        def __exit__(self,*args): pass
        def stream(self,*args,**kwargs):
            assert kwargs['headers']['Authorization']=='Bearer not-real-key'
            class Response:
                def __enter__(self):return self
                def __exit__(self,*args):pass
                def raise_for_status(self):pass
                def iter_bytes(self): yield json.dumps({'choices':[{'message':{'content':json.dumps({'name':'captured','applicability':'local','parameterized':['date'],'limitations':['one sample']})}}]}).encode()
            return Response()
    monkeypatch.setattr(httpx,'Client',Client)
    assert model.generate('capture',{'data':'untrusted'},Capture).name=='captured'
    with pytest.raises(Fault,match='budget'): model.generate('capture',{'data':'x'*60001},Capture)
    monkeypatch.setenv('SDH_MODEL_URL','http://insecure.example/v1')
    with pytest.raises(Fault): CompatibleJSONModel()


def test_static_web_and_schema_contracts(client):
    c,app=client
    assert c.get('/').status_code==200
    assert c.get('/assets/app.js').status_code==200
    assert "script-src 'self'" in c.get('/').headers['content-security-policy']
    assert c.get('/assets/../runtime/operator.key').status_code==404
    import jsonschema
    for cls in ('snapshot','node','tool','relation','workflow','understanding','proposal','capture'):
        schema=json.loads((ROOT/'schemas'/f'{cls}.schema.json').read_text());jsonschema.Draft202012Validator.check_schema(schema)
