"""Loopback-only UI; same Session/ExtendedRuntime as CLI and evals."""
from concurrent.futures import ThreadPoolExecutor
import copy
import json
from pathlib import Path
import secrets
import shutil
import tempfile

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, FileResponse
from starlette.routing import Route
from starlette.concurrency import run_in_threadpool

from .common import ROOT, ident, read_json, save_json, redact
from .doctor import diagnose
from .events import Events, read_events
from .market import Market
from .session import Session
from .skills import discover

def create_app(home='.workbench'):
    home=Path(home).resolve();home.mkdir(parents=True,exist_ok=True)
    pool=ThreadPoolExecutor(max_workers=1);jobs={};token=secrets.token_urlsafe(24)
    def config():return read_json(home/'settings.json',read_json(ROOT/'workbench.json'))
    def log():return Events(home/'market-events.jsonl','market','ui')
    def job(fn):
        if any(not f.done() for f in jobs.values()):raise ValueError('An operation is already running; inspect live events')
        key=ident('job');jobs[key]=pool.submit(fn);return {'job_id':key}
    async def index(request):
        return HTMLResponse((ROOT/'workbench/ui.html').read_text().replace('__TOKEN__',token))
    async def state(request):
        sid=request.query_params.get('session')
        sessions=[read_json(p) for p in sorted((home/'sessions').glob('*/session.json'),key=lambda p:p.stat().st_mtime,reverse=True)]
        value=dict(sessions=[{'id':s['id'],'runs':len(s['runs']),'workspace':s['workspace']} for s in sessions],config=config(),
            jobs={k:{'done':f.done(),'error':redact(str(f.exception())) if f.done() and f.exception() else None} for k,f in jobs.items()})
        skills,errors=discover([home/'installed']+[ROOT/p for p in config()['skill_roots']])
        value['skills']=[{k:x[k] for k in ['name','description','hash']}|{'enabled':x['name'] not in config()['disabled_skills']} for x in skills.values()];value['skill_errors']=errors
        m=Market(home);value['market']=m.state
        value['market_events']=read_events(home/'market-events.jsonl')[-100:]
        value['evals']=[str(p.parent.relative_to(ROOT)) for p in (ROOT/'evidence').glob('**/summary.json')]
        if sid:
            s=Session(home,sid);events=read_events(s.events_path)
            value.update(session=s.meta,events=events,stats=s.stats(),doctor=diagnose(events))
            if s.meta['runs']:
                r=s.load();pending=None
                if r.s['status']=='wait_action':
                    call=r.s['calls'][r.s['batch'][0]['id']];pending=dict(name=call['name'],arguments=call.get('args'))
                value['run']={k:r.s[k] for k in ['run_id','status','phase','plan','spent','tasks','error']}
                value['run']['pending']=pending
        return JSONResponse(value)
    async def action(request):
        if request.headers.get('x-workbench-token')!=token:return JSONResponse({'error':'Invalid UI token'},403)
        try:
            data=await request.json();kind=data['action'];sid=data.get('session')
            if kind=='new':
                workspace=Path(tempfile.mkdtemp(prefix='study-ui-'));shutil.copytree(ROOT/'datasets',workspace,dirs_exist_ok=True)
                s=Session.create(home,workspace,config());return JSONResponse({'session':s.id})
            if kind=='open-demo':
                from .portable import import_session
                return JSONResponse({'session':import_session(home,ROOT/'evidence/interactive')})
            if kind in {'send','approve','deny','resume'}:
                s=Session(home,sid)
                return JSONResponse(job(lambda:s.start(data['text']) if kind=='send' else s.act(kind,data.get('reason',''))))
            if kind=='settings':
                cfg=data['config']
                if not isinstance(cfg.get('servers'),dict) or not isinstance(cfg.get('disabled_skills'),list):raise ValueError('Invalid configuration')
                save_json(home/'settings.json',cfg)
                if sid:
                    s=Session(home,sid);s.meta['config']=cfg;s.save()
                return JSONResponse({'saved':True})
            if kind=='skill-toggle':
                cfg=config();disabled=set(cfg['disabled_skills']);name=data['name']
                if name in disabled:disabled.remove(name)
                else:disabled.add(name)
                cfg['disabled_skills']=sorted(disabled);save_json(home/'settings.json',cfg)
                if sid:
                    s=Session(home,sid);s.meta['config']=cfg;s.save()
                return JSONResponse({'saved':True})
            m=Market(home,log())
            if kind=='market-settings':
                m.state['sources']=data['sources'];m.save();return JSONResponse({'saved':True})
            if kind=='search':return JSONResponse({'results':m.search(data.get('query',''))})
            if kind=='install':return JSONResponse(m.install(data['name']))
            if kind=='market-check':return JSONResponse(job(lambda:m.refresh()))
            if kind=='rollback':return JSONResponse(m.rollback(data['name']))
            if kind=='update':
                from .updates import evaluate_candidate
                return JSONResponse(job(lambda:evaluate_candidate(home,data['name'])))
            if kind=='mcp-discover':
                from .mcp_client import configured_tools
                servers=copy.deepcopy(config()['servers'])
                for server in servers.values():
                    if server.get('snapshot'):
                        source=Path(server['snapshot'])
                        server.setdefault('env',{})['TRACKER_SNAPSHOT']=str(source if source.is_absolute() else ROOT/source)
                tools=await run_in_threadpool(configured_tools,servers,log())
                return JSONResponse({'tools':tools})
            if kind=='eval':
                from .evals import run_suite
                destination=(ROOT/'evidence'/data.get('folder','ab-verified')).resolve()
                if not destination.is_relative_to(ROOT/'evidence'):raise ValueError('Eval folder must be inside evidence')
                def evaluate():
                    rows=run_suite(destination)
                    from .report import report
                    report(destination)
                    return rows
                return JSONResponse(job(evaluate))
            raise ValueError('Unknown action')
        except Exception as exc:
            from .common import redact
            return JSONResponse(redact({'error':str(exc)}),400)
    async def evidence(request):
        root=ROOT/'evidence';path=(root/request.path_params['path']).resolve()
        if not path.is_relative_to(root) or not path.is_file():return JSONResponse({'error':'Not found'},404)
        return FileResponse(path,media_type='text/plain')
    app=Starlette(routes=[Route('/',index),Route('/api/state',state),Route('/api/action',action,methods=['POST']),Route('/evidence/{path:path}',evidence)])
    @app.middleware('http')
    async def loopback(request,call_next):
        host=request.headers.get('host','').split(':')[0]
        if host not in {'127.0.0.1','localhost'}:return JSONResponse({'error':'Loopback host required'},403)
        return await call_next(request)
    return app
