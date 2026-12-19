import json
from core.contracts import Workflow
from core.store import Fault, canonical, digest

class Registry:
    def __init__(self,store): self.store=store
    def validate(self,c,w):
        w=Workflow.model_validate(w)
        for mid in w.module_ids:
            if not c.execute("SELECT 1 FROM nodes WHERE id=? AND kind='input'",(mid,)).fetchone(): raise Fault('workflow module missing')
        for mid,version in w.rules.items():
            r=c.execute('SELECT version,data FROM nodes WHERE id=?',(mid,)).fetchone()
            if not r or r['version']!=version or json.loads(r['data'])['archived']: raise Fault('rule dependency incompatible: '+mid,409)
            doc=json.loads(r['data'])['documentation']
            if doc['implementation_version']!=doc['documented_implementation_version']: raise Fault('unverified implementation documentation: '+mid,409)
        for s in w.steps:
            for tid in [s.tool_id]+([s.compensation] if s.compensation else []):
                r=c.execute('SELECT data FROM tools WHERE id=?',(tid,)).fetchone()
                if not r: raise Fault('capability gap: '+tid,422)
                t=json.loads(r[0])
                if t['archived'] or not t['available']: raise Fault('tool unavailable: '+tid,422)
                if tid==s.compensation and t['version']!=s.compensation_version: raise Fault('compensation version incompatible: '+tid,409)
                if tid==s.tool_id and t['version']!=s.tool_version: raise Fault('tool version incompatible: '+tid,409)
                if tid==s.tool_id and s.compensation!=t['compensation']: raise Fault('compensation must match tool contract')
                if tid==s.tool_id and (s.retries>t['retry'] or s.timeout_seconds>t['timeout_seconds']): raise Fault('execution bounds exceed tool contract')
                if not set(t['permissions'])<=set(w.permissions): raise Fault('workflow omits tool permissions')
            if not s.compensation and s.compensation_version is not None: raise Fault('unexpected compensation version')
        return w
    def validate_evidence(self,c,w):
        if not w.get('verified_scope'): raise Fault('cannot publish without verification evidence',409)
        for scope in w['verified_scope']:
            r=c.execute('SELECT kind,task_id FROM audit WHERE hash=?',(scope.get('evidence_hash'),)).fetchone()
            if not r or r['kind']!='task.succeeded': raise Fault('verification evidence missing from authority',409)
            task=c.execute("SELECT data FROM tasks WHERE id=? AND state='succeeded'",(r['task_id'],)).fetchone()
            if not task: raise Fault('verification evidence task not successful',409)
            t=json.loads(task[0])
            if t['plan']['steps']!=w['steps'] or t['plan']['rules']!=w['rules']: raise Fault('evidence belongs to a different plan',409)
        return True

    def save(self,c,w,actor):
        w=self.validate(c,w)
        if w.status=='enabled': self.validate_evidence(c,w.model_dump())
        fp=digest({'steps':[s.model_dump() for s in w.steps],'rules':w.rules,'permissions':w.permissions})
        row=c.execute('SELECT id,data FROM workflows WHERE fingerprint=?',(fp,)).fetchone()
        if row: return json.loads(row['data'])
        old=c.execute('SELECT version FROM workflows WHERE id=?',(w.id,)).fetchone()
        if old and w.version!=old[0]+1: raise Fault('workflow version conflict',409)
        c.execute('INSERT INTO workflows VALUES(?,?,?,?) ON CONFLICT(id) DO UPDATE SET fingerprint=excluded.fingerprint,version=excluded.version,data=excluded.data',(w.id,fp,w.version,canonical(w.model_dump())))
        self.store.audit(c,actor.id,'workflow.register',{'workflow':w.model_dump(),'fingerprint':fp})
        return w.model_dump()
    def list(self,actor,limit=100,offset=0):
        actor.require('inspect')
        with self.store.connect() as c:
            return [json.loads(r[0]) for r in c.execute('SELECT data FROM workflows ORDER BY id LIMIT ? OFFSET ?',(min(max(limit,1),200),max(offset,0)))]
    def get(self,id,actor):
        actor.require('inspect')
        with self.store.connect() as c:
            r=c.execute('SELECT data FROM workflows WHERE id=?',(id,)).fetchone()
            if not r: raise Fault('workflow not found',404)
            return json.loads(r[0])
    def status(self,id,status,version,actor):
        actor.require('manage'); actor.human()
        if status not in ('enabled','deprecated'): raise Fault('invalid publication status')
        with self.store.tx() as c:
            r=c.execute('SELECT data FROM workflows WHERE id=?',(id,)).fetchone()
            if not r: raise Fault('workflow not found',404)
            w=json.loads(r[0])
            if w['version']!=version: raise Fault('version conflict',409)
            if status=='enabled': self.validate_evidence(c,w)
            if status=='enabled': self.validate(c,w)
            w['version']+=1; w['status']=status
            c.execute('UPDATE workflows SET version=?,data=? WHERE id=?',(w['version'],canonical(w),id))
            self.store.audit(c,actor.id,'workflow.publish',{'id':id,'version':w['version'],'status':status})
            return w
