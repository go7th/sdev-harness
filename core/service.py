"""Application service shared by HTTP, CLI and MCP. All gates live here."""
import json
import time
import uuid
import re
import tempfile
from pathlib import Path
from core.store import Store,Fault,canonical,digest,now,ROOT
from core.factory import Factory
from core.workflows import Registry
from core.executor import Executor,Pause,Interrupted
from core.contracts import Understanding,Workflow,Proposal,Capture
from core.security import HUMAN
from adapters.models import configured_model

TRANSITIONS={
 'received':{'understanding','cancelled'},'understanding':{'awaiting_judgment','model_failed'},
 'awaiting_judgment':{'assembling','rejected','cancelled','understanding'},
 'assembling':{'awaiting_test','model_failed','failed'},'awaiting_test':{'testing','test_skipped','cancelled','understanding'},
 'testing':{'awaiting_final','test_failed'},'test_failed':{'testing','test_skipped','awaiting_test','cancelled','understanding'},
 'test_skipped':{'awaiting_final'},'awaiting_final':{'ready','awaiting_test','cancelled','understanding'},
 'ready':{'executing','awaiting_test','cancelled','understanding'},
 'executing':{'verifying','awaiting_step_approval','failed'},'awaiting_step_approval':{'executing','compensating'},
 'verifying':{'succeeded','failed'},'failed':{'compensating','awaiting_test','understanding','cancelled'},
 'compensating':{'compensated','manual_required'},'manual_required':{'compensating'},
 'model_failed':{'understanding','cancelled'},'rejected':{'understanding','cancelled'},
 'succeeded':set(),'compensated':set(),'cancelled':set(),
}
SAFE_REVISE={'awaiting_judgment','awaiting_test','test_failed','awaiting_final','ready','model_failed','rejected','failed'}

