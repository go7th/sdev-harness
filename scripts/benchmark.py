"""Measure actual indexed queries on bounded sample and synthetic datasets."""
import sys
import time
import statistics
import json
import tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from core.service import Harness
from core.contracts import Node
from core.security import HUMAN

def measure(fn,runs=60):
    values=[]
    for _ in range(runs):
        start=time.perf_counter();fn();values.append((time.perf_counter()-start)*1000)
    return {'runs':runs,'median_ms':round(statistics.median(values),3),'p95_ms':round(sorted(values)[int(runs*.95)-1],3)}

with tempfile.TemporaryDirectory(prefix='sdh-benchmark-') as directory:
    h=Harness(Path(directory)/'benchmark.sqlite3')
    report={'environment':{'python':sys.version.split()[0],'sqlite':__import__('sqlite3').sqlite_version},'method':'wall-clock warm local SQLite, 60 runs; not an optimality claim'}
    report['sample']={'nodes':len(h.factory.export(HUMAN)['nodes']),
        'id_lookup':measure(lambda:h.factory.inspect('billing',HUMAN)),
        'subtree_page':measure(lambda:h.factory.query(HUMAN,prefix='/project/finance/',limit=50)),
        'adjacency':measure(lambda:h.factory.relations(HUMAN,'billing'))}
    snapshot=h.factory.export(HUMAN)
    for i in range(10000):
        parent='synthetic-'+str((i-1)//8) if i else None
        snapshot['nodes'].append(Node(id='synthetic-'+str(i),name='Synthetic '+str(i),parent_id=parent,tags=['synthetic']).model_dump())
    start=time.perf_counter();h.factory.import_snapshot(snapshot,snapshot['revision'],HUMAN)
    report['synthetic']={'nodes':len(snapshot['nodes']),'import_seconds':round(time.perf_counter()-start,3),
        'id_lookup':measure(lambda:h.factory.inspect('synthetic-9999',HUMAN)),
        'subtree_first_page':measure(lambda:h.factory.query(HUMAN,prefix='/synthetic-0/',limit=50)),
        'direct_children':measure(lambda:h.factory.query(HUMAN,parent_id='synthetic-0',limit=50)),
        'tag_page':measure(lambda:h.factory.query(HUMAN,tag='synthetic',limit=50))}
    with h.store.connect() as c:
        report['query_plans']={
            'prefix':[r['detail'] for r in c.execute("EXPLAIN QUERY PLAN SELECT id FROM nodes WHERE path>=? AND path<? ORDER BY path LIMIT 50",('/synthetic-0/','/synthetic-00'))],
            'parent':[r['detail'] for r in c.execute("EXPLAIN QUERY PLAN SELECT id FROM nodes WHERE parent_id=? AND kind=?",('synthetic-0','input'))],
            'adjacency':[r['detail'] for r in c.execute("EXPLAIN QUERY PLAN SELECT id FROM relations WHERE source=? OR target=?",('billing','billing'))]}
    output=Path(sys.argv[1]) if len(sys.argv)>1 else None
    if output:output.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps(report,ensure_ascii=False,indent=2))
