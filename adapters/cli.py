import argparse
import json
import os
import sys
from pathlib import Path
from core.store import ROOT,Fault
from core.service import Harness
from core.security import MACHINE

def main(argv=None):
    p=argparse.ArgumentParser(prog='sdh',description='Software Development Harness')
    p.add_argument('--db',default=os.environ.get('SDH_DB',str(ROOT/'runtime/harness.sqlite3')))
    sub=p.add_subparsers(dest='command',required=True)
    serve=sub.add_parser('serve'); serve.add_argument('--port',type=int,default=8765)
    sub.add_parser('mcp')
    modules=sub.add_parser('modules').add_subparsers(dest='action',required=True)
    ml=modules.add_parser('list'); ml.add_argument('--parent'); ml.add_argument('--kind',choices=['input','output'],default='input'); ml.add_argument('--prefix')
    mi=modules.add_parser('inspect'); mi.add_argument('id')
    wf=sub.add_parser('workflows').add_subparsers(dest='action',required=True); wf.add_parser('list')
    wr=wf.add_parser('run'); wr.add_argument('id'); wr.add_argument('--date',required=True); wr.add_argument('--customers',default='')
    task=sub.add_parser('tasks').add_subparsers(dest='action',required=True)
    tc=task.add_parser('create'); tc.add_argument('request'); tc.add_argument('--date',required=True)
    tg=task.add_parser('get'); tg.add_argument('id')
    te=task.add_parser('execute'); te.add_argument('id')
    ta=sub.add_parser('audit'); ta.add_argument('--hash'); ta.add_argument('--task')
    integ=sub.add_parser('integrity').add_subparsers(dest='action',required=True); integ.add_parser('check')
    scope=sub.add_parser('scope-check'); scope.add_argument('paths',nargs='*')
    projects=sub.add_parser('projects').add_subparsers(dest='action',required=True)
    projects.add_parser('list')
    pp=projects.add_parser('plan');pp.add_argument('request');pp.add_argument('--name',required=True);pp.add_argument('--slug',required=True);pp.add_argument('--mode',choices=['new','legacy'],default='new');pp.add_argument('--source-name')
    pi=projects.add_parser('inspect');pi.add_argument('id')
    pg=projects.add_parser('generate');pg.add_argument('id')
    args=p.parse_args(argv)
    try:
        if args.command=='integrity':
            from core.integrity import check
            out=check(); print(json.dumps(out,ensure_ascii=False,indent=2)); return 0 if out['ok'] else 1
        if args.command=='scope-check':
            from core.integrity import scope_check
            out=scope_check(args.paths); print(json.dumps(out,ensure_ascii=False,indent=2)); return 0 if out['ok'] else 1
        if args.command=='serve':
            import uvicorn
            from adapters.http import create_app
            app=create_app(args.db)
            print('Software Development Harness — http://127.0.0.1:'+str(args.port),file=sys.stderr)
            print('演示模式与模型配置见控制台。人工登录口令文件：'+str(app.state.auth.directory/'operator.key'),file=sys.stderr)
            if args.port!=8765 and not os.environ.get('SDH_PUBLIC_ORIGIN'): os.environ['SDH_PUBLIC_ORIGIN']='http://127.0.0.1:'+str(args.port); app=create_app(args.db)
            uvicorn.run(app,host='127.0.0.1',port=args.port); return 0
        if args.command=='mcp':
            from adapters.mcp_server import run
            run(args.db); return 0
        h=Harness(args.db)
        if args.command=='projects':
            from core.projects import Projects
            projects=Projects(h)
            if args.action=='plan':out=projects.create(args.request,args.name,args.slug,args.mode,args.source_name,MACHINE)
            elif args.action=='inspect':out=projects.get(args.id,MACHINE)
            elif args.action=='list':out=projects.list(MACHINE)
            else:out=projects.generate(args.id,MACHINE)
        elif args.command=='modules': out=h.factory.inspect(args.id,MACHINE) if args.action=='inspect' else h.factory.query(MACHINE,kind=args.kind,parent_id=args.parent,prefix=args.prefix)
        elif args.command=='workflows': out=h.registry.list(MACHINE) if args.action=='list' else h.create('复用已沉淀的催款草稿流程',{'date':args.date,'customer_ids':[x for x in args.customers.split(',') if x]},MACHINE,args.id)
        elif args.command=='tasks':
            if args.action=='create': out=h.create(args.request,{'date':args.date},MACHINE)
            elif args.action=='get': out=h.get(args.id,MACHINE)
            else: out=h.execute(args.id,MACHINE)
        elif args.command=='audit': out={'records':h.store.trail(args.hash,args.task),'integrity':h.store.verify_chain()}
        else: raise Fault('unknown command')
        print(json.dumps(out,ensure_ascii=False,indent=2)); return 0
    except Fault as e:
        print(json.dumps({'error':str(e),'details':e.details},ensure_ascii=False),file=sys.stderr); return 1

if __name__=='__main__': sys.exit(main())
