"""Fixed-layout project renderer; generated model code is never executed here."""
import json
import ast
import os
import shutil
from pathlib import Path,PurePosixPath
from core.store import ROOT,Fault,digest,canonical
from core.contracts import Node,Documentation,Tool
from core.projects import file_hash,read_source

FRAMEWORK_DIRS=('core','adapters','web','schemas','scripts','tests','docs','business')
FRAMEWORK_FILES=('AGENTS.md','README.md','pyproject.toml','requirements.lock','.gitignore','.env.example','integrity-baseline.json')

def write_json(p,value):
    p.parent.mkdir(parents=True,exist_ok=True);p.write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n')

def validate_code_paths(code):
    seen=set()
    for f in code.files:
        p=PurePosixPath(f.path)
        if p.is_absolute() or '..' in p.parts or '\\' in f.path or any(x.startswith('.') for x in p.parts) or not f.path.startswith(('app/modules/','tests/business/')):
            raise Fault('model file outside approved business output paths',422)
        if p.suffix not in ('.py','.json','.md') or f.path in seen:raise Fault('unsupported or duplicate generated file',422)
        if f.path=='tests/business/test_sdh_engineering.py':raise Fault('model cannot overwrite scaffold verification',422)
        if p.suffix=='.py':
            try:ast.parse(f.content)
            except SyntaxError:raise Fault('generated Python syntax is invalid; code not executed',422) from None
        if p.suffix=='.json':
            try:json.loads(f.content)
            except ValueError:raise Fault('generated JSON is invalid',422) from None
        if p.name in ('AGENTS.md','integrity-baseline.json'):raise Fault('model cannot overwrite iteration rules',422)
        seen.add(f.path)
    return seen

