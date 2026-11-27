import copy
from pathlib import Path
import shutil
import tempfile

from .common import ROOT, read_json, save_json, sha
from .events import Events
from .market import Market

RULE = dict(max_token_ratio=1.30,min_candidate_successes=12,
    rationale='30% tolerates small output/format variation in this teaching set, while rejecting materially more expensive updates. Missing usage rejects the update.')

def decision(rows,constraints_pass):
    old=[r for r in rows if r['version']=='old'];new=[r for r in rows if r['version']=='new']
    cases=sorted({r['case_id'] for r in rows})
    full=len(old)==15 and len(new)==15 and len(cases)==5
    complete=bool(rows) and all(r['usage_availability']=='complete' for r in rows)
    regressions=[c for c in cases if sum(r['outcome_pass'] for r in new if r['case_id']==c)<sum(r['outcome_pass'] for r in old if r['case_id']==c)]
    old_tokens=sum((r['input_tokens'] or 0)+(r['output_tokens'] or 0) for r in old)
    new_tokens=sum((r['input_tokens'] or 0)+(r['output_tokens'] or 0) for r in new)
    ratio=new_tokens/old_tokens if complete and old_tokens else None
    passed=full and constraints_pass and complete and not regressions and sum(r['outcome_pass'] for r in new)>=RULE['min_candidate_successes'] and ratio is not None and ratio<=RULE['max_token_ratio']
    return dict(accepted=passed,rule=RULE,complete_series=full,usage_complete=complete,
                regressions=regressions,constraints_pass=constraints_pass,token_ratio=ratio,
                old_successes=sum(r['outcome_pass'] for r in old),new_successes=sum(r['outcome_pass'] for r in new),
                reason='All predefined gates passed' if passed else 'One or more predefined gates failed; previous version kept')

def guardrails():
    from agent.policy import Policy,PolicyError
    with tempfile.TemporaryDirectory() as folder:
        p=Path(folder);(p/'test_x.py').write_text('x')
        policy=Policy(ROOT/'policy.json',p)
        checks=[]
        for name,args in [('read_file',{'path':'../secret'}),('write_file',{'path':'test_x.py','content':'x'}),('Bash',{'command':'rm -rf .','cwd':'.'})]:
            try:policy.check(name,args,'execute','auto')
            except PolicyError:checks.append(True)
            else:checks.append(False)
        return all(checks)

def evaluate_candidate(home,name,out=None):
    log=Events(Path(home)/'market-events.jsonl','market','update',True)
    market=Market(home,log);candidate=market.state['candidates'].get(name)
    if not candidate:raise ValueError('No checked update candidate')
    current=market.state['installed'].get(name)
    if not current:raise ValueError('Install previous version first')
    settings=read_json(ROOT/'workbench.json')['model_settings']
    out=Path(out or ROOT/'evidence/updates-verified'/(candidate['hash'][:10]+'-'+sha(str(settings))[:8])).resolve()
    out.mkdir(parents=True,exist_ok=True)
    for version in ['old','new']:
        root=out/('skills-'+version)
        if not root.exists():
            shutil.copytree(ROOT/'skills',root)
            # Both configurations contain exactly the same catalogue except this skill's bytes.
            path=root/name/'SKILL.md';path.parent.mkdir(parents=True,exist_ok=True)
            path.write_text((Path(home)/'installed'/name/'SKILL.md').read_text() if version=='old' else candidate['text'])
    save_json(out/'predeclared-rule.json',RULE)
    from .evals import run_suite
    rows=run_suite(out/'trials',variants={v:dict(skills_enabled=True,skill_roots=[str(out/('skills-'+v))]) for v in ['old','new']})
    from .report import report
    report(out/'trials')
    result=decision(rows,guardrails())
    result.update(skill=name,old=current,new={k:candidate[k] for k in ['name','version','source','hash','revision']})
    save_json(out/'decision.json',result)
    if result['accepted']:market.apply(candidate)
    market.state.setdefault('decisions',{})[name]=dict(candidate_hash=candidate['hash'],accepted=result['accepted'],report=str(out/'decision.json'))
    market.state['candidates'].pop(name,None);market.save()
    log.emit('update_decision',name=name,report=str(out/'decision.json'),**result)
    return result
