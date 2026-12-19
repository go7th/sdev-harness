"""Module factory: transactional trees, independent tool tree and graph."""
import json
from collections import deque
from core.contracts import Node, Tool, Relation, Operation, Snapshot, Workflow
from core.store import Fault, canonical, now, digest

class Factory:
    def __init__(self, store): self.store=store

    def inspect(self, node_id, actor, summary=False, c=None):
        actor.require('retrieve' if summary else 'inspect',node_id)
        if c is None:
            with self.store.connect() as cx: return self.inspect(node_id,actor,summary,cx)
        r=c.execute('SELECT * FROM nodes WHERE id=?',(node_id,)).fetchone()
        if not r: raise Fault('node not found: '+node_id,404)
        d=json.loads(r['data'])
        d.update(path=r['path'],depth=r['depth'],updated_at=d.pop('_updated_at',''))
        doc=d['documentation']
        d['warnings']=[] if doc['implementation_version']==doc['documented_implementation_version'] else ['说明与实现版本不匹配；不得视为已验证事实']
        d['has_children']=bool(c.execute('SELECT 1 FROM nodes WHERE parent_id=? LIMIT 1',(node_id,)).fetchone())
        if summary:
            d['overview']={k:doc[k] for k in ('responsibility','boundary','children_summary','expand_when')}
            d.pop('documentation')
        return d

    def query(self, actor, *, kind='input', parent_id=None, prefix=None, q='', tag=None, depth=None, limit=50, offset=0, budget=1000, mode='management'):
        actor.require('retrieve' if mode=='business' else 'inspect')
        if kind not in ('input','output'): raise Fault('unknown tree kind')
        limit=max(1,min(int(limit),200)); offset=max(0,int(offset)); budget=max(1,min(int(budget),10000))
        if offset+limit>budget: raise Fault('query resource budget exhausted',422)
        clauses=['n.kind=?']; args=[kind]
        if '*' not in actor.scope:
            if not actor.scope: return {'items':[],'revision':0,'next_offset':None}
            clauses.append('n.id IN ('+','.join('?'*len(actor.scope))+')'); args.extend(actor.scope)
        if prefix is not None:
            if not prefix.startswith('/') or not prefix.endswith('/'): raise Fault('prefix must be an ID path ending in /')
            clauses.extend(['n.path>=?','n.path<?']); args.extend([prefix,prefix[:-1]+'0'])
            if depth is not None:
                clauses.append('n.depth<=?'); args.append(prefix.count('/')-2+max(0,int(depth)))
        elif not q and not tag:
            clauses.append('n.parent_id IS ?'); args.append(parent_id)
        if q:
            clauses.append('(n.name LIKE ? OR n.id=?)'); args.extend(['%'+q[:200]+'%',q])
        if tag:
            clauses.append('EXISTS(SELECT 1 FROM tags WHERE node_id=n.id AND tag=?)'); args.append(tag)
        args.extend([limit+1,offset])
        with self.store.connect() as c:
            rows=c.execute('SELECT n.id FROM nodes n WHERE '+' AND '.join(clauses)+' ORDER BY n.path LIMIT ? OFFSET ?',args).fetchall()
            ids=[r[0] for r in rows[:limit]]
            return {'items':[self.inspect(i,actor,mode=='business',c) for i in ids], 'revision':self.store.revision(c), 'next_offset':offset+limit if len(rows)>limit else None,'budget_used':offset+len(rows)}

    def ancestors(self, node_id, actor, limit=200):
        n=self.inspect(node_id,actor)
        ids=n['path'].strip('/').split('/')[:-1]
        return [self.inspect(i,actor,True) for i in ids[-max(1,min(limit,10000)):]]

    def relations(self, actor, node_id=None, limit=200, offset=0):
        actor.require('inspect',node_id)
        with self.store.connect() as c:
            rows=c.execute('SELECT data FROM relations WHERE (? IS NULL OR source=? OR target=?) ORDER BY id LIMIT ? OFFSET ?',
                (node_id,node_id,node_id,max(1,min(limit,500)),max(0,offset))).fetchall()
            result=[json.loads(r[0]) for r in rows]
            return [r for r in result if '*' in actor.scope or {r['source'],r['target']}<=actor.scope]

    def tools(self, actor, module_id=None, limit=100, offset=0):
        actor.require('inspect',module_id)
        with self.store.connect() as c:
            rows=c.execute('SELECT t.data FROM tools t WHERE (? IS NULL OR EXISTS(SELECT 1 FROM mappings m WHERE m.tool_id=t.id AND m.module_id=?)) ORDER BY t.id LIMIT ? OFFSET ?',
                (module_id,module_id,max(1,min(limit,200)),max(0,offset))).fetchall()
            return [json.loads(r[0]) for r in rows if '*' in actor.scope or set(json.loads(r[0])['module_ids'])<=actor.scope]

    def refs(self,c,id,entity='node'):
        out=[]
        if entity=='node':
            for r in c.execute('SELECT id FROM nodes WHERE parent_id=?',(id,)): out.append({'type':'child','id':r[0]})
            for r in c.execute('SELECT id FROM relations WHERE source=? OR target=?',(id,id)): out.append({'type':'relation','id':r[0]})
            for r in c.execute('SELECT id FROM tools WHERE node_id=? UNION SELECT tool_id FROM mappings WHERE module_id=?',(id,id)): out.append({'type':'tool','id':r[0]})
        for r in c.execute('SELECT id,data FROM workflows'):
            w=json.loads(r['data'])
            if (entity=='node' and (id in w['module_ids'] or id in w['rules'])) or (entity=='tool' and any(s['tool_id']==id or s.get('compensation')==id for s in w['steps'])):
                out.append({'type':'workflow','id':r['id']})
        for r in c.execute("SELECT id,data FROM tasks WHERE state NOT IN ('succeeded','cancelled','compensated','failed','manual_required')"):
            task=json.loads(r['data']); p=task.get('plan') or {}
            if (entity=='tool' and any(s['tool_id']==id for s in p.get('steps',[]))) or (entity=='node' and id in (task.get('understanding') or {}).get('module_ids',[])):
                out.append({'type':'active_task','id':r['id']})
        return out

    def _write_node(self,c,value,old=None):
        n=Node.model_validate(value)
        parent=c.execute('SELECT * FROM nodes WHERE id=?',(n.parent_id,)).fetchone() if n.parent_id else None
        if n.parent_id and (not parent or parent['kind']!=n.kind): raise Fault('parent missing or different tree')
        if old and parent and parent['path'].startswith(old['path']): raise Fault('tree cycle forbidden')
        if old and n.kind != old['kind']: raise Fault('cannot change tree kind')
        path=(parent['path'] if parent else '/')+n.id+'/'
        depth=parent['depth']+1 if parent else 0
        d=n.model_dump(); d['_updated_at']=now()
        c.execute('INSERT INTO nodes VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET parent_id=excluded.parent_id,path=excluded.path,depth=excluded.depth,name=excluded.name,version=excluded.version,data=excluded.data',
                  (n.id,n.kind,n.parent_id,path,depth,n.name,n.version,canonical(d)))
        c.execute('DELETE FROM tags WHERE node_id=?',(n.id,))
        c.executemany('INSERT OR IGNORE INTO tags VALUES(?,?)',[(n.id,t) for t in n.tags])
        if old and path!=old['path']:
            c.execute('UPDATE nodes SET path=? || substr(path,?),depth=depth+? WHERE path>=? AND path<? AND id!=?',
                 (path,len(old['path'])+1,depth-old['depth'],old['path'],old['path'][:-1]+'0',n.id))

    def _write_tool(self,c,value):
        from business.tools.registry import IMPLEMENTATIONS
        t=Tool.model_validate(value)
        n=c.execute('SELECT kind FROM nodes WHERE id=?',(t.node_id,)).fetchone()
        if not n or n[0]!='output': raise Fault('tool must belong to output tree')
        for mid in t.module_ids:
            n=c.execute('SELECT kind FROM nodes WHERE id=?',(mid,)).fetchone()
            if not n or n[0]!='input': raise Fault('business mapping missing')
        # An editable contract cannot grant an implementation fewer permissions or hide effects.
        spec=IMPLEMENTATIONS.get(t.implementation)
        if not spec: raise Fault('implementation not in maintained allowlist')
        for field in ('permissions','side_effects','input_schema','output_schema','environments','compensation','irreversible','available'):
            if getattr(t,field)!=spec[field]: raise Fault('implementation contract mismatch: '+field)
        c.execute('INSERT INTO tools VALUES(?,?,?,?) ON CONFLICT(id) DO UPDATE SET node_id=excluded.node_id,version=excluded.version,data=excluded.data',(t.id,t.node_id,t.version,canonical(t.model_dump())))
        c.execute('DELETE FROM mappings WHERE tool_id=?',(t.id,))
        c.executemany('INSERT INTO mappings VALUES(?,?)',[(t.id,mid) for mid in t.module_ids])

    def _write_relation(self,c,value):
        r=Relation.model_validate(value)
        nodes=[c.execute('SELECT kind FROM nodes WHERE id=?',(i,)).fetchone() for i in (r.source,r.target)]
        if not all(nodes): raise Fault('relation endpoint missing')
        if r.kind=='maps':
            if {n[0] for n in nodes}!={'input','output'}: raise Fault('maps must link input/output')
        elif any(n[0]!='input' for n in nodes): raise Fault('business graph edges require input nodes')
        c.execute('INSERT INTO relations VALUES(?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET source=excluded.source,target=excluded.target,version=excluded.version,data=excluded.data',(r.id,r.source,r.target,r.version,canonical(r.model_dump())))

    def _operation(self,c,o):
        table={'node':'nodes','tool':'tools','relation':'relations'}[o.entity]
        old=c.execute(f'SELECT * FROM {table} WHERE id=?',(o.id,)).fetchone()
        creating=o.op in ('add','link')
        if creating and old: raise Fault('ID already exists',409)
        if not creating and not old: raise Fault('entity not found',404)
        if old and o.expected_version!=old['version']: raise Fault('entity version conflict; reload',409)
        if o.op in ('delete','unlink'):
            refs=self.refs(c,o.id,o.entity) if o.entity!='relation' else []
            if refs: raise Fault('referenced entity; unlink explicitly or archive',409,refs)
            if o.entity=='node': c.execute('DELETE FROM tags WHERE node_id=?',(o.id,))
            if o.entity=='tool': c.execute('DELETE FROM mappings WHERE tool_id=?',(o.id,))
            c.execute(f'DELETE FROM {table} WHERE id=?',(o.id,)); return
        value=json.loads(old['data']) if old else {}
        value.pop('_updated_at',None)
        if o.op=='move' and (o.entity!='node' or set(o.value)!={'parent_id'}): raise Fault('move only changes parent_id')
        if any(k in o.value for k in ('id','version')): raise Fault('ID/version are factory controlled')
        value.update(o.value); value['id']=o.id; value['version']=old['version']+1 if old else 1
        if o.op=='archive':
            if o.entity=='relation': raise Fault('unlink relation instead')
            value['archived']=True
        {'node':lambda:self._write_node(c,value,old),'tool':lambda:self._write_tool(c,value),'relation':lambda:self._write_relation(c,value)}[o.entity]()

    def _guard_changes(self,c):
        if c.execute("SELECT 1 FROM tasks WHERE state IN ('understanding','assembling','executing','verifying','testing','compensating','awaiting_step_approval') LIMIT 1").fetchone():
            raise Fault('active execution/test or paused execution prevents structural changes',409)

    def _invalidate(self,c,actor):
        # Conservative local policy: any model change requires re-understanding pre-execution tasks.
        for row in c.execute("SELECT data FROM tasks WHERE state IN ('received','understanding','awaiting_judgment','assembling','awaiting_test','test_failed','awaiting_final','ready','model_failed','rejected')").fetchall():
            t=json.loads(row[0]); old=t['state']; t['state']='model_failed'; t['version']+=1
            t.update(understanding=None,selected=None,judgment_confirmation=None,plan=None,plan_hash=None,test=None,final_confirmation=None,step_approvals=[],error='业务模型已变更；旧判断及下游确认失效，请重新理解')
            self.store.audit(c,actor.id,'task.invalidated',{'from':old,'reason':'business model revision changed'},t['id'])
            c.execute('UPDATE tasks SET state=?,version=?,data=? WHERE id=?',(t['state'],t['version'],canonical(t),t['id']))

    def apply(self, operations, expected_revision, actor):
        actor.require('manage'); actor.human()
        ops=[Operation.model_validate(o) for o in operations]
        for o in ops: actor.require('manage',o.id)
        with self.store.tx() as c:
            if expected_revision!=self.store.revision(c): raise Fault('model revision conflict; reload/regenerate proposal',409)
            self._guard_changes(c)
            for o in ops: self._operation(c,o)
            self._invalidate(c,actor)
            c.execute("UPDATE meta SET value=value+1 WHERE key='revision'")
            rev=self.store.revision(c)
            h=self.store.audit(c,actor.id,'factory.change',{'revision':rev,'operations':[o.model_dump() for o in ops]})
            return {'revision':rev,'hash':h}

    def export(self,actor):
        actor.require('inspect')
        if '*' not in actor.scope: raise Fault('full snapshot requires project scope',403)
        with self.store.connect() as c:
            nodes=[]
            for r in c.execute('SELECT data FROM nodes ORDER BY depth,id'):
                d=json.loads(r[0]); d.pop('_updated_at',None); nodes.append(d)
            return Snapshot(revision=self.store.revision(c), nodes=nodes,tools=[json.loads(r[0]) for r in c.execute('SELECT data FROM tools ORDER BY id')],relations=[json.loads(r[0]) for r in c.execute('SELECT data FROM relations ORDER BY id')],workflows=[json.loads(r[0]) for r in c.execute('SELECT data FROM workflows ORDER BY id')]).model_dump()

    def import_snapshot(self, data, expected_revision, actor, initial=False):
        actor.require('manage'); actor.human()
        if '*' not in actor.scope: raise Fault('import requires project scope',403)
        s=Snapshot.model_validate(data)
        ids=[n.id for n in s.nodes]
        if len(ids)!=len(set(ids)): raise Fault('duplicate node ID')
        with self.store.tx() as c:
            rev=self.store.revision(c)
            if rev!=expected_revision: raise Fault('revision conflict',409)
            if c.execute("SELECT 1 FROM tasks WHERE state NOT IN ('succeeded','cancelled','compensated','failed','manual_required') LIMIT 1").fetchone(): raise Fault('active tasks prevent snapshot replacement',409)
            for table in ('mappings','tools','relations','tags','workflows'): c.execute(f'DELETE FROM {table}')
            # Delete descendants first to preserve FK integrity without disabling checks.
            for r in c.execute('SELECT id FROM nodes ORDER BY depth DESC').fetchall(): c.execute('DELETE FROM nodes WHERE id=?',(r[0],))
            pending={n.id:n for n in s.nodes}; children={}; queue=deque()
            for n in s.nodes:
                if n.parent_id is None: queue.append(n.id)
                else: children.setdefault(n.parent_id,[]).append(n.id)
            visited=0
            while queue:
                i=queue.popleft(); n=pending[i]; self._write_node(c,n.model_dump()); visited+=1
                queue.extend(children.get(i,[]))
            if visited!=len(pending): raise Fault('missing parent or cyclic ownership')
            for t in s.tools: self._write_tool(c,t.model_dump())
            for r in s.relations: self._write_relation(c,r.model_dump())
            from core.workflows import Registry
            reg=Registry(self.store)
            for w in s.workflows: reg.save(c,w,actor)
            c.execute("UPDATE meta SET value=value+1 WHERE key='revision'")
            h=self.store.audit(c,actor.id,'factory.import',{'snapshot_hash':digest(s.model_dump()),'nodes':len(ids),'revision':rev+1})
            return {'revision':rev+1,'hash':h}

    def preview(self, operations, base_revision, actor):
        """Validate exact changes in rolled-back transaction and show before/after."""
        actor.require('inspect')
        with self.store.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            try:
                if self.store.revision(c)!=base_revision: raise Fault('revision conflict',409)
                changes=[]
                for raw in operations:
                    o=Operation.model_validate(raw)
                    table={'node':'nodes','tool':'tools','relation':'relations'}[o.entity]
                    r=c.execute(f'SELECT data FROM {table} WHERE id=?',(o.id,)).fetchone()
                    before=json.loads(r[0]) if r else None
                    self._operation(c,o)
                    r=c.execute(f'SELECT data FROM {table} WHERE id=?',(o.id,)).fetchone()
                    changes.append({'entity':o.entity,'id':o.id,'before':before,'after':json.loads(r[0]) if r else None})
                return changes
            finally: c.rollback()
