"""Closed contracts: model proposals are data, never executable code."""
from typing import Annotated, Literal, Any
from pydantic import BaseModel, ConfigDict, Field, model_validator

ID = Annotated[str, Field(pattern=r'^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,79}$')]

class Contract(BaseModel):
    model_config = ConfigDict(extra='forbid')

class Documentation(Contract):
    responsibility: str = ''
    boundary: str = ''
    children_summary: str = ''
    expand_when: str = ''
    purpose: str = ''
    terms: dict[str, str] = Field(default_factory=dict)
    inputs: dict = Field(default_factory=dict)
    outputs: dict = Field(default_factory=dict)
    preconditions: list[str] = Field(default_factory=list)
    rules: list[str] = Field(default_factory=list)
    invariants: list[str] = Field(default_factory=list)
    transitions: list[str] = Field(default_factory=list)
    process: list[str] = Field(default_factory=list)
    technical: str = ''
    implementation_ref: str = ''
    implementation_version: str = '1'
    documented_implementation_version: str = '1'
    examples: dict = Field(default_factory=dict)

class Node(Contract):
    id: ID
    kind: Literal['input', 'output'] = 'input'
    name: str = Field(min_length=1, max_length=200)
    parent_id: ID | None = None
    summary: str = Field(default='', max_length=4000)
    version: int = Field(default=1, ge=1)
    tags: list[str] = Field(default_factory=list, max_length=50)
    archived: bool = False
    documentation: Documentation = Field(default_factory=Documentation)

class Relation(Contract):
    id: ID
    source: ID
    target: ID
    kind: Literal['depends', 'calls', 'data', 'maps']
    description: str = ''
    version: int = Field(default=1, ge=1)

class Tool(Contract):
    id: ID
    name: str
    version: int = Field(default=1, ge=1)
    node_id: ID
    module_ids: list[ID]
    purpose: str
    input_schema: dict
    output_schema: dict
    preconditions: list[str]
    postconditions: list[str]
    permissions: list[str]
    side_effects: list[str]
    idempotency: str
    retry: int = Field(default=0, ge=0, le=3)
    timeout_seconds: float = Field(default=5, gt=0, le=30)
    concurrency: str
    errors: list[str]
    compensation: str | None = None
    irreversible: bool = False
    implementation: str
    environments: list[Literal['local-demo', 'sandbox', 'test-local']]
    available: bool = True
    archived: bool = False

class Step(Contract):
    id: ID
    tool_id: ID
    tool_version: int = Field(ge=1)
    depends_on: list[ID] = Field(default_factory=list)
    inputs: dict = Field(default_factory=dict)
    when: dict | None = None
    foreach: str | None = None
    max_items: int = Field(default=100, ge=1, le=1000)
    page_size: int = Field(default=25, ge=1, le=100)
    retries: int = Field(default=0, ge=0, le=3)
    timeout_seconds: float = Field(default=5, gt=0, le=30)
    compensation: str | None = None
    compensation_version: int | None = Field(default=None, ge=1)
    approval: bool = False
    assertions: list[dict] = Field(default_factory=list)

class Workflow(Contract):
    id: ID
    name: str
    version: int = Field(default=1, ge=1)
    module_ids: list[ID]
    steps: list[Step] = Field(min_length=1, max_length=100)
    rules: dict[str, int]
    applicability: str
    permissions: list[str]
    assertions: list[dict] = Field(default_factory=list)
    status: Literal['candidate', 'enabled', 'deprecated'] = 'candidate'
    verified_scope: list[dict] = Field(default_factory=list)
    @model_validator(mode='after')
    def dag(self):
        seen = set()
        for s in self.steps:
            if s.id in seen or not set(s.depends_on) <= seen:
                raise ValueError('steps must be unique and topologically ordered; no recursion')
            seen.add(s.id)
        return self

class Candidate(Contract):
    id: ID
    judgment: str
    expected: str
    acceptance: list[str]

