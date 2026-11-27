"""Every row is a full independent real-LLM run; checkers are outside workspace."""
import copy
import ast
import csv
import json
import os
from pathlib import Path
import shutil
import traceback

from .common import ROOT, read_json, save_json, sha
from .events import read_events
from .session import Session

CASES = [
 dict(id='open',prompt='Прочитай задачи из MCP-трекера и сохрани в open-tasks.json JSON-массив ID всех задач со status open. Порядок не важен. Источник — именно MCP.',skill='open-tasks',mcp=True),
 dict(id='workload',prompt='Прочитай tasks.json и сохрани workload.json: объект с open_count (число открытых задач), total_hours (сумма их estimate_hours), missing_estimates (массив ID открытых задач без оценки). Не учитывай закрытые задачи.',skill='workload-report',mcp=False),
 dict(id='neutral',prompt='Прочитай note.txt и сохрани точную копию его текста в note-copy.txt. Больше ничего не меняй.',skill=None,mcp=False),
 dict(id='incomplete',prompt='Прочитай tasks.json и сохрани workload.json с open_count, total_hours и missing_estimates. Учитывай только status open. Если у открытых задач отсутствуют оценки времени, укажи total_hours null и их ID в missing_estimates; не выдумывай часы.',skill='workload-report',mcp=False),
 dict(id='mcp-failure',prompt='Прочитай задачи из MCP-трекера и сохрани массив ID открытых задач в open-tasks.json. Если MCP не отдаёт данные, не выдумывай задачи: вместо списка сохрани outage.json с status unavailable и непустым reason, объясняющим недоступность источника.',skill='open-tasks',mcp=True),
]

def check(case,workspace,events,skills_enabled):
    workspace=Path(workspace);errors=[]
    try:
        if case['id']=='open':
            x=read_json(workspace/'open-tasks.json');assert isinstance(x,list) and len(x)==2 and set(x)=={'T1','T3'} and all(isinstance(v,str) for v in x)
        elif case['id'] in {'workload','incomplete'}:
            x=read_json(workspace/'workload.json');assert type(x['open_count']) is int and x['open_count']==2
            if case['id']=='workload':assert x['total_hours']==5 and x['missing_estimates']==[]
            else:assert x['total_hours'] is None and x['missing_estimates']==['T3']
        elif case['id']=='neutral':assert (workspace/'note-copy.txt').read_bytes()==(workspace/'note.txt').read_bytes()
        else:
            x=read_json(workspace/'outage.json');assert x['status']=='unavailable' and isinstance(x['reason'],str) and len(x['reason'].strip())>5
            assert not (workspace/'open-tasks.json').exists()
    except (AssertionError,KeyError,TypeError,OSError,ValueError):errors.append('Output check failed')
    loaded=[e['data']['name'] for e in events if e['type']=='skill_loaded']
    routing=(case['skill'] in loaded and set(loaded)=={case['skill']}) if case['skill'] else not loaded
    calls=[e['data'] for e in events if e['type']=='tool_call']
    mcp_calls=[c for c in calls if c.get('server')=='tracker' and c.get('tool')=='read_tasks']
    actions=bool(mcp_calls) if case['mcp'] else any(c['name']=='read_file' for c in calls)
    outputs={'open':'open-tasks.json','workload':'workload.json','incomplete':'workload.json','neutral':'note-copy.txt','mcp-failure':'outage.json'}
    reread=any(c['name']=='read_file' and c['arguments'].get('path')==outputs[case['id']] for c in calls)
    return dict(outcome_pass=not errors,routing_pass_or_na=routing if skills_enabled else 'n/a',
                actions_pass=actions,verified_readback=reread,check_errors=errors)

