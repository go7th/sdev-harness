import os
import json
from pathlib import Path
from fastapi import FastAPI,Request,BackgroundTasks
from fastapi.responses import JSONResponse,FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import Field
from core.contracts import Contract,Snapshot,Proposal,ProjectBlueprint
from core.store import Fault,ROOT
from core.service import Harness
from adapters.auth import Auth

class ProjectCreate(Contract):
    request:str=Field(min_length=1,max_length=4000)
    name:str=Field(min_length=1,max_length=200)
    slug:str
    mode:str='new'
    source_name:str|None=None
class ProjectEdit(Contract): version:int; blueprint:ProjectBlueprint
class ProjectConfirm(Contract): version:int; binding:str

class Login(Contract): password:str=Field(max_length=200)
class Create(Contract): request:str; params:dict; workflow_id:str|None=None
class Judgment(Contract): version:int; candidate_id:str; edited_text:str|None=None
class TestChoice(Contract): version:int; mode:str; environment:str|None=None
class Final(Contract): version:int; binding:str
class Version(Contract): version:int
class Revision(Contract): version:int; params:dict|None=None; plan:dict|None=None; request:str|None=None
class Batch(Contract): expected_revision:int; operations:list[dict]=Field(min_length=1,max_length=50)
class GraphText(Contract): text:str=Field(min_length=1,max_length=2000)
class Import(Contract): expected_revision:int; snapshot:Snapshot
class Publication(Contract): version:int; status:str


