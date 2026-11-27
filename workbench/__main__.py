import argparse
import json
from pathlib import Path
import shutil
import sys
import tempfile

from agent.cli import show
from .common import ROOT, load_env, read_json, save_json
from .session import Session
from .events import Events, read_events

def main():
    p=argparse.ArgumentParser(description='Study workbench: skills, MCP, evals and UI over our own runtime')
    p.add_argument('--env-file',help='Explicit environment file; key is never printed')
    p.add_argument('--home',default='.workbench')
    sub=p.add_subparsers(dest='cmd',required=True)
    c=sub.add_parser('chat');c.add_argument('--session');c.add_argument('--workspace');c.add_argument('--config',default='workbench.json')
    c=sub.add_parser('eval');c.add_argument('--out',default='evidence/ab-verified');c.add_argument('--trials',type=int,default=3)
    c=sub.add_parser('report');c.add_argument('folder');c.add_argument('--verify',action='store_true')
    c=sub.add_parser('import-session');c.add_argument('folder')
    sub.add_parser('check')
    c=sub.add_parser('doctor');c.add_argument('session')
    c=sub.add_parser('market');c.add_argument('action',choices=['search','install','check','rollback']);c.add_argument('value',nargs='?',default='')
    c=sub.add_parser('update');c.add_argument('name');c.add_argument('--out',default='evidence/update')
    c=sub.add_parser('ui');c.add_argument('--port',type=int,default=8765)
    args=p.parse_args()
    if args.env_file:load_env(args.env_file)
    if args.cmd=='import-session':
        from .portable import import_session
        print('Imported session:',import_session(args.home,args.folder));return
    if args.cmd=='report':
        from .report import report,verify
        report(args.folder)
        if args.verify:print(json.dumps(verify(args.folder),ensure_ascii=False,indent=2))
        return
    if args.cmd=='check':
        import copy,os
        from urllib.parse import urlparse
        from agent.model import APIModel
        from agent.diagnostics import describe_model_error
        from .mcp_client import configured_tools
        cfg=read_json(ROOT/'workbench.json');servers=copy.deepcopy(cfg['servers'])
        print('API host:',urlparse(os.environ.get('OPENAI_BASE_URL','http://localhost:11434/v1')).hostname)
        print('Model:',os.environ.get('OPENAI_MODEL','qwen3:4b'))
        for server in servers.values():
            if server.get('snapshot'):server.setdefault('env',{})['TRACKER_SNAPSHOT']=str(ROOT/server['snapshot'])
        print('MCP tools:',list(configured_tools(servers,Events(Path(args.home)/'check-events.jsonl','check','check'))))
        model=APIModel();model.tool_provider=lambda context:[];model.settings={**cfg['model_settings'],'max_tokens':64}
        try:
            response=model.complete([{'role':'user','content':'Reply only OK.'}])
            print('API:',response['content']);print('Usage:',json.dumps(model.last_usage))
        except Exception as exc:
            print(describe_model_error(exc));raise SystemExit(1)
        return
    if args.cmd=='eval':
        from .evals import run_suite
        results=Path(args.out)/'results.jsonl'
        saved=[json.loads(x) for x in results.read_text().splitlines()] if results.exists() else []
        keys={(r['case_id'],r['version'],r['trial']) for r in saved}
        if len(saved)==len(keys)==5*2*args.trials:
            print('All trials are already saved; rebuilding the report without model calls.')
            rows=saved
        else:rows=run_suite(args.out,trials=args.trials)
        from .report import report
        report(args.out);return rows
    if args.cmd=='ui':
        import uvicorn
        from .web import create_app
        uvicorn.run(create_app(args.home),host='127.0.0.1',port=args.port)
        return
    if args.cmd=='doctor':
        from .doctor import diagnose
        s=Session(args.home,args.session);print(json.dumps(diagnose(read_events(s.events_path)),ensure_ascii=False,indent=2));return
    if args.cmd=='market':
        from .market import Market
        log=Events(Path(args.home)/'market-events.jsonl','market','market',True)
        m=Market(args.home,log)
        result=m.search(args.value) if args.action=='search' else m.install(args.value) if args.action=='install' else m.rollback(args.value) if args.action=='rollback' else m.refresh()
        print(json.dumps(result,ensure_ascii=False,indent=2));return
    if args.cmd=='update':
        from .updates import evaluate_candidate
        print(json.dumps(evaluate_candidate(args.home,args.name,args.out),ensure_ascii=False,indent=2));return
    if args.session:s=Session(args.home,args.session,True)
    else:
        workspace=Path(args.workspace) if args.workspace else Path(tempfile.mkdtemp(prefix='study-workspace-'))
        if not args.workspace:shutil.copytree(ROOT/'datasets',workspace,dirs_exist_ok=True)
        s=Session.create(args.home,workspace,read_json(args.config),True)
    print('Session:',s.id,'Workspace:',s.meta['workspace'])
    print('/approve /deny REASON /resume /stats /doctor /events /quit')
    while True:
        try:text=input('you> ').strip()
        except (EOFError,KeyboardInterrupt):break
        if text=='/quit':break
        try:
            if text=='/stats':print(json.dumps(s.stats(),ensure_ascii=False,indent=2));continue
            if text=='/doctor':
                from .doctor import diagnose
                print(json.dumps(diagnose(read_events(s.events_path)),ensure_ascii=False,indent=2));continue
            if text=='/events':print(s.events_path.read_text());continue
            if text=='/approve':r=s.act('approve')
            elif text.startswith('/deny'):r=s.act('deny',text[5:].strip())
            elif text=='/resume':r=s.act('resume')
            elif text:r=s.start(text)
            else:continue
            show(r)
        except (ValueError,OSError,RuntimeError) as exc:print('Error:',str(exc))

if __name__=='__main__':main()
