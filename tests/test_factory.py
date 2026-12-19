import copy
import pytest
from core.store import Fault
from core.security import HUMAN,MACHINE,Principal
from core.contracts import Node


def apply(h,ops):
    with h.store.connect() as c: rev=h.store.revision(c)
    return h.factory.apply(ops,rev,HUMAN)

def add(id,parent=None,kind='input'):
    return {'op':'add','entity':'node','id':id,'value':{'name':id,'parent_id':parent,'kind':kind}}

def test_tree_crud_move_ids_and_prefix_boundary(h):
    apply(h,[add('a'),add('b','a'),add('b2','a'),add('leaf','b')])
    b=h.factory.inspect('b',HUMAN)
    results=h.factory.query(HUMAN,prefix=b['path'])['items']
    assert {n['id'] for n in results}=={'b','leaf'}
    apply(h,[{'op':'move','entity':'node','id':'b','expected_version':1,'value':{'parent_id':'project'}}])
    moved=h.factory.inspect('leaf',HUMAN)
    assert moved['id']=='leaf' and moved['path']=='/project/b/leaf/'
    assert [n['id'] for n in h.factory.ancestors('leaf',HUMAN)]==['project','b']
    apply(h,[{'op':'update','entity':'node','id':'leaf','expected_version':1,'value':{'name':'renamed','tags':['special']}}])
    assert h.factory.query(HUMAN,q='renamed')['items'][0]['id']=='leaf'
    assert h.factory.query(HUMAN,tag='special')['items'][0]['version']==2
    apply(h,[{'op':'delete','entity':'node','id':'leaf','expected_version':2}])
    with pytest.raises(Fault): h.factory.inspect('leaf',HUMAN)
    assert h.store.verify_chain()['ok']

def test_cycle_references_schema_and_transaction_rollback(h):
    apply(h,[add('a'),add('b','a')])
    for dest in ('a','b'):
        with pytest.raises(Fault,match='cycle'): apply(h,[{'op':'move','entity':'node','id':'a','expected_version':1,'value':{'parent_id':dest}}])
    with pytest.raises(Fault,match='referenced') as e: apply(h,[{'op':'delete','entity':'node','id':'billing','expected_version':1}])
    assert any(r['type']=='relation' for r in e.value.details)
    with pytest.raises(Exception): apply(h,[add('must-rollback'),{'op':'add','entity':'node','id':'bad','value':{'name':'','parent_id':'missing'}}])
    with pytest.raises(Fault): h.factory.inspect('must-rollback',HUMAN)
    with pytest.raises(Fault): apply(h,[{'op':'move','entity':'node','id':'billing','expected_version':1,'value':{'parent_id':'tools-root'}}])

def test_graph_cycle_is_allowed_and_unlink_preserves_tree(h):
    before=h.factory.inspect('disputes',HUMAN)['path']
    apply(h,[{'op':'link','entity':'relation','id':'back','value':{'source':'disputes','target':'billing','kind':'depends'}}])
    assert {'back','billing-disputes'}<={r['id'] for r in h.factory.relations(HUMAN,'disputes')}
    apply(h,[{'op':'unlink','entity':'relation','id':'back','expected_version':1}])
    assert before==h.factory.inspect('disputes',HUMAN)['path']

def test_conflicts_permissions_and_archive(h):
    apply(h,[add('a')])
    with pytest.raises(Fault,match='version conflict'): apply(h,[{'op':'update','entity':'node','id':'a','expected_version':99,'value':{'name':'x'}}])
    with pytest.raises(Fault,match='revision conflict'): h.factory.apply([add('x')],0,HUMAN)
    with pytest.raises(Fault) as e: h.factory.apply([add('x')],2,MACHINE)
    assert e.value.status==403
    scoped=Principal('limited','human',HUMAN.permissions,frozenset({'billing'}))
    with pytest.raises(Fault): h.factory.inspect('disputes',scoped)
    assert {n['id'] for n in h.factory.query(scoped,q='账单')['items']}=={'billing'}
    apply(h,[{'op':'archive','entity':'node','id':'a','expected_version':1}])
    assert h.factory.inspect('a',HUMAN)['archived']

def test_tool_factory_and_implementation_boundary(h):
    tool=copy.deepcopy(next(t for t in h.factory.tools(HUMAN) if t['id']=='eligibility'))
    tool.pop('id');tool.pop('version')
    apply(h,[{'op':'add','entity':'tool','id':'other-eligibility','value':tool}])
    tool['node_id']='tool-actions';tool['purpose']='test moved output membership'
    apply(h,[{'op':'update','entity':'tool','id':'other-eligibility','expected_version':1,'value':tool}])
    assert next(t for t in h.factory.tools(HUMAN) if t['id']=='other-eligibility')['version']==2
    with pytest.raises(Fault,match='contract mismatch'):
        apply(h,[{'op':'update','entity':'tool','id':'other-eligibility','expected_version':2,'value':{'permissions':[]}}])
    with pytest.raises(Fault,match='allowlist'):
        apply(h,[{'op':'update','entity':'tool','id':'other-eligibility','expected_version':2,'value':{'implementation':'os.system'}}])
    apply(h,[{'op':'delete','entity':'tool','id':'other-eligibility','expected_version':2}])
    assert not any(t['id']=='other-eligibility' for t in h.factory.tools(HUMAN))

def test_deep_tree_iterative_import_traversal_and_budget(h):
    snapshot=h.factory.export(HUMAN)
    previous=None
    for i in range(1300):
        id='deep-'+str(i)
        snapshot['nodes'].append(Node(id=id,name=id,parent_id=previous).model_dump());previous=id
    h.factory.import_snapshot(snapshot,snapshot['revision'],HUMAN)
    n=h.factory.inspect(previous,HUMAN)
    assert n['depth']==1299
    assert len(h.factory.ancestors(previous,HUMAN,limit=2000))==1299
    q=h.factory.query(HUMAN,prefix='/deep-0/',depth=10,limit=30)
    assert len(q['items'])==11
    q=h.factory.query(HUMAN,prefix='/deep-0/',limit=20,offset=20)
    assert len(q['items'])==20 and q['next_offset']==40
    with pytest.raises(Fault,match='budget'): h.factory.query(HUMAN,prefix='/deep-0/',limit=100,offset=100,budget=150)
    with pytest.raises(Fault): h.factory.query(HUMAN,prefix='/deep-0')

def test_import_rejects_cycle_and_export_schema(h):
    s=h.factory.export(HUMAN); before=s['revision']
    s['nodes'] += [Node(id='cycle1',name='one',parent_id='cycle2').model_dump(),Node(id='cycle2',name='two',parent_id='cycle1').model_dump()]
    with pytest.raises(Fault,match='cyclic'): h.factory.import_snapshot(s,before,HUMAN)
    assert h.factory.export(HUMAN)['revision']==before
