"""Official MCP Python SDK 1.26.0 FastMCP stdio adapter; machine identity only."""
from mcp.server.fastmcp import FastMCP
from core.service import Harness
from core.security import MACHINE
from core.store import Fault

def build_server(path=None):
    h=Harness(path); mcp=FastMCP('Software Development Harness')
    def safe(fn):
        try: return fn()
        except Fault as e: return {'error':str(e),'details':e.details,'waiting_for_human':e.status in (403,409)}
    @mcp.tool()
    def modules_list(parent_id:str|None=None,kind:str='input',prefix:str|None=None,limit:int=50) -> dict:
        """Inspect input/output module summaries. Does not load the whole tree."""
        return safe(lambda:h.factory.query(MACHINE,parent_id=parent_id,kind=kind,prefix=prefix,limit=limit,mode='business'))
    @mcp.tool()
    def modules_inspect(id:str) -> dict:
        """Read controlled business documentation, not source code."""
        return safe(lambda:h.factory.inspect(id,MACHINE))
    @mcp.tool()
    def capabilities_list() -> dict:
        """Discover registry contracts. Atomic actions are not directly executable outside approval gates."""
        return {'tools':h.factory.tools(MACHINE),'workflows':h.registry.list(MACHINE)}
    @mcp.tool()
    def task_create(request:str,date:str,customer_ids:list[str]|None=None) -> dict:
        """Understand a request and return protected human judgment confirmation entry."""
        return safe(lambda:h.create(request,{'date':date,'customer_ids':customer_ids or []},MACHINE))
    @mcp.tool()
    def task_get(id:str) -> dict:
        """Read task status and confirmation URL."""
        return safe(lambda:h.get(id,MACHINE))
    @mcp.tool()
    def task_execute(id:str) -> dict:
        """Execute/resume only a human-approved unchanged plan. Never auto-approve."""
        return safe(lambda:h.execute(id,MACHINE))
    @mcp.tool()
    def workflow_run(id:str,date:str,customer_ids:list[str]|None=None) -> dict:
        """Reuse a registry workflow via a NEW gated task, never bypass human approval."""
        return safe(lambda:h.create('复用已沉淀的催款草稿流程',{'date':date,'customer_ids':customer_ids or []},MACHINE,id))
    @mcp.tool()
    def audit_lookup(hash:str) -> dict:
        """Trace a recorded hash through business understanding, plan, approval and execution."""
        return safe(lambda:{'records':h.store.trail(hash),'integrity':h.store.verify_chain()})
    @mcp.tool()
    def project_plan(request:str,name:str,slug:str,mode:str='new',source_name:str|None=None) -> dict:
        """Propose a new project or read-only legacy modernization; always requires protected human confirmation."""
        from core.projects import Projects
        return safe(lambda:Projects(h).create(request,name,slug,mode,source_name,MACHINE))
    @mcp.tool()
    def project_inspect(id:str) -> dict:
        """Inspect confirmed or proposed business tree, graph and atomic contracts."""
        from core.projects import Projects
        return safe(lambda:Projects(h).get(id,MACHINE))
    @mcp.tool()
    def project_generate(id:str) -> dict:
        """Generate only from an unchanged human-approved project plan; never overwrite a source or existing target."""
        from core.projects import Projects
        return safe(lambda:Projects(h).generate(id,MACHINE))
    return mcp

def run(path=None): build_server(path).run(transport='stdio')

if __name__=='__main__':
    import os
    run(os.environ.get('SDH_DB'))
