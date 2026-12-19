"""Collection domain policy. The framework contains no collection business rules.

A separately maintained extension may implement the same interface. Factory edits
structured business data only; adding executable adapters needs tool maintenance.
"""
import json
import re
from datetime import date
from core.store import ROOT,Fault

class CollectionExtension:
    id='demo-collections-v1'
    root_id='project'
    entry_modules=['finance']
    target_environment='local-demo'
    side_effects=['本地创建催款草稿；不会发送消息']
    compensation_description='按本任务逐份撤销草稿；补偿失败保存待人工动作'
    irreversible=[]
    test_tables=['customers','invoices']

    def initialize_storage(self,store):
        with store.connect() as c:
            c.executescript('''
            CREATE TABLE IF NOT EXISTS customers(id TEXT PRIMARY KEY,name TEXT);
            CREATE TABLE IF NOT EXISTS invoices(id TEXT PRIMARY KEY,customer_id TEXT REFERENCES customers(id),due_date TEXT,balance_cents INTEGER CHECK(balance_cents>=0),disputed INTEGER NOT NULL,version INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS drafts(id TEXT PRIMARY KEY,task_id TEXT,customer_id TEXT,invoice_ids TEXT,amount_cents INTEGER,content TEXT,status TEXT,UNIQUE(task_id,customer_id));
            ''')

    def package(self):
        def load(p):return json.loads((ROOT/'business'/p).read_text())
        return {'revision':0,'nodes':load('modules/nodes.json'),'tools':load('tools/contracts.json'),'relations':load('relations/relations.json'),'workflows':load('workflows/catalog.json')}

    def seed_data(self,c):
        from core.store import digest
        data=json.loads((ROOT/'business/fixtures/data.json').read_text())
        c.executemany('INSERT OR IGNORE INTO customers VALUES(:id,:name)',data['customers'])
        c.executemany('INSERT OR IGNORE INTO invoices VALUES(:id,:customer_id,:due_date,:balance_cents,:disputed,:version)',data['invoices'])
        return digest(data)

    def parameters(self,params):
        if set(params)-{'date','customer_ids','fault'}: raise Fault('unknown execution parameter')
        try: day=date.fromisoformat(params['date']).isoformat()
        except Exception: raise Fault('date must be ISO YYYY-MM-DD',422) from None
        ids=params.get('customer_ids',[])
        if not isinstance(ids,list) or len(ids)>1000 or any(not isinstance(x,str) or not re.fullmatch(r'[a-zA-Z0-9_.-]{1,80}',x) for x in ids): raise Fault('invalid customer scope',422)
        fault=params.get('fault','none')
        if fault not in ('none','verify','compensation'): raise Fault('invalid demo fault')
        return {'date':day,'customer_ids':sorted(set(ids)),'fault':fault}

    def validate_understanding(self,u):
        if not {'billing','disputes','drafts'}<=u.rules.keys(): raise Fault('required collection business rules omitted',422)

    def required_capabilities(self,t):
        return {'eligibility','create-draft','verify-drafts','retract-draft'}

    def validate_plan(self,w,t):
        if not {'eligibility','create-draft','verify-drafts'}<={s.tool_id for s in w.steps}: raise Fault('collection plan must include eligibility, draft creation and verification',422)
        if any(s.tool_id=='send-message' for s in w.steps): raise Fault('draft-only goal cannot send messages',403)
        required={'eligibility':{'date':'$params.date','customer_ids':'$params.customer_ids'},'create-draft':{'date':'$params.date','customer':'$item'},'verify-drafts':{'date':'$params.date','customer_ids':'$params.customer_ids'}}
        for s in w.steps:
            for k,v in required.get(s.tool_id,{}).items():
                if s.inputs.get(k)!=v: raise Fault('plan scope must use confirmed parameters',422)

    def verify(self,c,t):
        from business.tools.registry import verify
        ids=[s['id'] for s in t['plan']['steps'] if s['tool_id']=='create-draft']
        results=[json.loads(r['result']) for r in c.execute('SELECT step_key,result FROM steps WHERE task_id=?',(t['id'],)) if r['step_key'].split(':')[0] in ids]
        return verify(c,{'date':t['params']['date'],'customer_ids':t['params']['customer_ids'],'drafts':results},{'task_id':t['id'],'fault':t['params']['fault']})

    def has_effects(self,c,t):
        return bool(c.execute('SELECT 1 FROM drafts WHERE task_id=? LIMIT 1',(t['id'],)).fetchone())

    def verified_scope(self,t):
        return {'parameters':{k:v for k,v in t['params'].items() if k!='fault'},'environment':t['environment'],'evidence_hash':t['last_hash']}