class Harness:
    def __init__(self,path=None,model=None,extension=None):
        if extension is None:
            if (ROOT/'project-blueprint.json').is_file():
                from business.project_extension import ProjectExtension
                extension=ProjectExtension()
            else:
                from business.extension import CollectionExtension
                extension=CollectionExtension()
        self.extension=extension
        self.store=Store(path or ROOT/'runtime/harness.sqlite3')
        self.extension.initialize_storage(self.store)
        self.factory=Factory(self.store); self.registry=Registry(self.store); self.model=model or configured_model()
        self.seed()

    def seed(self):
        with self.store.connect() as c: empty=self.store.revision(c)==0
        if empty:
            try: self.factory.import_snapshot(self.extension.package(),0,HUMAN,initial=True)
            except Fault as e:
                with self.store.connect() as c: already_initialized=self.store.revision(c)>0
                if e.status!=409 or not already_initialized: raise
        # Separate durable marker makes fixture bootstrap resumable after a crash
        # between model import and domain data initialization.
        with self.store.tx() as c:
            if not c.execute("SELECT 1 FROM meta WHERE key='business_initialized'").fetchone():
                fixture_hash=self.extension.seed_data(c)
                c.execute("INSERT INTO meta VALUES('business_initialized',1)")
                self.store.audit(c,'bootstrap','business.seed',{'fixture_hash':fixture_hash,'extension':self.extension.id,'environment':self.extension.target_environment})

    def _load(self,c,id,version=None):
        r=c.execute('SELECT data FROM tasks WHERE id=?',(id,)).fetchone()
        if not r: raise Fault('task not found',404)
        t=json.loads(r[0])
        if version is not None and t['version']!=version: raise Fault('task version conflict; reload',409)
        return t

    def _save(self,c,t):
        existing=c.execute('SELECT version FROM tasks WHERE id=?',(t['id'],)).fetchone()
        if existing and existing[0]!=t['version']: raise Fault('task changed concurrently; reload',409)
        t['version']+=1; t['updated_at']=now()
        c.execute('INSERT INTO tasks VALUES(?,?,?,?) ON CONFLICT(id) DO UPDATE SET version=excluded.version,state=excluded.state,data=excluded.data',(t['id'],t['version'],t['state'],canonical(t)))

    def _state(self,c,t,state,actor,detail=None):
        old=t['state']
        if state not in TRANSITIONS.get(old,set()): raise Fault(f'illegal transition {old} -> {state}',409)
        t['state']=state
        h=self.store.audit(c,actor.id,'task.'+state,{'from':old,'to':state,'task_version':t['version']+1,'details':detail or {}},t['id'])
        t['last_hash']=h; self._save(c,t)

    def get(self,id,actor):
        actor.require('task',id)
        with self.store.connect() as c: t=self._load(c,id)
        return t | {'confirmation_url':'/#task='+t['id'],'model_mode':self.model.mode}

    def tasks(self,actor,limit=50):
        actor.require('task')
        with self.store.connect() as c:
            return [json.loads(r[0]) for r in c.execute('SELECT data FROM tasks ORDER BY rowid DESC LIMIT ?',(min(200,max(1,limit)),)) if '*' in actor.scope or json.loads(r[0])['id'] in actor.scope]

    def _params(self,params):
        return self.extension.parameters(params)

    def create(self,request,params,actor,workflow_id=None,defer=False):
        actor.require('task')
        if not isinstance(request,str) or not request.strip() or len(request)>4000: raise Fault('invalid requirement',422)
        params=self._params(params)
        t={'id':str(uuid.uuid4()),'version':0,'state':'received','request':request,'params':params,'environment':self.extension.target_environment,'understanding':None,
           'selected':None,'judgment_confirmation':None,'plan':None,'plan_hash':None,'test':None,'final_confirmation':None,'step_approvals':[],
           'model_calls':0,'discovery':[],'result':None,'error':None,'compensation':None,'created_at':now(),'workflow_id':workflow_id,'epoch':None,'lease_until':0}
        with self.store.tx() as c:
            self._save(c,t); self.store.audit(c,actor.id,'task.received',{'request':request,'params':params},t['id'])
            t['epoch']=uuid.uuid4().hex; t['lease_until']=time.time()+60
            self._state(c,t,'understanding',actor)
        if not defer: self.understand_pending(t['id'],actor)
        return self.get(t['id'],actor)

    def understand_pending(self,id,actor):
        with self.store.tx() as c:
            t=self._load(c,id)
            if t['state']!='understanding': raise Fault('not awaiting understanding',409)
            self._understand(c,t,actor)
        return self.get(id,actor)

    def recover_preparation(self,id,actor,defer=False):
        actor.require('task',id)
        with self.store.tx() as c:
            t=self._load(c,id)
            if t['state'] not in ('understanding','assembling') or t['lease_until']>time.time(): raise Fault('preparation is not interrupted or lease active',409)
            t['epoch']=uuid.uuid4().hex; t['lease_until']=time.time()+60
            self.store.audit(c,actor.id,'task.preparation_recovered',{'state':t['state']},id); self._save(c,t)
        if not defer:
            if t['state']=='understanding': return self.understand_pending(id,actor)
            return self.assemble_pending(id,actor)
        return self.get(id,actor)

    def _model(self,c,t,operation,context,schema,actor):
        if t['model_calls']>=8: raise Fault('model call budget exhausted',422)
        t['model_calls']+=1
        if len(canonical(context).encode())>60000: raise Fault('context budget exhausted',422)
        result=self.model.generate(operation,context,schema)
        result=schema.model_validate(result.model_dump() if hasattr(result,'model_dump') else result)
        if len(canonical(result.model_dump()).encode())>262144: raise Fault('model output budget exhausted',422)
        self.store.audit(c,actor.id,'model.'+operation,{'mode':self.model.mode,'context_hash':digest(context),'output_hash':digest(result.model_dump()),'output':result.model_dump()},t['id'])
        return result

    def _understand(self,c,t,actor):
        if t['state']!='understanding': self._state(c,t,'understanding',actor)
        try:
            # Summary first; expand only the finance subtree and a bounded graph neighborhood.
            summary=self.factory.inspect(self.extension.root_id,actor,True,c)
            queue=list(self.extension.entry_modules); seen=set(); modules=[]; relations={}; reads=[{'module':self.extension.root_id,'action':'summary','summary':summary['summary']}]
            while queue and len(seen)<24:
                mid=queue.pop(0)
                if mid in seen: continue
                seen.add(mid); n=self.factory.inspect(mid,actor,False,c)
                if n['archived']: continue
                modules.append(n); reads.append({'module':mid,'action':'expand','path':n['path']})
                for r in c.execute('SELECT id FROM nodes WHERE parent_id=? ORDER BY id LIMIT 12',(mid,)): queue.append(r[0])
                for r in c.execute('SELECT data FROM relations WHERE source=? OR target=? ORDER BY id LIMIT 12',(mid,mid)):
                    rel=json.loads(r[0]); relations[rel['id']]=rel
                    queue.extend([rel['source'],rel['target']])
            warnings=[x for n in modules for x in n['warnings']]
            context={'request':t['request'],'params':t['params'],'root_summary':summary,'modules':modules,'relations':list(relations.values()),'warnings':warnings,'extension_id':self.extension.id}
            self.store.audit(c,actor.id,'business.context',{'revision':self.store.revision(c),'modules':modules,'relations':list(relations.values()),'context_hash':digest(context)},t['id'])
            u=self._model(c,t,'understanding',context,Understanding,actor)
            available={n['id']:n for n in modules}
            if not set(u.module_ids)<=available.keys() or not set(u.rules)<=available.keys() or not set(u.relation_ids)<=relations.keys(): raise Fault('model referenced unread business context',422)
            for id,v in u.rules.items():
                if available[id]['version']!=v: raise Fault('model rule version mismatch',422)
            # The demo domain's service-enforced rules must always be included.
            self.extension.validate_understanding(u)
            t['context_revision']=self.store.revision(c)
            u.warnings=sorted(set(u.warnings+warnings)); t['understanding']=u.model_dump(); t['discovery']=reads
            self._state(c,t,'awaiting_judgment',actor,{'rule_versions':u.rules,'context_modules':list(available)})
        except Exception as e:
            t['error']=str(e) if isinstance(e,Fault) else 'model invalid structured output'
            self._state(c,t,'model_failed',actor,{'error':t['error']})

    def confirm_judgment(self,id,version,candidate_id,edited_text,actor,defer=False):
        actor.human(); actor.require('approve',id)
        with self.store.tx() as c:
            t=self._load(c,id,version)
            if t['state']!='awaiting_judgment': raise Fault('judgment not awaiting confirmation',409)
            candidate=next((x for x in t['understanding']['candidates'] if x['id']==candidate_id),None)
            if not candidate: raise Fault('unknown candidate',422)
            if edited_text and len(edited_text)>4000: raise Fault('edited judgment too long',422)
            if t.get('context_revision')!=self.store.revision(c): raise Fault('business context changed; re-understand required',409)
            t['selected']=candidate | ({'judgment':edited_text} if edited_text else {})
            t['judgment_confirmation']={'actor':actor.id,'at':now(),'task_version':t['version'],'digest':digest({'understanding':t['understanding'],'selected':t['selected'],'params':t['params']})}
            self.store.audit(c,actor.id,'human.judgment',t['judgment_confirmation'],id)
            t['epoch']=uuid.uuid4().hex; t['lease_until']=time.time()+60
            self._state(c,t,'assembling',actor)
        if not defer: self.assemble_pending(id,actor)
        return self.get(id,actor)

    def assemble_pending(self,id,actor):
        with self.store.tx() as c:
            t=self._load(c,id)
            if t['state']!='assembling': raise Fault('not awaiting assembly',409)
            try: self._assemble(c,t,actor)
            except Exception as e:
                t['error']=str(e) if isinstance(e,Fault) else 'invalid model plan'
                self._state(c,t,'model_failed' if not isinstance(e,Fault) else 'failed',actor,{'error':t['error']})
        return self.get(id,actor)

    def _assemble(self,c,t,actor):
        if not t['judgment_confirmation']: raise Fault('judgment confirmation missing',403)
        rules=t['understanding']['rules']; trace=t['discovery']
        def progress(event):
            trace.append(event)
            self.store.audit(c,actor.id,'plan.discovery',event,t['id'])
            t['lease_until']=time.time()+60
            self._save(c,t); c.commit(); c.execute('BEGIN IMMEDIATE')
        progress({'module':self.extension.entry_modules[0],'action':'high-level search','reason':'高层工具缺失或未验证；向子模块及关系模块展开'})
        modules=t['understanding']['module_ids']; tools={}
        # Consider reusable composites first, but never treat a candidate as proven generalization.
        reusable=None
        for r in c.execute('SELECT data FROM workflows ORDER BY id LIMIT 100'):
            w=json.loads(r[0])
            if t.get('workflow_id') and w['id']!=t['workflow_id']: continue
            try:
                self.registry.validate(c,w)
                if w['status']=='deprecated': raise Fault('workflow deprecated')
                if set(w['rules'])!=set(rules) or w['rules']!=rules: raise Fault('rule dependencies differ')
                self.registry.validate_evidence(c,w)
                reusable=w; progress({'action':'reuse','workflow':w['id'],'reason':'候选流程复用，仍需测试与最终确认'}); break
            except Fault as e: progress({'action':'reject composite','workflow':w['id'],'reason':str(e)})
        if t.get('workflow_id') and not reusable: raise Fault('requested workflow unavailable/incompatible',422)
        for mid in modules:
            for r in c.execute('SELECT t.data FROM tools t JOIN mappings m ON m.tool_id=t.id WHERE m.module_id=? LIMIT 50',(mid,)):
                tool=json.loads(r[0]); reason=None
                if not tool['available'] or tool['archived']: reason='能力未接入或已归档'
                elif t['environment'] not in tool['environments']: reason='环境不适用'
                elif not set(tool['permissions'])<=actor.permissions: reason='权限不足'
                progress({'module':mid,'tool':tool['id'],'action':'reject' if reason else 'select','reason':reason or '契约、环境、权限匹配'})
                if not reason: tools[tool['id']]=tool
        needed=self.extension.required_capabilities(t)
        if not needed<=tools.keys(): raise Fault('capability gap: '+','.join(sorted(needed-tools.keys())),422)
        if reusable: plan=Workflow.model_validate(reusable)
        else:
            context={'goal':t['selected'],'rules':rules,'module_ids':modules,'tools':list(tools.values()),'versions':{k:v['version'] for k,v in tools.items()}}
            plan=self._model(c,t,'plan',context,Workflow,actor)
            plan.status='candidate'; plan.verified_scope=[]
        self._check_plan(c,plan.model_dump(),t,actor)
        t['plan']=plan.model_dump(); t['plan_hash']=digest(t['plan'])
        progress({'action':'assemble upward','workflow':plan.id,'mapping':[{'step':s.id,'tool':s.tool_id,'inputs':s.inputs,'depends_on':s.depends_on} for s in plan.steps],'unmet':[]})
        self.store.audit(c,actor.id,'plan.assembled',{'plan':t['plan'],'plan_hash':t['plan_hash'],'trace':trace},t['id'])
        self._state(c,t,'awaiting_test',actor)

    def _check_plan(self,c,plan,t,actor):
        if t.get('context_revision')!=self.store.revision(c): raise Fault('business model changed; confirmations invalid',409)
        w=self.registry.validate(c,plan)
        if w.status=='enabled': self.registry.validate_evidence(c,w.model_dump())
        if w.rules!=t['understanding']['rules']: raise Fault('plan must bind confirmed business rule versions',409)
        for p in w.permissions: actor.require(p)
        self.extension.validate_plan(w,t)
        return w

    def _binding(self,t):
        return digest({k:t.get(k) for k in ('id','request','params','environment','understanding','selected','plan','plan_hash','test','context_revision')})

    def summary(self,id,actor):
        t=self.get(id,actor)
        return {'goal':t['selected'],'plan':t['plan'],'plan_hash':t['plan_hash'],'environment':t['environment'],'data_scope':t['params'],'test':t['test'],
          'side_effects':self.extension.side_effects,'compensation':self.extension.compensation_description,'irreversible':self.extension.irreversible,
          'binding':self._binding(t),'task_version':t['version']}

    def choose_test(self,id,version,mode,environment,actor,defer=False):
        actor.human(); actor.require('approve',id)
        if mode not in ('sandbox','environment','skip'): raise Fault('explicit test choice required',422)
        if mode=='environment' and environment!='test-local': raise Fault('only configured isolated test-local is available; production credentials forbidden',422)
        with self.store.tx() as c:
            t=self._load(c,id,version)
            if t['state'] not in ('awaiting_test','test_failed'): raise Fault('not awaiting test choice',409)
            self._check_plan(c,t['plan'],t,actor)
            t['final_confirmation']=None
            t['test']={'mode':mode,'environment':environment if mode=='environment' else 'sandbox' if mode=='sandbox' else None,'actor':actor.id,'at':now(),'plan_hash':t['plan_hash'],'params_hash':digest(t['params'])}
            self.store.audit(c,actor.id,'human.test_choice',t['test'],id)
            if mode=='skip':
                t['test']['result']='explicitly_skipped'; self._state(c,t,'test_skipped',actor); self._state(c,t,'awaiting_final',actor)
                return self.get_after_tx(c,t)
            t['epoch']=uuid.uuid4().hex; t['lease_until']=time.time()+60
            self._state(c,t,'testing',actor)
        if not defer: self._run_test(id,actor)
        return self.get(id,actor)

    def get_after_tx(self,c,t): return dict(t)

    def _run_test(self,id,actor):
        t=self.get(id,actor); epoch=t['epoch']
        # New authority for each test. Copy only business fixtures from local DB, no sessions, logs, credentials or production connections.
        with tempfile.TemporaryDirectory(prefix='sdh-sandbox-') as directory:
            sandbox=Store(Path(directory)/'test.sqlite3')
            self.extension.initialize_storage(sandbox)
            with self.store.connect() as src, sandbox.tx() as dst:
                dst.execute('PRAGMA defer_foreign_keys=ON')
                for table in ['nodes','tags','tools','mappings','relations','workflows']+self.extension.test_tables:
                    for r in src.execute('SELECT * FROM '+table):
                        dst.execute('INSERT INTO '+table+' VALUES('+','.join('?'*len(r))+')',tuple(r))
                dst.execute('UPDATE meta SET value=? WHERE key=\'revision\'',(self.store.revision(src),))
                st=dict(t); st['environment']='test-local' if t['test']['mode']=='environment' else 'sandbox'
                dst.execute('INSERT INTO tasks VALUES(?,?,?,?)',(id,st['version'],st['state'],canonical(st)))
            try:
                result=Executor(sandbox).run(st,actor,epoch)
                outcome={'result':'passed','evidence':result,'sandbox_chain':sandbox.verify_chain(),'isolation':'separate temporary SQLite; no credentials; business tables only'}
            except Exception as e:
                outcome={'result':'failed','error':str(e) if isinstance(e,Fault) else 'test runtime error','isolation':'separate temporary SQLite; no production effects'}
            with self.store.tx() as c:
                current=self._load(c,id)
                if current['state']!='testing' or current['epoch']!=epoch: raise Fault('test changed concurrently',409)
                current['test'].update(outcome); current['lease_until']=0
                self._state(c,current,'awaiting_final' if outcome['result']=='passed' else 'test_failed',actor,outcome)

    def confirm_final(self,id,version,binding,actor):
        actor.human(); actor.require('approve',id)
        with self.store.tx() as c:
            t=self._load(c,id,version)
            if t['state']!='awaiting_final' or not t['test'] or t['test']['result'] not in ('passed','explicitly_skipped'): raise Fault('not eligible for final confirmation',409)
            self._check_plan(c,t['plan'],t,actor)
            if binding!=self._binding(t): raise Fault('confirmation content changed',409)
            t['final_confirmation']={'actor':actor.id,'at':now(),'binding':binding,'task_version':version,'plan_hash':t['plan_hash'],'rules':t['plan']['rules'],'tool_versions':{s['tool_id']:s['tool_version'] for s in t['plan']['steps']},'environment':t['environment'],'params_hash':digest(t['params'])}
            self.store.audit(c,actor.id,'human.final',t['final_confirmation'],id)
            self._state(c,t,'ready',actor)
        return self.get(id,actor)

    def execute(self,id,actor,interrupt_after=None,defer=False):
        actor.require('execute',id)
        with self.store.connect() as c: existing=self._load(c,id)
        if existing['state']=='compensating': return self._compensate(id,actor)
        with self.store.tx() as c:
            t=self._load(c,id)
            if t['state']=='succeeded': return t
            if t['state'] not in ('ready','executing','verifying'): raise Fault('execution awaits protected human confirmation',409,{'state':t['state'],'confirmation_url':'/#task='+id})
            if not t['final_confirmation'] or t['final_confirmation']['binding']!=self._binding(t): raise Fault('stale final confirmation',409)
            self._check_plan(c,t['plan'],t,actor)
            if t['state'] in ('executing','verifying') and t['lease_until']>time.time(): raise Fault('execution in progress; lease not expired',409)
            t['epoch']=uuid.uuid4().hex; t['lease_until']=time.time()+60; epoch=t['epoch']
            if t['state']=='ready': self._state(c,t,'executing',actor)
            else:
                if t['state']=='verifying': t['state']='executing'
                self.store.audit(c,actor.id,'task.recovered',{'epoch':epoch,'plan_hash':t['plan_hash']},id); self._save(c,t)
        if defer: return self.get(id,actor)
        return self._run_execution(t,actor,epoch,interrupt_after)

    def execute_pending(self,id,actor):
        actor.require('execute',id)
        with self.store.connect() as c: t=self._load(c,id)
        if t['state']!='executing': raise Fault('no scheduled execution',409)
        return self._run_execution(t,actor,t['epoch'])

    def _run_execution(self,t,actor,epoch,interrupt_after=None):
        id=t['id']
        try:
            result=Executor(self.store).run(t,actor,epoch,interrupt_after)
            with self.store.tx() as c:
                current=self._load(c,id)
                if current['epoch']!=epoch: raise Fault('lease lost',409)
                self._state(c,current,'verifying',actor)
                # Business validation is mandatory and independent of model-supplied assertions.
                evidence=self.extension.verify(c,current)
                current['result']={'outputs':result,'business_verification':evidence}; current['lease_until']=0
                self._state(c,current,'succeeded',actor,current['result'])
            self._capture(id,actor)
        except Pause as p:
            with self.store.tx() as c:
                current=self._load(c,id); current['pending_step']=p.step; current['lease_until']=0; self._state(c,current,'awaiting_step_approval',actor,{'step':p.step})
        except Interrupted:
            # Simulates abrupt process death after a committed checkpoint; leave a recoverable state.
            with self.store.tx() as c:
                current=self._load(c,id); current['lease_until']=0; self._save(c,current)
            raise
        except Exception as e:
            with self.store.tx() as c:
                current=self._load(c,id)
                if current['epoch']!=epoch: raise Fault('lease lost',409)
                current['error']=str(e) if isinstance(e,Fault) else 'runtime adapter failed'; current['lease_until']=0
                self._state(c,current,'failed',actor,{'error':current['error']})
            with self.store.connect() as c:
                has_effect=self.extension.has_effects(c,current)
            if has_effect: self._compensate(id,actor)
        return self.get(id,actor)

    def _compensate(self,id,actor):
        with self.store.tx() as c:
            t=self._load(c,id)
            if t['state'] not in ('failed','manual_required','awaiting_step_approval','compensating'): raise Fault('not compensatable',409)
            recovering=t['state']=='compensating'
            if recovering and t['lease_until']>time.time(): raise Fault('compensation lease active',409)
            t['epoch']=uuid.uuid4().hex; t['lease_until']=time.time()+60
            if recovering:
                self.store.audit(c,actor.id,'task.compensation_recovered',{'epoch':t['epoch']},id); self._save(c,t)
            else: self._state(c,t,'compensating',actor)
        result=Executor(self.store).compensate(t,actor,t['epoch'])
        with self.store.tx() as c:
            current=self._load(c,id)
            if current['epoch']!=t['epoch']: raise Fault('compensation lease lost',409)
            current['compensation']=result; current['lease_until']=0
            self._state(c,current,'manual_required' if result['pending'] else 'compensated',actor,result)
        return self.get(id,actor)

    def retry_compensation(self,id,version,actor):
        actor.human(); actor.require('approve',id)
        with self.store.connect() as c:
            t=self._load(c,id,version)
            if t['state']!='manual_required': raise Fault('manual compensation not required',409)
        return self._compensate(id,actor)

    def approve_step(self,id,version,actor):
        actor.human(); actor.require('approve',id)
        with self.store.tx() as c:
            t=self._load(c,id,version)
            if t['state']!='awaiting_step_approval': raise Fault('no step awaiting approval',409)
            if t['final_confirmation']['binding']!=self._binding(t): raise Fault('approval binding changed',409)
            self._check_plan(c,t['plan'],t,actor)
            t['step_approvals'].append(t.pop('pending_step')); t['lease_until']=0
            self.store.audit(c,actor.id,'human.step',{'steps':t['step_approvals'],'binding':self._binding(t)},id)
            self._state(c,t,'executing',actor)
        return self.execute(id,actor)

    def _capture(self,id,actor):
        with self.store.tx() as c:
            t=self._load(c,id)
            if t['state']!='succeeded': raise Fault('capture requires verified success',409)
            try:
                capture=self._model(c,t,'capture',{'plan':t['plan'],'result':t['result'],'params':t['params'],'evidence_hash':t['last_hash']},Capture,actor)
                w=dict(t['plan']); w['status']='candidate'; w['name']=capture.name; w['applicability']=capture.applicability
                w['verified_scope']=[self.extension.verified_scope(t)|{'limitations':capture.limitations}]
                w['id']='wf-'+digest({'steps':w['steps'],'rules':w['rules'],'permissions':w['permissions']})[:16]
                saved=self.registry.save(c,w,actor); t['captured_workflow']=saved['id']
                self.store.audit(c,actor.id,'workflow.captured',{'id':saved['id'],'status':saved['status'],'scope':w['verified_scope']},id)
            except Exception as e:
                t['capture_error']=str(e) if isinstance(e,Fault) else 'capture model invalid; execution remains verified'
                self.store.audit(c,actor.id,'workflow.capture_failed',{'error':t['capture_error']},id)
            self._save(c,t)

    def revise(self,id,version,actor,params=None,plan=None,request=None):
        actor.require('task',id)
        with self.store.tx() as c:
            t=self._load(c,id,version)
            if t['state'] not in SAFE_REVISE: raise Fault('cannot modify an active or completed execution; create a new task',409)
            if c.execute('SELECT 1 FROM steps WHERE task_id=? LIMIT 1',(id,)).fetchone(): raise Fault('committed execution checkpoints require a new task',409)
            t['final_confirmation']=None; t['test']=None; t['step_approvals']=[]; t['error']=None
            if params is not None or request is not None or t['state'] in ('rejected','model_failed'):
                if params is not None: t['params']=self._params(params)
                if request is not None:
                    if not request.strip() or len(request)>4000: raise Fault('invalid request')
                    t['request']=request
                t['judgment_confirmation']=None; t['selected']=None; t['plan']=None; t['plan_hash']=None
                self._understand(c,t,actor)
            else:
                if plan is None: raise Fault('revised plan required',422)
                if not t['judgment_confirmation']: raise Fault('confirm judgment first',409)
                w=self._check_plan(c,plan,t,actor); t['plan']=w.model_dump(); t['plan_hash']=digest(t['plan'])
                if t['state']!='awaiting_test': self._state(c,t,'awaiting_test',actor,{'reason':'plan revised; downstream confirmations invalidated'})
                else: self._save(c,t)
            self.store.audit(c,actor.id,'task.revised',{'plan_hash':t['plan_hash'],'confirmations_invalidated':True},id)
        return self.get(id,actor)

    def reject(self,id,version,actor,cancel=False):
        actor.human(); actor.require('approve',id)
        with self.store.tx() as c:
            t=self._load(c,id,version)
            target='cancelled' if cancel else 'rejected'
            self._state(c,t,target,actor)
        return self.get(id,actor)

    def proposal(self,text,actor):
        actor.require('inspect')
        snapshot=self.factory.export(actor)
        # Bound graph editing context, separate from business understanding retrieval.
        if len(snapshot['nodes'])>200 or len(snapshot['relations'])>400: raise Fault('graph proposal context budget exceeded; narrow project scope',422)
        context={'text':text,'revision':snapshot['revision'],'nodes':snapshot['nodes'],'relations':snapshot['relations']}
        if len(canonical(context).encode())>60000: raise Fault('graph context budget exhausted',422)
        p=self.model.generate('proposal',context,Proposal)
        p=Proposal.model_validate(p.model_dump() if hasattr(p,'model_dump') else p)
        if len(canonical(p.model_dump()).encode())>262144: raise Fault('graph output budget exceeded',422)
        if p.base_revision!=snapshot['revision']: raise Fault('model proposal revision mismatch',422)
        changes=self.factory.preview([o.model_dump() for o in p.operations],p.base_revision,actor)
        with self.store.tx() as c: h=self.store.audit(c,actor.id,'model.graph_proposal',{'proposal':p.model_dump(),'diff':changes})
        return {'proposal':p.model_dump(),'diff':changes,'hash':h}

    def resume_test(self,id,actor):
        actor.require('task',id)
        with self.store.connect() as c:
            t=self._load(c,id)
            if t['state']!='testing' or t['lease_until']>time.time(): raise Fault('test not interrupted/lease active',409)
        self._run_test(id,actor); return self.get(id,actor)