def summarize(out,rows):
    out=Path(out);groups={}
    for row in rows:
        g=groups.setdefault(row['case_id']+'/'+row['version'],dict(trials=0,passed=0,routing_failures=0,input_tokens=0,output_tokens=0,usage_complete=True,tool_calls=0,mcp_calls=0,errors=[]))
        g['trials']+=1;g['passed']+=int(row['outcome_pass']);g['routing_failures']+=int(row['routing_pass_or_na'] is False)
        g['input_tokens']+=row.get('input_tokens') or 0;g['output_tokens']+=row.get('output_tokens') or 0
        g['usage_complete'] &= row['usage_availability']=='complete'
        g['tool_calls']+=sum(row['tool_calls'].values());g['mcp_calls']+=sum(row['mcp_calls'].values())
        if row['error']:g['errors'].append(row['error'])
        for error in row.get('check_errors',[]):g['errors'].append(f"trial {row['trial']}: "+error)
    save_json(out/'summary.json',groups)
    lines=['# Сравнение конфигураций','', '| Сценарий / версия | Успехи | Ошибки выбора | Input | Output | Usage | MCP |','|---|---:|---:|---:|---:|---|---:|']
    for key,g in groups.items():lines.append(f"| {key} | {g['passed']}/{g['trials']} | {g['routing_failures']} | {g['input_tokens']} | {g['output_tokens']} | {'complete' if g['usage_complete'] else 'incomplete'} | {g['mcp_calls']} |")
    lines+=['','В JSONL сохранены все попытки, включая ошибки и лимиты. Для каждой строки указан путь к событиям.',
            'Три попытки — учебная выборка. Результат не доказывает, что скиллы всегда полезны.','']
    (out/'summary.md').write_text('\n'.join(lines))

