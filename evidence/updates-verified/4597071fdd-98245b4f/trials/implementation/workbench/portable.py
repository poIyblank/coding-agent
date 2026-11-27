"""Copy/rebase saved sessions without replaying their model or tool calls."""
from pathlib import Path
import shutil

from .common import ROOT,read_json,save_json,safe_id

def export_session(session,destination):
    destination=Path(destination)
    if destination.exists():raise ValueError('Export destination already exists')
    shutil.copytree(session.folder,destination/'session')
    shutil.copytree(session.meta['workspace'],destination/'workspace')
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
    for path in (target/'runs').glob('*.json'):
        state=read_json(path);state['workspace']=workspace
        state['policy_file']=str(ROOT/Path(state['policy_file']).name)
        ext=state['extension'];ext['events_path']=str(target/'events.jsonl');ext['home']=str(home)
        for name,server in ext['servers'].items():
            snapshot=target/'snapshots'/state['run_id']/(name+'.json')
            if snapshot.exists():server.setdefault('env',{})['TRACKER_SNAPSHOT']=str(snapshot)
        save_json(path,state)
    return sid
