import hashlib
import secrets
import os
import time
from pathlib import Path
from core.security import HUMAN,MACHINE
from core.store import Fault

class Auth:
    def __init__(self,store):
        self.store=store
        self.directory=store.path.parent
        self.operator=os.environ.get('SDH_OPERATOR_PASSWORD') or self._secret('operator.key')
        self.machine=os.environ.get('SDH_MACHINE_TOKEN') or self._secret('machine.key')
        self.attempts={}
    def _secret(self,name):
        path=self.directory/name
        try:
            fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        except FileExistsError:
            return path.read_text().strip()
        with os.fdopen(fd,'w') as f:
            value=secrets.token_urlsafe(32); f.write(value+'\n')
        return value
    def login(self,password,client='local'):
        t=time.time(); recent=[x for x in self.attempts.get(client,[]) if t-x<60]
        if len(recent)>=5: raise Fault('login rate limited',429)
        recent.append(t); self.attempts[client]=recent
        if not secrets.compare_digest(password,self.operator): raise Fault('invalid operator credential',401)
        self.attempts.pop(client,None)
        token=secrets.token_urlsafe(32); csrf=secrets.token_urlsafe(24)
        with self.store.tx() as c:
            c.execute('DELETE FROM sessions WHERE expires<?',(t,))
            c.execute('INSERT INTO sessions VALUES(?,?,?)',(hashlib.sha256(token.encode()).hexdigest(),csrf,t+8*3600))
            self.store.audit(c,HUMAN.id,'session.login',{'expires_at':t+8*3600})
        return token,csrf
    def identify(self,request,write=False):
        authorization=request.headers.get('authorization','')
        if authorization:
            if secrets.compare_digest(authorization,'Bearer '+self.machine): return MACHINE
            raise Fault('invalid machine credential',401)
        token=request.cookies.get('sdh_session','')
        with self.store.connect() as c:
            r=c.execute('SELECT * FROM sessions WHERE token_hash=? AND expires>?',(hashlib.sha256(token.encode()).hexdigest(),time.time())).fetchone()
        if not r: raise Fault('operator login required',401)
        if write and not secrets.compare_digest(request.headers.get('x-csrf-token',''),r['csrf']): raise Fault('CSRF token missing/invalid',403)
        return HUMAN
    def csrf(self,request):
        self.identify(request)
        with self.store.connect() as c:
            return c.execute('SELECT csrf FROM sessions WHERE token_hash=?',(hashlib.sha256(request.cookies.get('sdh_session','').encode()).hexdigest(),)).fetchone()[0]
