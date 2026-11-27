"""Copy/rebase saved sessions without replaying their model or tool calls."""
from pathlib import Path
import shutil

from .common import ROOT,read_json,save_json,safe_id

def export_session(session,destination):
    destination=Path(destination)
    if destination.exists():raise ValueError('Export destination already exists')
    shutil.copytree(session.folder,destination/'session')
    shutil.copytree(session.meta['workspace'],destination/'workspace')
    for name in ['installed','versions']:
        if (session.home/name).exists():shutil.copytree(session.home/name,destination/'market'/name)
    if (session.home/'market.json').exists():
        (destination/'market').mkdir(parents=True,exist_ok=True)
        shutil.copy2(session.home/'market.json',destination/'market/market.json')
        if (session.home/'market-events.jsonl').exists():
            shutil.copy2(session.home/'market-events.jsonl',destination/'market/market-events.jsonl')
    save_json(destination/'export.json',dict(session_id=session.id,format=1))

def import_session(home,source):
    home=Path(home).resolve();source=Path(source).resolve()
    meta=read_json(source/'session/session.json');sid=safe_id(meta['id'])
    target=home/'sessions'/sid
    if target.exists():return sid
    shutil.copytree(source/'session',target)
    shutil.copytree(source/'workspace',target/'workspace')
    workspace=str(target/'workspace');meta['workspace']=workspace
    save_json(target/'session.json',meta)
    if (source/'market/market.json').exists() and not (home/'market.json').exists():
        market=read_json(source/'market/market.json')
        for item in market['sources']:
            bundled=ROOT/'market'/Path(item['path']).name
            if bundled.is_dir():item['path']=str(bundled)
        for decision in market.get('decisions',{}).values():
            if '/evidence/' in decision.get('report',''):
                decision['report']=str(ROOT/'evidence'/decision['report'].split('/evidence/',1)[1])
        for name in ['installed','versions']:
            if (source/'market'/name).exists():shutil.copytree(source/'market'/name,home/name,dirs_exist_ok=True)
        if (source/'market/market-events.jsonl').exists():shutil.copy2(source/'market/market-events.jsonl',home/'market-events.jsonl')
        save_json(home/'market.json',market)
    for path in (target/'runs').glob('*.json'):
        state=read_json(path);state['workspace']=workspace
        state['policy_file']=str(ROOT/Path(state['policy_file']).name)
        ext=state['extension'];ext['events_path']=str(target/'events.jsonl');ext['home']=str(home)
        for name,server in ext['servers'].items():
            snapshot=target/'snapshots'/state['run_id']/(name+'.json')
            if snapshot.exists():server.setdefault('env',{})['TRACKER_SNAPSHOT']=str(snapshot)
        save_json(path,state)
    return sid
