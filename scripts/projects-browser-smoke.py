"""Browser verification for new-project and non-destructive legacy generation."""
import sys
import os
import tempfile
import hashlib
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from fastapi.testclient import TestClient
from playwright.sync_api import sync_playwright
from adapters.http import create_app

with tempfile.TemporaryDirectory(prefix='sdh-project-browser-') as directory:
    base=Path(directory);sources=base/'sources';old=sources/'old-project';old.mkdir(parents=True)
    source=old/'billing.py';source.write_text('def amount():\n    return 123\n');original=source.read_bytes()
    app=create_app(base/'h.db');app.state.projects.projects_root=base/'new-projects';app.state.projects.source_root=sources
    with TestClient(app,base_url='http://127.0.0.1:8765') as client,sync_playwright() as p:
        executable=os.environ.get('SDH_BROWSER_EXECUTABLE')
        browser=p.chromium.launch(headless=True,**({'executable_path':executable} if executable else {}))
        page=browser.new_page(viewport={'width':1440,'height':1000});errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
        def serve(route):
            request=route.request;client.cookies.clear()
            response=client.request(request.method,request.url,headers=request.headers,content=request.post_data_buffer)
            headers=dict(response.headers)
            for key in ('content-length','content-encoding','transfer-encoding'):headers.pop(key,None)
            route.fulfill(status=response.status_code,headers=headers,body=response.content)
        page.route('http://127.0.0.1:8765/**',serve);page.goto('http://127.0.0.1:8765/')
        page.locator('#password').fill(app.state.auth.operator);page.locator('#login-form button').click();page.locator('#workspace').wait_for(state='visible')
        for mode,slug in [('new','browser-new-project'),('legacy','browser-modernized')]:
            page.locator('#project-mode').select_option(mode);page.locator('#project-slug').fill(slug)
            if mode=='legacy':page.locator('#project-source').fill('old-project')
            page.locator('#project-form button').click()
            page.locator('#project-state').filter(has_text='awaiting_confirmation').wait_for()
            page.get_by_role('button',name='人工确认本版项目规划').click()
            page.locator('#project-state').filter(has_text='approved').wait_for()
            page.get_by_role('button',name='生成新工程（不覆盖旧项目）').click()
            page.locator('#project-state').filter(has_text='generated').wait_for()
            target=(base/'new-projects'/slug) if mode=='new' else sources/slug
            assert (target/'.sdh/core/service.py').is_file()
            assert (target/'AGENTS.md').is_file()
            assert page.locator('#project-view svg .graph-node').count()>0
        page.locator('#reload').click()
        page.get_by_role('button',name='最近记录',exact=True).click()
        record=page.locator('#audit-records details').filter(has_text='查看项目规划').first
        record.locator('summary').click()
        page.get_by_role('button',name='查看项目规划',exact=False).first.wait_for()
        page.get_by_role('button',name='查看项目规划',exact=False).first.click()
        page.locator('#project-state').filter(has_text='generated').wait_for()
        assert source.read_bytes()==original
        assert not errors,errors
        browser.close();print('New + legacy project browser planning, protected confirmation, generation, tree/graph preview passed; original source unchanged; no JS errors')
