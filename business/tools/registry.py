"""Maintained atomic business adapters. No arbitrary file/SQL/command adapter."""
import json
import uuid
from datetime import date
from core.store import Fault, canonical

STRING={'type':'string','maxLength':200}
CUSTOMER={'type':'object','additionalProperties':False,'required':['customer_id','invoice_ids','amount_cents','invoice_versions'], 'properties':{
    'customer_id':STRING,'invoice_ids':{'type':'array','items':STRING,'maxItems':1000},'amount_cents':{'type':'integer','minimum':1},'invoice_versions':{'type':'object','additionalProperties':{'type':'integer'}}}}
DRAFT={'type':'object','additionalProperties':False,'required':['draft_id','customer_id','amount_cents','status'],'properties':{'draft_id':STRING,'customer_id':STRING,'amount_cents':{'type':'integer'},'status':{'enum':['draft','retracted']}}}

def obj(properties,required=None):
    return {'type':'object','additionalProperties':False,'properties':properties,'required':required if required is not None else list(properties)}

DATE_INPUT=obj({'date':{'type':'string','format':'date'},'customer_ids':{'type':'array','items':STRING,'maxItems':1000}})
ELIGIBLE_OUT=obj({'customers':{'type':'array','items':CUSTOMER,'maxItems':1000},'date':{'type':'string'},'excluded_disputes':{'type':'integer'},'source':'placeholder'})
ELIGIBLE_OUT['properties'].pop('source'); ELIGIBLE_OUT['required'].remove('source')
DRAFT_INPUT=obj({'date':{'type':'string','format':'date'},'customer':CUSTOMER})
VERIFY_INPUT=obj({'date':{'type':'string','format':'date'},'customer_ids':{'type':'array','items':STRING,'maxItems':1000},'drafts':{'type':'array','items':DRAFT,'maxItems':1000}})
VERIFY_OUT=obj({'valid':{'type':'boolean'},'draft_count':{'type':'integer'},'amount_cents':{'type':'integer'}})
RETRACT_INPUT=obj({'draft_id':STRING})
RETRACT_OUT=obj({'draft_id':STRING,'status':{'enum':['retracted']}})
SEND_INPUT=obj({'draft_id':STRING})
SEND_OUT=obj({'message_id':STRING})

def eligible(c,inputs,ctx):
    day=date.fromisoformat(inputs['date']).isoformat()
    ids=inputs['customer_ids']
    where=' AND i.customer_id IN ('+','.join('?'*len(ids))+')' if ids else ''
    rows=c.execute('SELECT i.* FROM invoices i WHERE i.due_date<? AND i.balance_cents>0'+where+' ORDER BY i.customer_id,i.id LIMIT 1001',[day]+ids).fetchall()
    if len(rows)>1000: raise Fault('business resource budget exceeded; narrow customer scope',422)
    grouped={}; excluded=0
    for r in rows:
        if r['disputed']: excluded+=1; continue
        v=grouped.setdefault(r['customer_id'],dict(customer_id=r['customer_id'],invoice_ids=[],amount_cents=0,invoice_versions={}))
        v['invoice_ids'].append(r['id']); v['amount_cents']+=r['balance_cents']; v['invoice_versions'][r['id']]=r['version']
    return {'customers':list(grouped.values()),'date':day,'excluded_disputes':excluded}

def create_draft(c,inputs,ctx):
    customer=inputs['customer']; cid=customer['customer_id']
    current=eligible(c,{'date':inputs['date'],'customer_ids':[cid]},ctx)['customers']
    if len(current)!=1 or current[0]!=customer: raise Fault('eligibility changed; replan required',409)
    existing=c.execute('SELECT * FROM drafts WHERE task_id=? AND customer_id=?',(ctx['task_id'],cid)).fetchone()
    if existing:
        if existing['status']!='draft' or existing['invoice_ids']!=canonical(customer['invoice_ids']) or existing['amount_cents']!=customer['amount_cents']:
            raise Fault('idempotency conflict',409)
        return {'draft_id':existing['id'],'customer_id':cid,'amount_cents':existing['amount_cents'],'status':existing['status']}
    did=str(uuid.uuid5(uuid.NAMESPACE_URL,ctx['task_id']+':'+cid))
    # Exact integer arithmetic; this only creates a local draft, never sends a message.
    amount=customer['amount_cents']
    content=f"截至 {inputs['date']}，未清偿逾期金额 {amount//100}.{amount%100:02d} 元，请核对。"
    c.execute('INSERT INTO drafts VALUES(?,?,?,?,?,?,?)',(did,ctx['task_id'],cid,canonical(customer['invoice_ids']),amount,content,'draft'))
    return {'draft_id':did,'customer_id':cid,'amount_cents':amount,'status':'draft'}

def verify(c,inputs,ctx):
    if ctx.get('fault') in ('verify','compensation'): raise Fault('演示故障注入：业务后置验证失败',422)
    expected=eligible(c,{'date':inputs['date'],'customer_ids':inputs['customer_ids']},ctx)['customers']
    rows=c.execute("SELECT * FROM drafts WHERE task_id=? AND status='draft' ORDER BY customer_id",(ctx['task_id'],)).fetchall()
    actual={r['customer_id']:r for r in rows}
    if len(actual)!=len(expected) or len(inputs['drafts'])!=len(rows): raise Fault('draft count assertion failed',422)
    for e in expected:
        r=actual.get(e['customer_id'])
        if not r or r['amount_cents']!=e['amount_cents'] or json.loads(r['invoice_ids'])!=e['invoice_ids']: raise Fault('draft content assertion failed',422)
    return {'valid':True,'draft_count':len(rows),'amount_cents':sum(r['amount_cents'] for r in rows)}

def retract(c,inputs,ctx):
    if ctx.get('fault')=='compensation': raise Fault('演示故障注入：草稿撤销失败',422)
    r=c.execute('SELECT * FROM drafts WHERE id=? AND task_id=?',(inputs['draft_id'],ctx['task_id'])).fetchone()
    if not r: raise Fault('draft not found in task scope',404)
    if r['status'] not in ('draft','retracted'): raise Fault('irreversible sent draft cannot retract',409)
    c.execute("UPDATE drafts SET status='retracted' WHERE id=?",(inputs['draft_id'],))
    return {'draft_id':inputs['draft_id'],'status':'retracted'}

def send(c,inputs,ctx):
    raise Fault('external message adapter not configured; no message sent',422)


def spec(fn,inp,out,permissions,effects,compensation=None,irreversible=False,available=True):
    return dict(fn=fn,input_schema=inp,output_schema=out,permissions=permissions,side_effects=effects,
        environments=['local-demo','sandbox','test-local'] if available else [],compensation=compensation,irreversible=irreversible,available=available)

IMPLEMENTATIONS={
    'demo.eligibility.v1':spec(eligible,DATE_INPUT,ELIGIBLE_OUT,['business.read'],[]),
    'demo.create_draft.v1':spec(create_draft,DRAFT_INPUT,DRAFT,['business.read','draft.create'],['local draft creation'],'retract-draft'),
    'demo.verify.v1':spec(verify,VERIFY_INPUT,VERIFY_OUT,['business.read'],[]),
    'demo.retract.v1':spec(retract,RETRACT_INPUT,RETRACT_OUT,['draft.retract'],['local draft retraction']),
    'external.send.v1':spec(send,SEND_INPUT,SEND_OUT,['message.send'],['external message delivery'],irreversible=True,available=False),
}
