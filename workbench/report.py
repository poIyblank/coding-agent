"""Offline reports and independent rechecking. No model calls, no API key."""
import html
import json
from pathlib import Path

from .common import read_json,save_json
from .evals import CASES,check,summarize
from .events import read_events,statistics

def report(folder):
    folder=Path(folder)
    rows=[json.loads(x) for x in (folder/'results.jsonl').read_text().splitlines()]
    summarize(folder,rows)
    lines=['# Все попытки','', '| Сценарий | Версия | Trial | Результат | Выбор | Токены | События |','|---|---|---:|---|---|---:|---|']
    table=[]
    for r in rows:
        lines.append(f"| {r['case_id']} | {r['version']} | {r['trial']} | {r['outcome_pass']} | {r['routing_pass_or_na']} | {(r['input_tokens'] or 0)+(r['output_tokens'] or 0)} | [JSONL]({r['events']}) |")
        table.append('<tr>'+''.join('<td>'+html.escape(str(r[k]))+'</td>' for k in ['case_id','version','trial','run_id','outcome_pass','routing_pass_or_na','input_tokens','output_tokens','error'])+'<td><a href="'+html.escape(r['events'])+'">events.jsonl</a></td></tr>')
    (folder/'trials.md').write_text('\n'.join(lines)+'\n')
    (folder/'trials.html').write_text('<!doctype html><meta charset="utf-8"><title>Trials</title><style>body{font:14px sans-serif;padding:24px}table{border-collapse:collapse}td,th{border:1px solid #bbb;padding:8px}</style><h1>Все trials</h1><table><tr>'+''.join('<th>'+x+'</th>' for x in ['case','version','trial','run','outcome','routing','input','output','error','events'])+'</tr>'+''.join(table)+'</table>')
    return rows

def verify(folder,expected=30):
    folder=Path(folder);rows=[json.loads(x) for x in (folder/'results.jsonl').read_text().splitlines()]
    errors=[];keys=set();run_ids=set();session_ids=set()
    for row in rows:
        key=(row['case_id'],row['version'],row['trial'])
        if key in keys or row['run_id'] in run_ids or row['session_id'] in session_ids:errors.append('Duplicate trial/run/session')
        keys.add(key);run_ids.add(row['run_id']);session_ids.add(row['session_id'])
        case=next(c for c in CASES if c['id']==row['case_id'])
        events=read_events(folder/row['events']);state=read_json((folder/row['events']).parent/'runs'/(row['run_id']+'.json'))
        checked=check(case,folder/row['workspace'],events,row['version']!='A')
        actual=checked['outcome_pass'] and state['status']=='completed'
        if actual!=row['outcome_pass']:errors.append('Outcome mismatch: '+str(key))
        stats=statistics(events)
        if stats['input_tokens']!=row['input_tokens'] or stats['output_tokens']!=row['output_tokens']:errors.append('Usage mismatch: '+str(key))
        if checked['routing_pass_or_na']!=row['routing_pass_or_na']:errors.append('Routing mismatch: '+str(key))
        for e in events:
            if not {'id','time','type','data','session_id','run_id'}<=e.keys():errors.append('Invalid event fields')
            if e['session_id']!=row['session_id'] or e['run_id']!=row['run_id']:errors.append('Event identity mismatch')
    if len(rows)!=expected:errors.append(f'Expected {expected} rows, got {len(rows)}')
    if len(rows)==expected and len({r['version'] for r in rows})==2:
        for c in CASES:
            for v in {r['version'] for r in rows}:
                if sum(r['case_id']==c['id'] and r['version']==v for r in rows)!=3:errors.append('Incorrect trial count')
    result=dict(valid=not errors,trials=len(rows),outcome_successes=sum(r['outcome_pass'] for r in rows),errors=errors)
    save_json(folder/'verification.json',result);return result
