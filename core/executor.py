"""Bounded declarative executor. Each local action + checkpoint is atomic."""
import json
import time
from jsonschema import Draft202012Validator, FormatChecker
from business.tools.registry import IMPLEMENTATIONS
from core.store import Fault,canonical,digest
from core.workflows import Registry

class Pause(Exception):
    def __init__(self,step): self.step=step

class Interrupted(Exception):
    """Used by crash-recovery tests, not exposed as model-controlled execution."""


def resolve(value,ctx):
    if isinstance(value,str) and value.startswith('$'):
        parts=value[1:].split('.'); out=ctx
        for p in parts:
            if not isinstance(out,dict) or p not in out: raise Fault('invalid data reference: '+value,422)
            out=out[p]
        return out
    if isinstance(value,list): return [resolve(x,ctx) for x in value]
    if isinstance(value,dict): return {k:resolve(v,ctx) for k,v in value.items()}
    return value


def condition(a,ctx):
    if not isinstance(a,dict) or set(a)-{'path','op','value'}: raise Fault('invalid assertion',422)
    value=resolve(a.get('path'),ctx); expected=a.get('value')
    op=a.get('op')
    if op=='eq': return value==expected
    if op=='truthy': return bool(value)
    if op=='count_lte': return isinstance(value,(list,dict)) and len(value)<=int(expected)
    if op=='not_empty': return bool(value)
    raise Fault('unsupported assertion operator',422)