def build_project(plan,code):
    paths=validate_code_paths(code)
    target=Path(plan['target']);blueprint=plan['blueprint']
    # Atomic reservation; existing directories (including empty ones) are never reused.
    try:target.mkdir(mode=0o700)
    except FileExistsError:raise Fault('target exists; refusing overwrite',409) from None
    write_json(target/'generation-status.json',{'plan_id':plan['id'],'state':'generating'})
    embedded=target/'.sdh';embedded.mkdir()
    for name in FRAMEWORK_DIRS:
        shutil.copytree(ROOT/name,embedded/name,ignore=shutil.ignore_patterns('__pycache__','*.pyc','.DS_Store'))
    for name in FRAMEWORK_FILES:shutil.copy2(ROOT/name,embedded/name)
    (embedded/'runtime').mkdir();(embedded/'runtime/.gitkeep').touch()
    write_json(embedded/'project-blueprint.json',blueprint)
    nodes=blueprint['nodes']+[Node(id='sdh-output-root',name='原子能力目录',kind='output',summary='已规划能力；未实现不开放执行').model_dump()]
    if 'sdh-output-root' in {n['id'] for n in blueprint['nodes']}:raise Fault('reserved output module ID collision',422)
    write_json(embedded/'business/modules/nodes.json',nodes)
    write_json(embedded/'business/relations/relations.json',blueprint['relations'])
    write_json(embedded/'business/atomic-contracts.json',blueprint['atomic_modules'])
    tools=[]
    for atom in blueprint['atomic_modules']:
        tools.append(Tool(id=atom['id'],name=atom['name'],node_id='sdh-output-root',module_ids=[atom['module_id']],purpose=atom['purpose'],
            input_schema=atom['input_schema'],output_schema=atom['output_schema'],preconditions=['实现及独立测试尚未完成'],postconditions=['尚无经验证实现'],
            permissions=['business.read'],side_effects=[],idempotency='not implemented',retry=0,timeout_seconds=5,concurrency='not implemented',errors=['capability_not_implemented'],
            implementation='project.'+atom['id']+'.unimplemented.v1',environments=[],available=False).model_dump())
    write_json(embedded/'business/tools/contracts.json',tools)
    write_json(embedded/'business/workflows/catalog.json',[])
    write_json(embedded/'business/fixtures/data.json',{})
    # Generated code remains outside the protected harness and is review-required.
    (target/'app/modules').mkdir(parents=True);(target/'app/__init__.py').touch()
    (target/'tests/business').mkdir(parents=True)
    for f in code.files:
        p=target/f.path;p.parent.mkdir(parents=True,exist_ok=True);p.write_text(f.content)
    for atom in blueprint['atomic_modules']:
        directory=target/'app/modules'/atom['id'];directory.mkdir(exist_ok=True)
        contract=directory/'contract.json'
        if contract.relative_to(target).as_posix() in paths:raise Fault('model cannot replace confirmed atomic contract',422)
        write_json(contract,atom|{'implementation_status':'unimplemented','execution_enabled':False})
        stub=directory/'implementation.py'
        if not stub.exists():stub.write_text('"""Unimplemented atomic business interface; must be reviewed and tested before registration."""\ndef execute(inputs):\n    raise NotImplementedError("Implement this confirmed atomic business contract")\n')
    write_json(target/'project-plan.json',{'plan_id':plan['id'],'binding':plan['binding'],'approval':plan['approval'],'blueprint':blueprint,'source_manifest':plan['source_manifest'],'framework_hash':plan['framework_hash']})
    write_json(target/'business-model.json',{'nodes':blueprint['nodes'],'relations':blueprint['relations'],'atomic_modules':blueprint['atomic_modules']})
    if plan['source']:
        current,samples=read_source(Path(plan['source']))
        if current!=plan['source_manifest']:raise Fault('legacy source changed during generation; result is incomplete',409)
        for sample in samples:
            p=target/'legacy-context'/sample['path'];p.parent.mkdir(parents=True,exist_ok=True);p.write_text(sample['content'])
    (target/'app/main.py').write_text('''"""Generated engineering entry. Business capabilities remain review-required."""
import json
from pathlib import Path
from fastapi import FastAPI
app=FastAPI(title="Generated business project")
ROOT=Path(__file__).resolve().parents[1]
@app.get('/health')
def health():return {'ok':True,'business_implementation':'review-required'}
@app.get('/initial-business-model')
def model():return json.loads((ROOT/'business-model.json').read_text())
''')
    (target/'tests/business/test_sdh_engineering.py').write_text('''import json
from pathlib import Path

def test_confirmed_model_and_harness_are_present():
    root=Path(__file__).resolve().parents[2]
    model=json.loads((root/'business-model.json').read_text())
    assert model['nodes'] and model['atomic_modules']
    assert (root/'.sdh/core/service.py').is_file()
    for capability in model['atomic_modules']:
        contract=json.loads((root/'app/modules'/capability['id']/'contract.json').read_text())
        assert contract['execution_enabled'] is False
''')
    (target/'sdh').write_text('''#!/bin/sh
set -eu
PROJECT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
cd "$PROJECT_DIR/.sdh"
if [ -x "$PROJECT_DIR/.venv/bin/python" ]; then SDH_PYTHON="$PROJECT_DIR/.venv/bin/python"; else SDH_PYTHON="${SDH_PYTHON:-python3}"; fi
exec "$SDH_PYTHON" -m adapters.cli "$@"
''');(target/'sdh').chmod(0o755)
    (target/'AGENTS.md').write_text('''# Generated project iteration rules

- First read business-model.json, then use ./sdh to inspect the current authoritative business tree, relations and tool contracts.
- business-model.json is the initial engineering snapshot. After initialization, .sdh/runtime/harness.sqlite3 is authoritative for harness views; export approved snapshots explicitly.
- Modify app/ and tests/business/ for business implementation tasks; do not modify .sdh/core, adapters, schemas, scripts, permissions or state machine.
- All planned atomic capabilities start unavailable, including model-produced source; independently review and test them before trusted registration.
- Keep business implementation, business documentation, atomic contracts and module mappings aligned. Version changes invalidate affected approvals.
- Review impact on cross-module relations before implementation. Do not silently replace parent relationships with business dependency edges.
- The legacy source project is read-only. legacy-context contains only selected, possibly truncated/redacted analysis excerpts, not a complete runnable migration.
- Never use model output as approval or execute generated code during scaffolding. All runtime confirmation gates still apply.
- Framework upgrades require a separate maintenance task and a reviewed baseline.
''')
    (target/'.gitignore').write_text('.venv/\n__pycache__/\n.pytest_cache/\n.sdh/runtime/*\n!.sdh/runtime/.gitkeep\n.env\n.env.*\n!.env.example\n')
    (target/'requirements.txt').write_text('-r .sdh/requirements.lock\n')
    (target/'README.md').write_text('# '+blueprint['name']+'\n\n由已确认的项目规划生成，携带 Software Development Harness 开发底座。\n\n'
        '## 安装与运行\n\n```bash\npython3.12 -m venv .venv\n.venv/bin/python -m pip install -r requirements.txt\n./sdh serve\n# 另开终端启动工程 API\n.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000\n```\n\n'
        '底座访问 http://127.0.0.1:8765，口令由 .sdh/runtime/operator.key 生成。业务树、关系图与能力目录均来自本工程的已确认规划。\n\n'
        '## 当前交付状态\n\n业务模型与工程结构已生成；原子能力默认未实现或待代码审查，不开放执行。模型输出不会自动执行或被标记为已测试。\n\n'
        'app/modules/ 存放新业务代码及接口；project-plan.json 保留人工确认与来源摘要；legacy-context/（如有）仅含有界且可能截断/脱敏的旧代码分析片段，原工程没有被改写。\n\n'
        '## 后续迭代\n\n遵循 AGENTS.md。先检查业务逻辑、模块关系、原子契约和能力缺口，再开发并独立验证业务实现；受信注册后才能供 AI 组合执行。\n')
    # Bind embedded core to its own new baseline. Never run generated or legacy code.
    from core.integrity import hashes
    covered=hashes(embedded);covered['project-blueprint.json']=file_hash(embedded/'project-blueprint.json')
    write_json(embedded/'integrity-baseline.json',{'schema_version':1,'algorithm':'sha256','head':digest(covered),'files':covered})
    files={p.relative_to(target).as_posix():file_hash(p) for p in target.rglob('*') if p.is_file() and p.name not in ('generation-status.json','generation-manifest.json')}
    result={'plan_id':plan['id'],'target':str(target),'files':files,'notes':code.notes,'business_status':'review-required','source_unchanged':True}
    write_json(target/'generation-manifest.json',result);write_json(target/'generation-status.json',{'plan_id':plan['id'],'state':'generated'})
    return result

def verify_generated(target,result):
    for relative,expected in result['files'].items():
        p=target/relative
        if p.is_symlink() or not p.is_file() or file_hash(p)!=expected:raise Fault('generated project changed; refusing silent regeneration',409)
