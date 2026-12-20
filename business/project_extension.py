"""Data-driven generated-project extension; planned capabilities are unavailable."""
import json
from core.store import ROOT,Fault,digest
from business.tools.registry import IMPLEMENTATIONS,spec

class ProjectExtension:
    target_environment='local-demo';side_effects=[];irreversible=[];test_tables=[]
    compensation_description='规划的原子实现尚未开放执行'
    def __init__(self):
        self.blueprint=json.loads((ROOT/'project-blueprint.json').read_text());self.id='generated-project'
        self.root_id=next(n['id'] for n in self.blueprint['nodes'] if n['parent_id'] is None)
        self.entry_modules=[self.root_id]
    def initialize_storage(self,store):
        def unavailable(c,inputs,ctx):raise Fault('capability not implemented or independently verified',422)
        for t in json.loads((ROOT/'business/tools/contracts.json').read_text()):
            IMPLEMENTATIONS[t['implementation']]=spec(unavailable,t['input_schema'],t['output_schema'],['business.read'],[],available=False)
    def package(self):
        def load(p):return json.loads((ROOT/'business'/p).read_text())
        return {'revision':0,'nodes':load('modules/nodes.json'),'relations':load('relations/relations.json'),'tools':load('tools/contracts.json'),'workflows':[]}
    def seed_data(self,c):return digest({'project':self.blueprint['slug']})
    def parameters(self,p):return p
    def validate_understanding(self,u):return None
    def required_capabilities(self,t):return {a['id'] for a in self.blueprint['atomic_modules']}
    def validate_plan(self,w,t):raise Fault('planned atomic implementations are not available yet',422)
    def verify(self,c,t):raise Fault('no business verifier registered',422)
    def has_effects(self,c,t):return False
    def verified_scope(self,t):return {'parameters':t['params']}
