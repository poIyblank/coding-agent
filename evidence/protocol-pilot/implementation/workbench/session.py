import copy
import json
import os
from pathlib import Path
import sys
import threading
from urllib.parse import urlparse

from agent.model import APIModel
from .common import ROOT, ident, read_json, safe_id, save_json
from .events import Events, read_events, statistics
from .extension import ExtendedRuntime
from .mcp_client import configured_tools
from .skills import discover

DEFAULT_CONFIG = dict(skills_enabled=True, skill_roots=['skills'], disabled_skills=[],
    policy_file='policy-hw2.json',
    market_enabled=True, servers={}, model_settings=dict(temperature=0,max_tokens=3000),
    limits=dict(model_calls=20,tool_calls=60,side_effects=10,result_bytes=131072))

class Session:
    def __init__(self, home, session_id, display=False):
        self.home=Path(home).resolve(); self.id=safe_id(session_id); self.display=display
        self.folder=self.home/'sessions'/self.id
        self.meta=read_json(self.folder/'session.json')
        if self.meta is None: raise ValueError('Session not found')
        self.events_path=self.folder/'events.jsonl'

    @classmethod
    def create(cls,home,workspace,config=None,display=False):
        home=Path(home).resolve(); sid=ident('s')
        cfg=copy.deepcopy(DEFAULT_CONFIG); cfg.update(config or read_json(ROOT/'workbench.json',{}))
        meta=dict(id=sid,workspace=str(Path(workspace).resolve(strict=True)),config=cfg,runs=[],dialogue=[])
        save_json(home/'sessions'/sid/'session.json',meta)
        return cls(home,sid,display)

    def save(self): save_json(self.folder/'session.json',self.meta)
    def log(self,rid): return Events(self.events_path,self.id,rid,self.display)

    def start(self,text):
        if self.meta['runs']:
            active=self.load()
            if active.s['status'] not in {'completed','failed','budget_exhausted','rolled_back'}:
                raise ValueError('Finish, reject, or resume the active run first')
        rid=ident('r'); log=self.log(rid); cfg=copy.deepcopy(self.meta['config'])
        if cfg['market_enabled']:
            from .market import Market
            Market(self.home,log).refresh(automatic=True)
        roots=[self.home/'installed']+[ROOT/p for p in cfg['skill_roots']]
        skills,errors=discover(roots,cfg['disabled_skills']) if cfg['skills_enabled'] else ({},[])
        log.emit('request',text=text)
        log.emit('skills_discovered',skills=[{k:v[k] for k in ['name','description','hash']} for v in skills.values()],errors=errors)
        for error in errors: log.emit('skill_error',**error)
        servers=copy.deepcopy(cfg['servers'])
        # Freeze input to each server. No server sees workspace, API key or user home as tool parameters.
        for name,server in servers.items():
            if server.get('snapshot'):
                source=Path(server['snapshot'])
                if not source.is_absolute(): source=ROOT/source
                frozen=self.folder/'snapshots'/rid/(name+'.json')
                save_json(frozen,read_json(source))
                server.setdefault('env',{})['TRACKER_SNAPSHOT']=str(frozen)
        tools=configured_tools(servers,log)
        with __import__('agent.storage',fromlist=['Store']).Store(self.folder/'runs',self.meta['workspace']).lock():
            r=ExtendedRuntime.create(self.meta['workspace'],ROOT/cfg['policy_file'],self.folder/'runs',text,
                mode='safe',limits=cfg['limits'],model_kind='api',run_id=rid)
            ext=dict(session_id=self.id,request=text,events_path=str(self.events_path),skills=skills,
                     skills_enabled=cfg['skills_enabled'],mcp_tools=tools,servers=servers,
                     market_enabled=cfg['market_enabled'],home=str(self.home),display=self.display,
                     model_settings=cfg['model_settings'],model_name=os.environ.get('OPENAI_MODEL','qwen3:4b'),
                     api_host=urlparse(os.environ.get('OPENAI_BASE_URL','http://localhost:11434/v1')).hostname)
            r.setup(ext)
            if self.meta['dialogue']:
                r.s['messages'][1:1]=copy.deepcopy(self.meta['dialogue'])
                r.save()
            self.meta['runs'].append(rid);self.save()
        log.emit('run_started',model=ext['model_name'],api_host=ext['api_host'],settings=cfg['model_settings'],config=cfg)
        return self.drive(r)

    def load(self,rid=None):
        if not self.meta['runs']: raise ValueError('Session has no runs')
        r=ExtendedRuntime.load(self.folder/'runs',rid or self.meta['runs'][-1])
        r.ext['display']=self.display
        return r

    def drive(self,r):
        session=self
        class Model(APIModel):
            def complete(self,messages):
                self.tool_provider=r.tools; self.settings=r.ext['model_settings']
                log=session.log(r.s['run_id']);log.emit('model_request',number=r.s['spent']['model_calls'])
                self.last_usage=None
                try: answer=super().complete(messages)
                except Exception as exc:
                    from agent.diagnostics import describe_model_error
                    log.emit('model_error',error=describe_model_error(exc),usage=self.last_usage);raise
                log.emit('model_response',usage=self.last_usage,content=answer.get('content'),tool_calls=answer['tool_calls'])
                r.s['error']=None
                return answer
        with r.store.lock(): status=r.drive(Model())
        self.log(r.s['run_id']).emit('run_status',status=status,error=r.s.get('error'))
        if status=='completed' and not any(x.get('run_id')==r.s['run_id'] for x in self.meta['dialogue']):
            # OpenAI message objects do not allow run_id; store completed ids separately.
            completed=self.meta.setdefault('dialogue_runs',[])
            if r.s['run_id'] not in completed:
                self.meta['dialogue'] += [dict(role='user',content=r.ext['request']),
                                         dict(role='assistant',content=r.s['messages'][-1]['content'])]
                completed.append(r.s['run_id']);self.save()
        return r

    def act(self,action,reason=''):
        r=self.load()
        if action in {'approve','deny'}:
            if r.s['status']=='wait_plan': r.approve_plan(action=='approve',reason)
            elif r.s['status']=='wait_action': r.decide_action(action=='approve',reason)
            else: raise ValueError('No pending approval')
        elif action!='resume': raise ValueError('Unknown action')
        return self.drive(r)

    def stats(self): return statistics(read_events(self.events_path))
