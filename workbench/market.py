"""Local connected registry: declarative paths/hashes, never shell commands."""
import json
from pathlib import Path
import tempfile

from agent.storage import atomic_bytes
from .common import ROOT, read_json, save_json, sha
from .skills import parse_skill

class Market:
    def __init__(self,home,log=None):
        self.home=Path(home);self.log=log
        self.state=read_json(self.home/'market.json',dict(sources=[dict(name='course',path=str(ROOT/'market/v1'),check_enabled=True,auto_update=False,gate_updates=True)],known={},installed={},candidates={},history=[]))
    def save(self):save_json(self.home/'market.json',self.state)
    def event(self,kind,**data):
        if self.log:self.log.emit(kind,**data)
    def catalogue(self,source):
        root=Path(source['path']).resolve(strict=True)
        manifest=read_json(root/'registry.json')
        if not isinstance(manifest,dict) or not isinstance(manifest.get('skills'),list):raise ValueError('Invalid registry')
        result=[]
        for item in manifest['skills']:
            path=root/item['path']
            if path.is_symlink() or not path.resolve().is_relative_to(root):raise ValueError('Package leaves source')
            skill=parse_skill(path)
            if skill['name']!=item['name'] or skill['hash']!=item['sha256']:raise ValueError('Package hash/name mismatch')
            result.append(dict(**skill,version=str(item['version']),source=source['name'],revision=sha((root/'registry.json').read_bytes())))
        return result
    def search(self,query):
        result=[]
        words=set(query.lower().split())
        for source in self.state['sources']:
            try:
                for item in self.catalogue(source):
                    if item['name'] not in self.state['installed']:
                        score=sum(w in (item['name']+' '+item['description']).lower() for w in words)
                        result.append({k:item[k] for k in ['name','description','version','hash','source']}|{'score':score})
            except (ValueError,OSError) as exc:self.event('market_error',source=source['name'],error=type(exc).__name__)
        return sorted(result,key=lambda x:(-x['score'],x['name']))
    def install(self,name,source_name=None):
        for source in self.state['sources']:
            if source_name and source['name']!=source_name:continue
            for item in self.catalogue(source):
                if item['name']==name:
                    old=self.state['installed'].get(name)
                    bundled=ROOT/'skills'/name/'SKILL.md'
                    if not old and bundled.exists() and sha(bundled.read_bytes())!=item['hash']:
                        raise ValueError('This name already has a bundled version. Install the matching baseline first, then use the update gate.')
                    if old and old['hash']!=item['hash'] and source.get('gate_updates',True):
                        self.state['candidates'][name]=item;self.save()
                        self.event('update_candidate',name=name,old=old,new={k:item[k] for k in ['version','hash','revision']})
                        from .updates import evaluate_candidate
                        return evaluate_candidate(self.home,name)
                    self.apply(item)
                    return {k:item[k] for k in ['name','version','source','hash','revision']}
        raise ValueError('Skill not found in configured sources')
    def apply(self,item):
        name=item['name'];old=self.state['installed'].get(name)
        if old and old['hash']==item['hash']:return
        dest=self.home/'installed'/name/'SKILL.md';dest.parent.mkdir(parents=True,exist_ok=True)
        if old:
            backup=self.home/'versions'/name/(old['hash']+'.md')
            backup.parent.mkdir(parents=True,exist_ok=True);atomic_bytes(backup,dest.read_bytes())
        atomic_bytes(dest,item['text'].encode())
        self.state['installed'][name]={k:item[k] for k in ['name','version','source','hash','revision']}
        self.state['history'].append(dict(name=name,old=old,new=self.state['installed'][name]))
        self.save();self.event('market_installed',name=name,old=old,new=self.state['installed'][name])
    def refresh(self,automatic=False):
        notices=[]
        for source in self.state['sources']:
            if not source.get('check_enabled',True):continue
            try:
                items=self.catalogue(source)
                rev=items[0]['revision'] if items else 'empty'
                previous=self.state['known'].get(source['name'],{})
                new=[x['name'] for x in items if x['name'] not in previous.get('names',[]) and x['name'] not in self.state['installed']]
                self.event('market_checked',source=source['name'],old_revision=previous.get('revision'),new_revision=rev,automatic=automatic,new_skills=new)
                if new:self.event('market_new_skills',name=', '.join(new),source=source['name'],skills=new)
                for item in items:
                    old=self.state['installed'].get(item['name'])
                    if old and old['hash']!=item['hash'] and old['source']==source['name']:
                        if self.state.get('decisions',{}).get(item['name'],{}).get('candidate_hash')==item['hash']:
                            continue
                        name=item['name'];self.state['candidates'][name]=item
                        self.event('update_candidate',name=name,old=old,new={k:item[k] for k in ['version','hash','revision']})
                        if source.get('auto_update'):
                            if source.get('gate_updates',True):
                                self.save()
                                from .updates import evaluate_candidate
                                evaluate_candidate(self.home,name)
                                self.state=read_json(self.home/'market.json')
                            else:self.apply(item)
                self.state['known'][source['name']]=dict(revision=rev,names=[x['name'] for x in items])
                notices+=new
            except Exception as exc:self.event('market_error',source=source['name'],error=type(exc).__name__)
        self.save();return dict(new_skills=notices,candidates={k:{x:v[x] for x in ['name','version','hash']} for k,v in self.state['candidates'].items()})
    def rollback(self,name):
        for entry in reversed(self.state['history']):
            if entry['name']==name and entry['old']:
                old=entry['old'];path=self.home/'versions'/name/(old['hash']+'.md')
                if sha(path.read_bytes())!=old['hash']:raise ValueError('Rollback hash mismatch')
                atomic_bytes(self.home/'installed'/name/'SKILL.md',path.read_bytes())
                self.state['installed'][name]=old;self.state['history'].remove(entry);self.save()
                self.event('market_rollback',name=name,restored=old);return old
        raise ValueError('No previous installed version')