class Executor:
    def __init__(self,store): self.store=store
    def validate_io(self,schema,value):
        try:
            # Disable network schema references: contracts have no external references.
            text=canonical(schema)
            if '"$ref"' in text: raise Fault('external or recursive schema references are not permitted')
            Draft202012Validator.check_schema(schema)
            Draft202012Validator(schema,format_checker=FormatChecker()).validate(value)
        except Fault: raise
        except Exception: raise Fault('tool input/output schema validation failed',422) from None

    def _lease(self,c,task,epoch):
        r=c.execute('SELECT data FROM tasks WHERE id=?',(task['id'],)).fetchone()
        if not r: raise Fault('task missing',404)
        current=json.loads(r[0])
        if current.get('epoch')!=epoch or current['state'] not in ('executing','testing','compensating'):
            raise Fault('execution lease lost',409)
        current['lease_until']=time.time()+60
        c.execute('UPDATE tasks SET data=? WHERE id=?',(canonical(current),task['id']))
        return current

    def _invoke(self,c,tool,inputs,task,actor,key,deadline):
        if task['environment'] not in tool['environments'] or tool['archived'] or not tool['available']: raise Fault('tool not available in target environment',403)
        for p in tool['permissions']: actor.require(p)
        for mid in tool['module_ids']: actor.require('inspect',mid)
        impl=IMPLEMENTATIONS.get(tool['implementation'])
        if not impl: raise Fault('unregistered implementation',422)
        # Independently enforce maintained minimum privileges and effects.
        for p in impl['permissions']: actor.require(p)
        for field in ('permissions','side_effects','input_schema','output_schema','environments','compensation','irreversible','available'):
            if tool[field]!=impl[field]: raise Fault('tool contract tampered',409)
        self.validate_io(tool['input_schema'],inputs)
        c.set_progress_handler(lambda:1 if time.monotonic()>deadline else 0,1000)
        try:
            if time.monotonic()>deadline: raise Fault('tool deadline exceeded',408)
            result=impl['fn'](c,inputs,{'task_id':task['id'],'fault':task['params'].get('fault','none'),'key':key,'deadline':deadline})
            if time.monotonic()>deadline: raise Fault('tool deadline exceeded',408)
            self.validate_io(tool['output_schema'],result)
            return result
        finally: c.set_progress_handler(None,0)

    def run(self,task,actor,epoch,interrupt_after=None):
        w=task['plan']; outputs={}; calls=0; total_deadline=time.monotonic()+120
        with self.store.connect() as c: Registry(self.store).validate(c,w)
        for raw in w['steps']:
            from core.contracts import Step
            s=Step.model_validate(raw)
            context={'params':task['params'],'steps':outputs}
            if s.when and not condition(s.when,context): outputs[s.id]=[]; continue
            if s.approval and s.id not in task.get('step_approvals',[]): raise Pause(s.id)
            items=resolve(s.foreach,context) if s.foreach else [None]
            if not isinstance(items,list) or len(items)>s.max_items: raise Fault('bounded loop exceeded',422)
            values=[]
            # Pages are slices of a bounded list, not unbounded fetch loops.
            for page in range(0,len(items),s.page_size):
                for index in range(page,min(page+s.page_size,len(items))):
                    if calls>=2000 or time.monotonic()>total_deadline: raise Fault('workflow execution budget exhausted',422)
                    calls+=1; key=f'{s.id}:{index}'
                    ctx=context | {'item':items[index]}; inputs=resolve(s.inputs,ctx)
                    ih=digest({'tool':s.tool_id,'version':s.tool_version,'inputs':inputs})
                    for attempt in range(s.retries+1):
                        try:
                            with self.store.tx() as c:
                                self._lease(c,task,epoch)
                                Registry(self.store).validate(c,w)
                                prior=c.execute('SELECT * FROM steps WHERE task_id=? AND step_key=?',(task['id'],key)).fetchone()
                                if prior:
                                    if prior['input_hash']!=ih or prior['compensated']: raise Fault('checkpoint inputs changed or already compensated',409)
                                    result=json.loads(prior['result'])
                                else:
                                    r=c.execute('SELECT data FROM tools WHERE id=?',(s.tool_id,)).fetchone()
                                    t=json.loads(r[0])
                                    if s.retries>t['retry'] or s.timeout_seconds>t['timeout_seconds']: raise Fault('execution bounds exceed tool contract',422)
                                    result=self._invoke(c,t,inputs,task,actor,key,min(total_deadline,time.monotonic()+s.timeout_seconds))
                                    for a in s.assertions:
                                        if not condition(a,ctx|{'result':result}): raise Fault('step assertion failed',422)
                                    c.execute('INSERT INTO steps(task_id,step_key,input_hash,result) VALUES(?,?,?,?)',(task['id'],key,ih,canonical(result)))
                                    self.store.audit(c,actor.id,'tool.call',{'step':key,'tool':s.tool_id,'version':s.tool_version,'implementation':t['implementation'],'contract_hash':digest(t),'input_refs':s.inputs,'input_hash':ih,'result':result,'attempt':attempt,'environment':task['environment'],'plan_hash':task['plan_hash']},task['id'])
                            break
                        except Fault as exc:
                            # Only transient timeout errors may retry; business/permission failures never do.
                            if attempt>=s.retries or exc.status not in (408,503): raise
                            with self.store.tx() as c: self.store.audit(c,actor.id,'tool.retry',{'step':key,'attempt':attempt+1,'error':str(exc)},task['id'])
                    values.append(result)
                    if interrupt_after is not None and calls==interrupt_after: raise Interrupted()
            outputs[s.id]=values if s.foreach else values[0] if values else None
        for a in w['assertions']:
            if not condition(a,{'params':task['params'],'steps':outputs}): raise Fault('workflow result assertion failed',422)
        return outputs

    def compensate(self,task,actor,epoch):
        completed=[]; pending=[]
        for s in reversed(task['plan']['steps']):
            if not s.get('compensation'): continue
            with self.store.connect() as c:
                rows=c.execute('SELECT * FROM steps WHERE task_id=? AND step_key LIKE ? ORDER BY step_key DESC',(task['id'],s['id']+':%')).fetchall()
            for r in rows:
                if r['compensated']: completed.append(r['step_key']); continue
                try:
                    with self.store.tx() as c:
                        self._lease(c,task,epoch)
                        tr=c.execute('SELECT data FROM tools WHERE id=?',(s['compensation'],)).fetchone()
                        if not tr: raise Fault('compensation capability missing')
                        t=json.loads(tr[0]); result=json.loads(r['result'])
                        if t['version']!=s.get('compensation_version'): raise Fault('compensation version changed; manual review required',409)
                        out=self._invoke(c,t,{'draft_id':result['draft_id']},task,actor,'compensate:'+r['step_key'],time.monotonic()+5)
                        c.execute('UPDATE steps SET compensated=1 WHERE task_id=? AND step_key=?',(task['id'],r['step_key']))
                        self.store.audit(c,actor.id,'tool.compensated',{'step':r['step_key'],'tool':s['compensation'],'result':out},task['id'])
                    completed.append(r['step_key'])
                except Exception as e:
                    pending.append({'step':r['step_key'],'tool':s['compensation'],'error':str(e) if isinstance(e,Fault) else 'compensation adapter error'})
                    with self.store.tx() as c: self.store.audit(c,actor.id,'tool.compensation_failed',pending[-1],task['id'])
        return {'completed':completed,'pending':pending}
