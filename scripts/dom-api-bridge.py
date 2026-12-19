"""JSON-lines transport for DOM smoke tests; actual FastAPI application, no socket."""
import sys
import json
import tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from fastapi.testclient import TestClient
from adapters.http import create_app
with tempfile.TemporaryDirectory(prefix='sdh-dom-') as directory:
    app=create_app(Path(directory)/'dom.sqlite3')
    with TestClient(app,base_url='http://127.0.0.1:8765') as client:
        print(json.dumps({'ready':True,'password':app.state.auth.operator}),flush=True)
        for line in sys.stdin:
            item=json.loads(line)
            headers=item.get('headers',{})
            method=item.get('method','GET')
            if method!='GET':headers['Origin']='http://127.0.0.1:8765'
            response=client.request(method,item['path'],headers=headers,content=item.get('body'))
            try:data=response.json()
            except Exception:data={'text':response.text}
            print(json.dumps({'id':item['id'],'status':response.status_code,'data':data}),flush=True)