class Understanding(Contract):
    explanation: str
    module_ids: list[ID]
    relation_ids: list[ID]
    rules: dict[str, int]
    assumptions: list[str]
    ambiguities: list[str]
    candidates: list[Candidate] = Field(min_length=1, max_length=5)
    warnings: list[str] = Field(default_factory=list)

class Operation(Contract):
    op: Literal['add', 'update', 'move', 'delete', 'archive', 'link', 'unlink']
    entity: Literal['node', 'tool', 'relation']
    id: ID
    value: dict = Field(default_factory=dict)
    expected_version: int | None = None

class Proposal(Contract):
    base_revision: int
    explanation: str
    impacts: list[str]
    operations: list[Operation] = Field(min_length=1, max_length=50)

class Capture(Contract):
    name: str
    applicability: str
    parameterized: list[Literal['date', 'customer_ids']]
    limitations: list[str]

class Snapshot(Contract):
    schema_version: Literal['1'] = '1'
    revision: int
    nodes: list[Node] = Field(max_length=100000)
    tools: list[Tool] = Field(max_length=10000)
    relations: list[Relation] = Field(max_length=100000)
    workflows: list[Workflow] = Field(default_factory=list, max_length=10000)

class AtomicModule(Contract):
    id: ID
    name: str = Field(min_length=1,max_length=200)
    module_id: ID
    purpose: str = Field(min_length=1,max_length=2000)
    input_schema: dict = Field(default_factory=lambda:{'type':'object'})
    output_schema: dict = Field(default_factory=lambda:{'type':'object'})
    rules: list[str] = Field(default_factory=list,max_length=30)
    source_refs: list[str] = Field(default_factory=list,max_length=30)

class ProjectBlueprint(Contract):
    name: str = Field(min_length=1,max_length=200)
    slug: Annotated[str,Field(pattern=r'^[a-z][a-z0-9-]{1,59}$')]
    mode: Literal['new','legacy'] = 'new'
    stack: Literal['python-fastapi'] = 'python-fastapi'
    summary: str = Field(min_length=1,max_length=4000)
    nodes: list[Node] = Field(min_length=1,max_length=200)
    relations: list[Relation] = Field(default_factory=list,max_length=400)
    atomic_modules: list[AtomicModule] = Field(min_length=1,max_length=200)
    assumptions: list[str] = Field(default_factory=list,max_length=30)
    acceptance: list[str] = Field(min_length=1,max_length=30)
    @model_validator(mode='after')
    def structure(self):
        ids={n.id for n in self.nodes}
        if len(ids)!=len(self.nodes) or any(n.kind!='input' for n in self.nodes): raise ValueError('unique input business nodes required')
        by_id={n.id:n for n in self.nodes}
        roots=[n for n in self.nodes if n.parent_id is None]
        if len(roots)!=1: raise ValueError('one project root required')
        children={};queue=[roots[0].id];seen=set()
        for n in self.nodes:
            if n.parent_id:
                if n.parent_id not in ids: raise ValueError('parent missing')
                children.setdefault(n.parent_id,[]).append(n.id)
        while queue:
            current=queue.pop()
            if current in seen: raise ValueError('ownership cycle')
            seen.add(current);queue.extend(children.get(current,[]))
        if seen!=ids: raise ValueError('unreachable business nodes')
        if len({r.id for r in self.relations})!=len(self.relations): raise ValueError('duplicate relation id')
        if any(r.source not in ids or r.target not in ids or r.kind=='maps' for r in self.relations): raise ValueError('invalid business relation')
        if len({a.id for a in self.atomic_modules})!=len(self.atomic_modules): raise ValueError('duplicate atomic id')
        if any(a.module_id not in ids for a in self.atomic_modules): raise ValueError('atomic module mapping missing')
        return self

class GeneratedFile(Contract):
    path: str = Field(min_length=1,max_length=160)
    content: str = Field(max_length=30000)

class ProjectCode(Contract):
    files: list[GeneratedFile] = Field(default_factory=list,max_length=40)
    notes: list[str] = Field(default_factory=list,max_length=30)