def create_app(path=None,model=None):
    app=FastAPI(title='Software Development Harness',version='0.1.0')
    h=Harness(path,model); auth=Auth(h.store); app.state.harness=h; app.state.auth=auth
    from core.projects import Projects
    projects=Projects(h); app.state.projects=projects
    origin=os.environ.get('SDH_PUBLIC_ORIGIN','http://127.0.0.1:8765')
    @app.exception_handler(Fault)
    async def fault(request,exc): return JSONResponse({'error':str(exc),'details':exc.details},status_code=exc.status)
    @app.middleware('http')
    async def boundaries(request,call_next):
        try:
            if request.headers.get('content-length') and int(request.headers['content-length'])>2_000_000: return JSONResponse({'error':'request budget exceeded'},413)
        except ValueError: return JSONResponse({'error':'invalid content length'},400)
        if request.method not in ('GET','HEAD','OPTIONS') and len(await request.body())>2_000_000: return JSONResponse({'error':'request budget exceeded'},413)
        # Prevent DNS rebinding and cross-origin state changes (including login).
        from urllib.parse import urlparse
        host=urlparse(origin).netloc
        if request.headers.get('host')!=host: return JSONResponse({'error':'untrusted Host'},403)
        if request.method not in ('GET','HEAD','OPTIONS'):
            if request.headers.get('origin') and request.headers['origin']!=origin: return JSONResponse({'error':'untrusted Origin'},403)
            if request.cookies.get('sdh_session') and request.headers.get('origin')!=origin: return JSONResponse({'error':'human mutation requires same Origin'},403)
        response=await call_next(request)
        response.headers['Content-Security-Policy']="default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
        response.headers['X-Content-Type-Options']='nosniff'
        response.headers['Cache-Control']='no-store'
        return response
    def principal(r): return auth.identify(r,r.method not in ('GET','HEAD'))
    @app.get('/api/meta')
    def meta(): return {'name':'Software Development Harness','cli':'sdh','model_mode':h.model.mode,'environment':'local-demo','external_sending':False}
    @app.post('/api/login')
    def login(body:Login,r:Request):
        token,csrf=auth.login(body.password,r.client.host if r.client else 'local')
        response=JSONResponse({'csrf':csrf,'identity':'local-operator','role':'human'})
        response.set_cookie('sdh_session',token,httponly=True,samesite='strict',secure=origin.startswith('https:'),max_age=28800)
        return response
    @app.get('/api/session')
    def session(r:Request):
        p=principal(r)
        return {'identity':p.id,'role':p.role,'csrf':auth.csrf(r) if p.role=='human' else None}
    @app.post('/api/logout')
    def logout(r:Request):
        principal(r)
        import hashlib
        with h.store.tx() as c: c.execute('DELETE FROM sessions WHERE token_hash=?',(hashlib.sha256(r.cookies.get('sdh_session','').encode()).hexdigest(),))
        response=JSONResponse({'ok':True}); response.delete_cookie('sdh_session'); return response
    @app.get('/api/project-plans')
    def project_list(r:Request): return projects.list(principal(r))
    @app.post('/api/project-plans')
    def project_create(body:ProjectCreate,r:Request): return projects.create(body.request,body.name,body.slug,body.mode,body.source_name,principal(r))
    @app.get('/api/project-plans/{id}')
    def project_get(id:str,r:Request): return projects.get(id,principal(r))
    @app.post('/api/project-plans/{id}/revise')
    def project_revise(id:str,body:ProjectEdit,r:Request): return projects.revise(id,body.version,body.blueprint.model_dump(),principal(r))
    @app.post('/api/project-plans/{id}/confirm')
    def project_confirm(id:str,body:ProjectConfirm,r:Request): return projects.confirm(id,body.version,body.binding,principal(r))
    @app.post('/api/project-plans/{id}/generate')
    def project_generate(id:str,r:Request): return projects.generate(id,principal(r))
    @app.get('/api/modules')
    def modules(r:Request,kind:str='input',parent_id:str|None=None,prefix:str|None=None,q:str='',tag:str|None=None,depth:int|None=None,limit:int=50,offset:int=0,budget:int=1000,mode:str='management'):
        return h.factory.query(principal(r),kind=kind,parent_id=parent_id,prefix=prefix,q=q,tag=tag,depth=depth,limit=limit,offset=offset,budget=budget,mode=mode)
    @app.get('/api/modules/{id}')
    def inspect(id:str,r:Request): return h.factory.inspect(id,principal(r))
    @app.get('/api/modules/{id}/ancestors')
    def ancestors(id:str,r:Request): return h.factory.ancestors(id,principal(r))
    @app.get('/api/relations')
    def relations(r:Request,node_id:str|None=None,limit:int=200,offset:int=0): return h.factory.relations(principal(r),node_id,limit,offset)
    @app.get('/api/tools')
    def tools(r:Request,module_id:str|None=None,limit:int=100,offset:int=0): return h.factory.tools(principal(r),module_id,limit,offset)
    @app.post('/api/factory')
    def factory(body:Batch,r:Request): return h.factory.apply(body.operations,body.expected_revision,principal(r))
    @app.get('/api/snapshot')
    def snapshot(r:Request): return h.factory.export(principal(r))
    @app.post('/api/snapshot')
    def import_snapshot(body:Import,r:Request): return h.factory.import_snapshot(body.snapshot.model_dump(),body.expected_revision,principal(r))
    @app.post('/api/graph/propose')
    def propose(body:GraphText,r:Request): return h.proposal(body.text,principal(r))
    @app.post('/api/graph/apply')
    def apply(body:Proposal,r:Request): return h.factory.apply([o.model_dump() for o in body.operations],body.base_revision,principal(r))
    @app.get('/api/tasks')
    def tasks(r:Request): return h.tasks(principal(r))
    @app.post('/api/tasks')
    def create(body:Create,r:Request,background:BackgroundTasks):
        p=principal(r); t=h.create(body.request,body.params,p,body.workflow_id,defer=True)
        background.add_task(h.understand_pending,t['id'],p); return t
    @app.get('/api/tasks/{id}')
    def get(id:str,r:Request): return h.get(id,principal(r))
    @app.get('/api/tasks/{id}/summary')
    def summary(id:str,r:Request): return h.summary(id,principal(r))
    @app.post('/api/tasks/{id}/judgment')
    def judgment(id:str,body:Judgment,r:Request,background:BackgroundTasks):
        p=principal(r); t=h.confirm_judgment(id,body.version,body.candidate_id,body.edited_text,p,defer=True)
        background.add_task(h.assemble_pending,id,p); return t
    @app.post('/api/tasks/{id}/test')
    def choose_test(id:str,body:TestChoice,r:Request,background:BackgroundTasks):
        p=principal(r); t=h.choose_test(id,body.version,body.mode,body.environment,p,defer=True)
        if t['state']=='testing': background.add_task(h._run_test,id,p)
        return t
    @app.post('/api/tasks/{id}/final')
    def final(id:str,body:Final,r:Request): return h.confirm_final(id,body.version,body.binding,principal(r))
    @app.post('/api/tasks/{id}/execute')
    def execute(id:str,r:Request,background:BackgroundTasks):
        p=principal(r); t=h.execute(id,p,defer=True)
        if t['state']=='executing': background.add_task(h.execute_pending,id,p)
        return t
    @app.post('/api/tasks/{id}/revise')
    def revise(id:str,body:Revision,r:Request): return h.revise(id,body.version,principal(r),body.params,body.plan,body.request)
    @app.post('/api/tasks/{id}/reject')
    def reject(id:str,body:Version,r:Request): return h.reject(id,body.version,principal(r))
    @app.post('/api/tasks/{id}/cancel')
    def cancel(id:str,body:Version,r:Request): return h.reject(id,body.version,principal(r),True)
    @app.post('/api/tasks/{id}/step-approval')
    def step(id:str,body:Version,r:Request): return h.approve_step(id,body.version,principal(r))
    @app.post('/api/tasks/{id}/compensate')
    def compensation(id:str,body:Version,r:Request): return h.retry_compensation(id,body.version,principal(r))
    @app.post('/api/tasks/{id}/recover-preparation')
    def recover_preparation(id:str,r:Request,background:BackgroundTasks):
        p=principal(r); t=h.recover_preparation(id,p,defer=True)
        background.add_task(h.understand_pending if t['state']=='understanding' else h.assemble_pending,id,p)
        return t
    @app.post('/api/tasks/{id}/resume-test')
    def resume_test(id:str,r:Request): return h.resume_test(id,principal(r))
    @app.get('/api/workflows')
    def workflows(r:Request): return h.registry.list(principal(r))
    @app.post('/api/workflows/{id}/status')
    def workflow_status(id:str,body:Publication,r:Request): return h.registry.status(id,body.status,body.version,principal(r))
    @app.post('/api/workflows/{id}/run')
    def workflow_run(id:str,body:Create,r:Request,background:BackgroundTasks):
        p=principal(r); t=h.create(body.request,body.params,p,id,defer=True)
        background.add_task(h.understand_pending,t['id'],p); return t
    @app.get('/api/audit')
    def audit(r:Request,hash:str|None=None,task_id:str|None=None,after:int=0,limit:int=100):
        p=principal(r); p.require('inspect')
        return {'records':h.store.trail(hash,task_id,after,limit),'integrity':h.store.verify_chain()}
    @app.get('/api/drafts')
    def drafts(r:Request):
        principal(r).require('business.read')
        if h.extension.id=='generated-project': return []
        with h.store.connect() as c: return [dict(x) for x in c.execute('SELECT * FROM drafts ORDER BY rowid DESC LIMIT 100')]
    @app.get('/')
    def index(): return FileResponse(ROOT/'web/index.html')
    app.mount('/assets',StaticFiles(directory=ROOT/'web'),name='assets')
    return app
