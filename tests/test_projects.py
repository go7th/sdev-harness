import json
import os
import subprocess
import sys
from pathlib import Path
import pytest
from core.projects import Projects,file_hash
from core.service import Harness
from core.security import HUMAN,MACHINE
from core.store import Fault,ROOT
from core.contracts import ProjectBlueprint,ProjectCode
from test_adapters import client

@pytest.fixture
def projects(h,tmp_path):return Projects(h,tmp_path/'outputs',tmp_path/'sources')

def proposal(projects,mode='new',source=None,slug='sample-project'):
    return projects.create('客户管理，账单管理','业务工程',slug,mode,source,MACHINE)

def approve(projects,d):return projects.confirm(d['id'],d['version'],d['binding'],HUMAN)

def legacy(projects):
    source=projects.source_root/'legacy-app';(source/'billing').mkdir(parents=True)
    (source/'billing/service.py').write_text('def balance():\n    return 123\n')
    (source/'customers.py').write_text('def customer():\n    return "demo"\n')
    (source/'.env').write_text('PASSWORD=must-never-copy')
    return source

def test_new_project_confirm_generate_embedded_runtime_and_template_tests(projects):
    d=proposal(projects);assert d['state']=='awaiting_confirmation'
    assert not Path(d['target']).exists()
    with pytest.raises(Fault):projects.generate(d['id'],MACHINE)
    with pytest.raises(Fault,match='human'):projects.confirm(d['id'],d['version'],d['binding'],MACHINE)
    d=approve(projects,d);d=projects.generate(d['id'],MACHINE)
    dest=Path(d['target']);assert dest.is_dir() and (dest/'.sdh/core/service.py').exists()
    assert '迭代' in (dest/'README.md').read_text()
    assert (dest/'AGENTS.md').exists()
    assert all(t['available'] is False for t in json.loads((dest/'.sdh/business/tools/contracts.json').read_text()))
    for args in (['integrity','check'],['modules','list'],['modules','list','--kind','output']):
        result=subprocess.run([sys.executable,'-m','adapters.cli',*args],cwd=dest/'.sdh',capture_output=True,text=True)
        assert result.returncode==0,result.stderr+result.stdout
        if args[0]=='modules':assert '催款' not in result.stdout
    result=subprocess.run([sys.executable,'-m','pytest','-q','tests/business'],cwd=dest,capture_output=True,text=True)
    assert result.returncode==0,result.stdout+result.stderr
    assert projects.generate(d['id'],MACHINE)['state']=='generated'


def test_legacy_sibling_plan_new_target_original_unchanged(projects):
    source=legacy(projects);before={p.relative_to(source).as_posix():(file_hash(p),p.stat().st_mtime_ns) for p in source.rglob('*') if p.is_file()}
    d=proposal(projects,'legacy','legacy-app','legacy-modernized')
    assert Path(d['workspace']).parent==source.parent
    assert (Path(d['workspace'])/'business-tree.json').exists()
    assert not Path(d['target']).exists()
    assert all(not x['path'].startswith('.env') for x in d['source_manifest'])
    d=projects.generate(approve(projects,d)['id'],MACHINE)
    assert Path(d['target']).parent==source.parent and Path(d['target'])!=source
    assert not (Path(d['target'])/'legacy-context/.env').exists()
    after={p.relative_to(source).as_posix():(file_hash(p),p.stat().st_mtime_ns) for p in source.rglob('*') if p.is_file()}
    assert before==after
    assert '旧代码' in d['result']['notes'][0]


def test_source_changes_require_fresh_analysis(projects):
    source=legacy(projects);d=proposal(projects,'legacy','legacy-app')
    (source/'customers.py').write_text('changed=1')
    with pytest.raises(Fault,match='source changed'):approve(projects,d)
    assert not Path(d['target']).exists()


def test_source_change_after_approval_and_existing_target_are_blocked(projects):
    source=legacy(projects);d=approve(projects,proposal(projects,'legacy','legacy-app'))
    (source/'customers.py').write_text('changed=1')
    with pytest.raises(Fault,match='source changed'):projects.generate(d['id'],MACHINE)
    d=approve(projects,proposal(projects,slug='other-project'));target=Path(d['target']);target.mkdir();(target/'keep.txt').write_text('keep')
    with pytest.raises(Fault,match='target exists'):projects.generate(d['id'],MACHINE)
    assert (target/'keep.txt').read_text()=='keep'


