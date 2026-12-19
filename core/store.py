"""SQLite authority and append-only, hash-linked audit trail."""
import json
import sqlite3
import hashlib
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)

def digest(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()

def now():
    return datetime.now(timezone.utc).isoformat()

class Fault(Exception):
    def __init__(self, message, status=400, details=None):
        super().__init__(message)
        self.status, self.details = status, details

class Store:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as c:
            c.executescript('''
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY,value INTEGER NOT NULL);
            INSERT OR IGNORE INTO meta VALUES('revision',0);
            CREATE TABLE IF NOT EXISTS nodes(id TEXT PRIMARY KEY,kind TEXT NOT NULL,parent_id TEXT REFERENCES nodes(id),path TEXT NOT NULL,depth INTEGER NOT NULL,name TEXT NOT NULL,version INTEGER NOT NULL,data TEXT NOT NULL);
            CREATE INDEX IF NOT EXISTS idx_nodes_parent ON nodes(parent_id,kind,id);
            CREATE INDEX IF NOT EXISTS idx_nodes_path ON nodes(path COLLATE BINARY);
            CREATE INDEX IF NOT EXISTS idx_nodes_name ON nodes(name);
            CREATE TABLE IF NOT EXISTS tags(node_id TEXT REFERENCES nodes(id),tag TEXT,PRIMARY KEY(node_id,tag));
            CREATE INDEX IF NOT EXISTS idx_tags_tag ON tags(tag,node_id);
            CREATE TABLE IF NOT EXISTS relations(id TEXT PRIMARY KEY,source TEXT REFERENCES nodes(id),target TEXT REFERENCES nodes(id),version INTEGER,data TEXT);
            CREATE INDEX IF NOT EXISTS idx_rel_source ON relations(source,id);
            CREATE INDEX IF NOT EXISTS idx_rel_target ON relations(target,id);
            CREATE TABLE IF NOT EXISTS tools(id TEXT PRIMARY KEY,node_id TEXT REFERENCES nodes(id),version INTEGER,data TEXT);
            CREATE TABLE IF NOT EXISTS mappings(tool_id TEXT REFERENCES tools(id),module_id TEXT REFERENCES nodes(id),PRIMARY KEY(tool_id,module_id));
            CREATE INDEX IF NOT EXISTS idx_maps_module ON mappings(module_id,tool_id);
            CREATE TABLE IF NOT EXISTS workflows(id TEXT PRIMARY KEY,fingerprint TEXT UNIQUE,version INTEGER,data TEXT);
            CREATE TABLE IF NOT EXISTS tasks(id TEXT PRIMARY KEY,version INTEGER,state TEXT,data TEXT);
            CREATE TABLE IF NOT EXISTS steps(task_id TEXT,step_key TEXT,input_hash TEXT,result TEXT,compensated INTEGER DEFAULT 0,PRIMARY KEY(task_id,step_key));
            CREATE TABLE IF NOT EXISTS audit(seq INTEGER PRIMARY KEY AUTOINCREMENT,at TEXT NOT NULL,actor TEXT NOT NULL,kind TEXT NOT NULL,task_id TEXT,payload TEXT NOT NULL,prev_hash TEXT NOT NULL,hash TEXT UNIQUE NOT NULL);
            CREATE INDEX IF NOT EXISTS idx_audit_task ON audit(task_id,seq);
            CREATE TABLE IF NOT EXISTS sessions(token_hash TEXT PRIMARY KEY,csrf TEXT,expires REAL);
            ''')
        self.path.chmod(0o600)

    def connect(self):
        c = sqlite3.connect(self.path, timeout=30)
        c.row_factory = sqlite3.Row
        c.execute('PRAGMA foreign_keys=ON')
        return c

    @contextmanager
    def tx(self):
        c = self.connect()
        try:
            c.execute('BEGIN IMMEDIATE')
            yield c
            c.commit()
        except BaseException:
            c.rollback()
            raise
        finally:
            c.close()

    @staticmethod
    def revision(c):
        return c.execute("SELECT value FROM meta WHERE key='revision'").fetchone()[0]

    @staticmethod
    def audit(c, actor, kind, payload, task_id=None):
        # Never accept arbitrary credential-bearing dictionaries as audit metadata.
        def redact(v):
            if isinstance(v, dict):
                return {k: '[REDACTED]' if any(w in k.lower() for w in ('password','secret','token','credential','api_key')) else redact(x) for k,x in v.items()}
            if isinstance(v, list): return [redact(x) for x in v]
            return v
        payload = redact(payload)
        previous = c.execute('SELECT hash FROM audit ORDER BY seq DESC LIMIT 1').fetchone()
        prev = previous[0] if previous else '0'*64
        record = dict(at=now(),actor=actor,kind=kind,task_id=task_id,payload=payload,prev_hash=prev)
        h = digest(record)
        c.execute('INSERT INTO audit(at,actor,kind,task_id,payload,prev_hash,hash) VALUES(?,?,?,?,?,?,?)',
                  (record['at'],actor,kind,task_id,canonical(payload),prev,h))
        return h

    def trail(self, hash_value=None, task_id=None, after=0, limit=100):
        limit = max(1,min(limit,300))
        with self.connect() as c:
            if hash_value:
                row = c.execute('SELECT * FROM audit WHERE hash=?',(hash_value,)).fetchone()
                if not row: raise Fault('hash not found',404)
                task_id = row['task_id']
                after = max(0,row['seq']-10) if not task_id else 0
            if after<0 and not task_id and not hash_value:
                rows=c.execute('SELECT * FROM audit ORDER BY seq DESC LIMIT ?',(limit,)).fetchall()[::-1]
                return [dict(r)|{'payload':json.loads(r['payload'])} for r in rows]
            rows = c.execute('SELECT * FROM audit WHERE seq>? AND (? IS NULL OR task_id=?) ORDER BY seq LIMIT ?',
                             (after,task_id,task_id,limit)).fetchall()
            return [dict(r) | {'payload':json.loads(r['payload'])} for r in rows]

    def verify_chain(self):
        prev='0'*64; count=0
        with self.connect() as c:
            for r in c.execute('SELECT * FROM audit ORDER BY seq'):
                record={k:r[k] for k in ('at','actor','kind','task_id','prev_hash')}
                record['payload']=json.loads(r['payload'])
                if r['prev_hash'] != prev or digest(record) != r['hash']:
                    return {'ok':False,'broken_seq':r['seq']}
                prev=r['hash']; count+=1
        return {'ok':True,'records':count,'head':prev,'limitation':'no external trust anchor; same-identity rewrite not prevented'}
