"""Exercise real JS against FastAPI via Playwright routing (no listening socket).

This also runs in environments that forbid binding loopback ports. No fixture
logs/animations replace the API: each browser request is served by TestClient.
"""
import sys
import os
import tempfile
import json
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from fastapi.testclient import TestClient
from playwright.sync_api import sync_playwright
from adapters.http import create_app
from core.store import ROOT

with tempfile.TemporaryDirectory(prefix='sdh-browser-') as directory:
    app=create_app(Path(directory)/'browser.sqlite3')
    with TestClient(app,base_url='http://127.0.0.1:8765') as client, sync_playwright() as p:
        executable=os.environ.get('SDH_BROWSER_EXECUTABLE')
        browser=p.chromium.launch(headless=True,**({'executable_path':executable} if executable else {}))
        page=browser.new_page(viewport={'width':1440,'height':1100},device_scale_factor=1)
        errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
        def serve(route):
            req=route.request
            # Do not let TestClient's cookie jar impersonate a human before browser login.
            client.cookies.clear()
            response=client.request(req.method,req.url,headers=req.headers,content=req.post_data_buffer)
            headers=dict(response.headers)
            for key in ('content-length','content-encoding','transfer-encoding'):headers.pop(key,None)
            route.fulfill(status=response.status_code,headers=headers,body=response.content)
        page.route('http://127.0.0.1:8765/**',serve)
        page.goto('http://127.0.0.1:8765/')
        page.locator('#password').fill(app.state.auth.operator)
        page.locator('#login-form button').click()
        page.locator('#workspace').wait_for(state='visible')
        page.locator('[data-id="project"] > .tree-row .toggle').click()
        page.locator('[data-id="finance"] > .tree-row .toggle').click()
        page.locator('[data-id="billing"] > .tree-row .node-name').click()
        page.locator('#detail .detail-title').filter(has_text='账单').wait_for()
        assert page.locator('#detail').inner_text().find('到期日 < 判断日期')>=0
        page.locator('#graph-text').fill('关联 disputes drafts depends')
        page.locator('#proposal-form button').click()
        page.locator('#proposal').wait_for(state='visible')
        page.locator('#proposal-apply').click()
        page.locator('#proposal').wait_for(state='hidden')
        assert any(r['source']=='disputes' and r['target']=='drafts' for r in app.state.harness.factory.relations(__import__('core.security',fromlist=['HUMAN']).HUMAN))
        page.locator('#task-form button').click()
        page.get_by_role('button',name='确认判断，开始组装').wait_for()
        page.get_by_role('button',name='确认判断，开始组装').click()
        page.get_by_role('button',name='创建隔离沙箱测试').wait_for()
        page.get_by_role('button',name='创建隔离沙箱测试').click()
        page.get_by_role('button',name='人工最终确认此计划').wait_for()
        page.get_by_role('button',name='人工最终确认此计划').click()
        page.get_by_role('button',name='执行已确认计划 →').wait_for()
        page.get_by_role('button',name='执行已确认计划 →').click()
        page.locator('#task-state').filter(has_text='验证成功').wait_for()
        assert page.locator('#drafts').inner_text().find('c1')>=0
        page.get_by_role('button',name='查看此任务 Hash 调用链').click()
        page.locator('#audit-records').get_by_text('human.final',exact=True).wait_for()
        page.locator('#hash-query').fill(app.state.harness.tasks(__import__('core.security',fromlist=['HUMAN']).HUMAN)[0]['last_hash'])
        page.locator('#hash-form button').click()
        page.locator('#chain-detail').filter(has_text='通过').wait_for()
        artifact=ROOT/'artifacts';artifact.mkdir(exist_ok=True)
        page.screenshot(path=str(artifact/'console-desktop.png'),full_page=True)
        page.set_viewport_size({'width':390,'height':844})
        page.screenshot(path=str(artifact/'console-mobile.png'),full_page=True)
        assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth+1')
        assert not errors,errors
        print(json.dumps({'ok':True,'checks':['login','lazy tree','controlled documentation','graph proposal and apply','human judgment','isolated test','final approval','execution verification','draft results','hash lookup','mobile width'],'js_errors':errors,'transport':'Playwright route → real FastAPI TestClient (loopback binding forbidden in sandbox)'},ensure_ascii=False))
        browser.close()