def test_project_revise_invalidates_approval_and_version_conflicts(projects):
    d=approve(projects,proposal(projects));b=d['blueprint'];b['nodes'][1]['summary']='changed boundary'
    revised=projects.revise(d['id'],d['version'],b,MACHINE)
    assert revised['approval'] is None and revised['state']=='awaiting_confirmation'
    with pytest.raises(Fault):projects.generate(d['id'],MACHINE)
    with pytest.raises(Fault,match='version conflict'):projects.confirm(d['id'],d['version'],d['binding'],HUMAN)
    bad=json.loads(json.dumps(b));bad['nodes'][0]['parent_id']=bad['nodes'][1]['id']
    with pytest.raises(Exception):projects.revise(d['id'],revised['version'],bad,MACHINE)

@pytest.mark.parametrize('name',['../legacy-app','/etc','..','a/b','a\\b'])
def test_legacy_path_escape_rejected(projects,name):
    with pytest.raises(Fault):proposal(projects,'legacy',name)


def test_symlink_and_review_tamper_rejected(projects,tmp_path):
    source=legacy(projects);(projects.source_root/'link-app').symlink_to(source,target_is_directory=True)
    with pytest.raises(Fault):proposal(projects,'legacy','link-app')
    d=proposal(projects);(Path(d['workspace'])/'relations.json').write_text('[{"tampered":true}]')
    with pytest.raises(Fault,match='review file changed'):approve(projects,d)


def test_changed_framework_template_cannot_use_old_confirmation(projects,monkeypatch):
    d=approve(projects,proposal(projects));monkeypatch.setattr(projects,'_framework_hash',lambda:'new-framework')
    with pytest.raises(Fault,match='framework changed'):projects.generate(d['id'],MACHINE)


def test_model_generated_business_code_emitted_but_not_executed(projects,monkeypatch):
    from adapters.models import DemoModel
    demo=DemoModel()
    class Model:
        mode='structured test model'
        def generate(self,op,context,schema):
            if op=='project_blueprint':
                return projects._test_blueprint
            return ProjectCode(files=[{'path':'app/modules/custom.py','content':'raise RuntimeError("must not execute during generation")\n'}],notes=['test model code; review required'])
    d=proposal(projects);projects._test_blueprint=ProjectBlueprint.model_validate(d['blueprint']);projects.h.model=Model()
    d=projects.generate(approve(projects,d)['id'],MACHINE)
    assert d['state']=='generated' and (Path(d['target'])/'app/modules/custom.py').exists()

@pytest.mark.parametrize('path',['../escape.py','.sdh/core/service.py','app/modules/../../escape.py','/tmp/escape.py','tests/business/test_sdh_engineering.py'])
def test_model_cannot_write_outside_business_templates(projects,path):
    d=approve(projects,proposal(projects))
    class Model:
        mode='invalid-path model'
        def generate(self,*args):return ProjectCode(files=[{'path':path,'content':'x=1'}])
    projects.h.model=Model()
    with pytest.raises(Fault):projects.generate(d['id'],MACHINE)
    assert projects.get(d['id'],MACHINE)['state']=='failed'
    assert not Path(d['target']).exists()


def test_generated_project_edits_are_not_overwritten(projects):
    d=projects.generate(approve(projects,proposal(projects))['id'],MACHINE)
    (Path(d['target'])/'app/main.py').write_text('user change')
    with pytest.raises(Fault,match='project changed'):projects.generate(d['id'],MACHINE)


def test_http_project_confirm_rejects_machine_and_supports_whole_flow(client,tmp_path):
    from test_adapters import login
    c,app=client;p=Projects(app.state.harness,tmp_path/'outputs',tmp_path/'sources')
    # Route uses its original object; configure its roots without replacing the service.
    app.state.projects.projects_root=p.projects_root;app.state.projects.source_root=p.source_root
    headers=login(c,app)
    d=c.post('/api/project-plans',json={'request':'客户，订单','name':'应用','slug':'http-project'},headers=headers).json()
    assert d['state']=='awaiting_confirmation'
    denied=c.post('/api/project-plans/'+d['id']+'/confirm',json={'version':d['version'],'binding':d['binding']},headers=headers|{'Authorization':'Bearer '+app.state.auth.machine})
    assert denied.status_code==403
    approved=c.post('/api/project-plans/'+d['id']+'/confirm',json={'version':d['version'],'binding':d['binding']},headers=headers)
    assert approved.status_code==200
    generated=c.post('/api/project-plans/'+d['id']+'/generate',json={},headers=headers)
    assert generated.status_code==200 and generated.json()['state']=='generated'
