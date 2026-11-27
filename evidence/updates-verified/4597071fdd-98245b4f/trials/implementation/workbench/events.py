from collections import Counter
from datetime import datetime, timezone
import json
import os
from pathlib import Path

from .common import ident, redact

class Events:
    def __init__(self, path, session_id, run_id, display=False):
        self.path, self.session_id, self.run_id = Path(path), session_id, run_id
        self.display = display
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def emit(self, kind, **data):
        event = dict(id=ident('e'), time=datetime.now(timezone.utc).isoformat(),
                     session_id=self.session_id, run_id=self.run_id, type=kind, data=redact(data))
        with self.path.open('a') as f:
            f.write(json.dumps(event, ensure_ascii=False)+'\n'); f.flush(); os.fsync(f.fileno())
        if self.display:
            detail = data.get('name') or data.get('status') or data.get('error') or ''
            print(f'[{kind}] {detail}', flush=True)
        return event

def read_events(path):
    if not Path(path).exists(): return []
    return [json.loads(x) for x in Path(path).read_text().splitlines() if x.strip()]

def statistics(events):
    tools, skills, mcp = Counter(), Counter(), Counter()
    inputs = outputs = known = calls = 0
    runs = {}
    for e in events:
        d, kind = e['data'], e['type']
        if kind == 'skill_loaded': skills[d['name']] += 1
        if kind == 'tool_call':
            tools[d['name']] += 1
            if d.get('server'): mcp[d['server']+'/'+d['tool']] += 1
        if kind in {'model_response', 'model_error'}:
            calls += 1
            u = d.get('usage') or {}
            i, o = u.get('prompt_tokens'), u.get('completion_tokens')
            r = runs.setdefault(e['run_id'], dict(input_tokens=0, output_tokens=0, known=0, calls=0))
            r['calls'] += 1
            if type(i) is int and type(o) is int:
                inputs += i; outputs += o; known += 1
                r['input_tokens'] += i; r['output_tokens'] += o; r['known'] += 1
    availability = 'complete' if calls and known == calls else 'partial' if known else 'unknown'
    requests=Counter(e['run_id'] for e in events if e['type']=='model_request')
    for rid,count in requests.items():
        r=runs.setdefault(rid,dict(input_tokens=0,output_tokens=0,known=0,calls=0))
        if count>r['calls']:
            calls+=count-r['calls'];r['calls']=count
    availability = 'complete' if calls and known == calls else 'partial' if known else 'unknown'
    for r in runs.values():
        r['usage_availability'] = 'complete' if r['calls'] == r['known'] else 'partial' if r['known'] else 'unknown'
        if not r['known']: r['input_tokens'] = r['output_tokens'] = None
    return dict(model_calls=calls, input_tokens=inputs if known else None,
                output_tokens=outputs if known else None, usage_availability=availability,
                cached_tokens_note='Included in prompt_tokens; never added a second time.',
                skills=dict(skills), tools=dict(tools), mcp=dict(mcp), unique_skills=len(skills),
                unique_tools=len(tools), runs=runs, doctor_usage=dict(model_calls=0, input_tokens=0, output_tokens=0))
