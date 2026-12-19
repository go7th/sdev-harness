"""Maintainer-only seed/schema generation, not exposed to business/model operations."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import json
from core.contracts import Node,Documentation,Tool,Relation,Snapshot,Workflow,Understanding,Proposal,Capture
from business.tools.registry import IMPLEMENTATIONS
ROOT=Path(__file__).resolve().parents[1]
def write(p,v):
    (ROOT/p).write_text(json.dumps(v,ensure_ascii=False,indent=2)+'\n')

def node(id,name,parent=None,summary='',kind='input',rules=None,technical=''):
    d=Documentation(responsibility=summary,boundary='本模块通过稳定 ID 与其他模块关联',children_summary='按需展开直接子节点',expand_when='当前摘要不足以解释规则或定位工具',purpose=summary,
        terms={'逾期':'到期日早于判断日且余额大于零','争议':'账单待人工核对，禁止自动催款'},inputs={'date':'ISO 日期','customer_ids':'客户范围，空表示本地全部'},outputs={'result':'规则判断或工具结果'},
        preconditions=['使用本地演示数据','日期有效，金额以整数分表示'],rules=rules or [],invariants=['业务规则由原子工具重检'],transitions=['待判断 → 可催款/争议排除 → 草稿'],
        process=['读取摘要','展开规则及关联模块','原子工具执行并验证'],technical=technical or '通过受控 demo 适配器访问 SQLite；不提供任意 SQL。',implementation_ref='demo.v1',
        examples={'normal':'2026-12-20 判断到期日 2026-12-01 的未结账单','boundary':'到期日等于判断日不逾期','exception':'争议账单排除'})
    return Node(id=id,name=name,parent_id=parent,summary=summary,kind=kind,documentation=d,tags=['demo',kind]).model_dump()

nodes=[node('project','本地经营项目',summary='催款业务边界与跨模块规则'),node('finance','财务域','project','账单、逾期判断与催款编排'),
node('customers','客户','project','客户范围和客户标识'),node('billing','账单','finance','未清偿余额与到期日规则',rules=['到期日 < 判断日期','余额（整数分） > 0']),
node('disputes','争议处理','project','争议账单排除自动催款',rules=['争议中的账单不得进入自动催款']),node('messaging','消息域','project','草稿与发送相互独立'),
node('drafts','消息草稿','messaging','每任务每客户只生成一份草稿',rules=['相同任务重试不得重复创建','创建草稿不等于发送消息']),
node('tools-root','工具目录',summary='独立组织工具分类，通过 ID 关联业务',kind='output'),
node('tool-analysis','业务判断','tools-root',kind='output'),node('tool-actions','完整业务动作','tools-root',kind='output')]
rels=[Relation(id='billing-customers',source='billing',target='customers',kind='data',description='账单归属客户').model_dump(),
Relation(id='billing-disputes',source='billing',target='disputes',kind='depends',description='催款资格必须检查争议').model_dump(),
Relation(id='billing-drafts',source='billing',target='drafts',kind='calls',description='通过资格判断后生成草稿').model_dump(),
Relation(id='drafts-customers',source='drafts',target='customers',kind='data',description='草稿按客户聚合').model_dump()]
meta=[('eligibility','判断催款资格','demo.eligibility.v1',['billing','disputes','customers'],'tool-analysis'),
('create-draft','创建催款草稿','demo.create_draft.v1',['drafts'],'tool-actions'),
('verify-drafts','验证催款草稿','demo.verify.v1',['billing','drafts'],'tool-analysis'),
('retract-draft','撤销本任务草稿','demo.retract.v1',['drafts'],'tool-actions'),
('send-message','发送已确认草稿（未接入）','external.send.v1',['messaging'],'tool-actions')]
tools=[]
for id,name,impl,mids,nid in meta:
    s={k:v for k,v in IMPLEMENTATIONS[impl].items() if k!='fn'}
    tools.append(Tool(id=id,name=name,node_id=nid,module_ids=mids,purpose=name,preconditions=['输入有效','当前业务规则重检通过'],postconditions=['输出符合契约且业务一致'],idempotency='task_id + step key + input digest; draft additionally unique(task,customer)',retry=1,timeout_seconds=5,concurrency='SQLite immediate transaction + invoice versions',errors=['validation','permission','conflict','timeout','business invariant'],implementation=impl,**s).model_dump())
write(Path('business/modules/nodes.json'),nodes)
write(Path('business/relations/relations.json'),rels)
write(Path('business/tools/contracts.json'),tools)
write(Path('business/workflows/catalog.json'),[])
write(Path('business/fixtures/data.json'),{'customers':[{'id':'c1','name':'示例客户甲'},{'id':'c2','name':'示例客户乙'},{'id':'c3','name':'示例客户丙'}],
'invoices':[{'id':'i1','customer_id':'c1','due_date':'2026-12-01','balance_cents':120050,'disputed':0,'version':1},
{'id':'i2','customer_id':'c1','due_date':'2026-12-05','balance_cents':99999,'disputed':1,'version':1},
{'id':'i3','customer_id':'c2','due_date':'2026-12-20','balance_cents':50000,'disputed':0,'version':1},
{'id':'i4','customer_id':'c2','due_date':'2026-12-02','balance_cents':0,'disputed':0,'version':1},
{'id':'i5','customer_id':'c3','due_date':'2026-11-01','balance_cents':20000,'disputed':0,'version':1}]})
for cls in [Snapshot,Node,Tool,Relation,Workflow,Understanding,Proposal,Capture]: write(Path('schemas')/(cls.__name__.lower()+'.schema.json'),cls.model_json_schema())
