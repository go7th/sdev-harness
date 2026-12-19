import pytest
from core.service import Harness
from core.security import HUMAN,MACHINE

@pytest.fixture
def h(tmp_path): return Harness(tmp_path/'harness.sqlite3')

def create(h,params=None): return h.create('按指定日期识别逾期客户，生成催款草稿',params or {'date':'2026-12-20'},MACHINE)
def assembled(h,params=None):
    t=create(h,params); assert t['state']=='awaiting_judgment',t
    t=h.confirm_judgment(t['id'],t['version'],'draft-only',None,HUMAN)
    assert t['state']=='awaiting_test',t
    return t

def ready(h,params=None,mode='sandbox',plan_change=None):
    t=assembled(h,params)
    if plan_change:
        p=t['plan'];plan_change(p)
        t=h.revise(t['id'],t['version'],HUMAN,plan=p)
    t=h.choose_test(t['id'],t['version'],mode,None,HUMAN)
    assert t['state']=='awaiting_final',t
    return h.confirm_final(t['id'],t['version'],h.summary(t['id'],HUMAN)['binding'],HUMAN)