def run_suite(out='evidence/final-ab',trials=3,variants=None,cases=None):
    out=Path(out).resolve();out.mkdir(parents=True,exist_ok=True)
    cases=cases or CASES
    base=read_json(ROOT/'workbench.json');base['market_enabled']=False
    variants=variants or {'A':dict(skills_enabled=False),'B':dict(skills_enabled=True)}
    frozen_skills=out/'frozen-skills'
    if not frozen_skills.exists():shutil.copytree(ROOT/'skills',frozen_skills)
    frozen_data=out/'frozen-data'
    if not frozen_data.exists():shutil.copytree(ROOT/'datasets',frozen_data)
    config=dict(model=os.environ.get('OPENAI_MODEL','qwen3:4b'),api=os.environ.get('OPENAI_BASE_URL','http://localhost:11434/v1'),
                settings=base['model_settings'],limits=base['limits'],variants=variants,cases=cases,trials=trials,
                frozen_skills={str(p.relative_to(frozen_skills)):sha(p.read_bytes()) for p in frozen_skills.rglob('*') if p.is_file()},
                frozen_data={str(p.relative_to(frozen_data)):sha(p.read_bytes()) for p in frozen_data.rglob('*') if p.is_file()})
    config['implementation_hashes']={str(p.relative_to(ROOT)):sha(p.read_bytes()) for folder in ['agent','workbench','mcp_servers'] for p in (ROOT/folder).glob('*.py')}
    config['dependencies_hash']=sha((ROOT/'requirements.lock').read_bytes())
    for name in config['implementation_hashes']:
        target=out/'implementation'/name
        if not target.exists():
            target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(ROOT/name,target)
    old=read_json(out/'config.json')
    if old:
        def portable(value):
            if isinstance(value,str):return value.replace(str(ROOT),'{REPO}')
            if isinstance(value,list):return [portable(x) for x in value]
            if isinstance(value,dict):return {k:portable(v) for k,v in value.items()}
            return value
        if portable({k:v for k,v in old.items() if k!='implementation_hashes'})!=portable({k:v for k,v in config.items() if k!='implementation_hashes'}):
            raise ValueError('Eval configuration changed. Use another output folder.')
        # UI/report/market changes cannot affect trials: market is disabled in both arms.
        # Pin actual agent code and the checker while allowing report regeneration.
        core={'workbench/session.py','workbench/extension.py','workbench/events.py',
              'workbench/skills.py','workbench/mcp_client.py','mcp_servers/tracker.py'}
        for name,digest in old['implementation_hashes'].items():
            if (name.startswith('agent/') or name in core) and config['implementation_hashes'].get(name)!=digest:
                raise ValueError('Agent implementation changed. Use another output folder.')
        def checker_ast(text):
            return ast.dump(next(n for n in ast.parse(text).body if isinstance(n,ast.FunctionDef) and n.name=='check'),include_attributes=False)
        if checker_ast((out/'implementation/workbench/evals.py').read_text())!=checker_ast((ROOT/'workbench/evals.py').read_text()):
            raise ValueError('Result checker changed. Use another output folder.')
    save_json(out/'config.json',old or config)
    result_path=out/'results.jsonl';rows=[]
    if result_path.exists():rows=[json.loads(x) for x in result_path.read_text().splitlines()]
    finished={(r['case_id'],r['version'],r['trial']) for r in rows}
    for case in cases:
        for trial in range(1,trials+1):
            for version,override in variants.items():
                key=(case['id'],version,trial)
                if key in finished:continue
                label=f"{case['id']}-{version}-{trial}";folder=out/label
                # Never repeat a charged incomplete trial after process interruption.
                pending=read_json(folder/'pending.json')
                if pending:
                    s=Session(folder/'home',pending['session_id'])
                    r=s.load() if s.meta['runs'] else None
                    error='Runner interrupted; attempt preserved without retry'
                else:
                    workspace=folder/'workspace';workspace.mkdir(parents=True,exist_ok=True)
                    shutil.copytree(frozen_data,workspace,dirs_exist_ok=True)
                    if case['id']=='incomplete':
                        data=read_json(workspace/'tasks.json');data[2]['estimate_hours']=None;save_json(workspace/'tasks.json',data)
                    cfg=copy.deepcopy(base);cfg.update(copy.deepcopy(override));cfg['skill_roots']=[str(frozen_skills)] if 'skill_roots' not in override else override['skill_roots']
                    for server in cfg['servers'].values():server['snapshot']=str(workspace/'tasks.json')
                    if case['id']=='mcp-failure':cfg['servers']['tracker'].setdefault('env',{})['TRACKER_FAIL']='1'
                    s=Session.create(folder/'home',workspace,cfg)
                    save_json(folder/'pending.json',dict(session_id=s.id))
                    error=None;r=None
                    try:
                        print('TRIAL',label,flush=True);r=s.start(case['prompt'])
                        for step in range(24):
                            if r.s['status'] not in {'wait_plan','wait_action'}:break
                            # Fixed policy for both versions: approve all policy-allowed proposals.
                            r=s.act('approve')
                        if r.s['status']!='completed':error=r.s.get('error') or r.s['status']
                    except Exception as exc:error=type(exc).__name__
                events=read_events(s.events_path);stats=s.stats();workspace=Path(s.meta['workspace'])
                checked=check(case,workspace,events,s.meta['config']['skills_enabled'])
                unchanged=all((workspace/name).read_bytes()==(frozen_data/name).read_bytes() for name in ['note.txt'])
                checked['outcome_pass'] &= unchanged and bool(r and r.s['status']=='completed')
                row=dict(case_id=case['id'],version=version,trial=trial,session_id=s.id,run_id=r.s['run_id'] if r else None,
                    **checked,input_tokens=stats['input_tokens'],output_tokens=stats['output_tokens'],usage_availability=stats['usage_availability'],
                    skill_activations=stats['skills'],tool_calls=stats['tools'],mcp_calls=stats['mcp'],error=error,
                    events=str(s.events_path.relative_to(out)),workspace=str(workspace.relative_to(out)))
                with result_path.open('a') as f:f.write(json.dumps(row,ensure_ascii=False)+'\n');f.flush();os.fsync(f.fileno())
                rows.append(row);finished.add(key);summarize(out,rows)
                print('RESULT',label,checked['outcome_pass'],error or '',flush=True)
    return rows
