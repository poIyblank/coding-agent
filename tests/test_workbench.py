import copy
import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from workbench.common import ROOT, read_json, save_json, redact
from workbench.doctor import diagnose
from workbench.events import Events, read_events, statistics
from workbench.extension import ExtendedRuntime
from workbench.market import Market
from workbench.mcp_client import request
from workbench.session import Session
from workbench.skills import discover
from workbench.updates import decision

class WorkbenchTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.workspace=self.root/'workspace';self.workspace.mkdir()
        shutil.copytree(ROOT/'datasets',self.workspace,dirs_exist_ok=True)
        self.home=self.root/'home'
    def log(self):return Events(self.root/'events.jsonl','session','run')
    def test_skills_discovery_errors_and_new_directory(self):
        root=self.root/'skills';shutil.copytree(ROOT/'skills',root)
        (root/'bad').mkdir();(root/'bad/SKILL.md').write_text('not a skill')
        found,errors=discover([root]);self.assertEqual(len(found),3);self.assertEqual(len(errors),1)
        (root/'new-task').mkdir();(root/'new-task/SKILL.md').write_text('---\nname: new-task\ndescription: A new task type\n---\nRead the actual source.\n')
        self.assertIn('new-task',discover([root])[0])
        self.assertNotIn('open-tasks',discover([root],['open-tasks'])[0])
    def test_usage_unknown_partial_and_cache_not_double_counted(self):
        log=self.log();log.emit('model_response',usage={'prompt_tokens':20,'completion_tokens':3,'prompt_tokens_details':{'cached_tokens':10}})
        log.emit('model_error',error='timeout',usage=None)
        s=statistics(read_events(log.path));self.assertEqual(s['input_tokens'],20);self.assertEqual(s['output_tokens'],3);self.assertEqual(s['usage_availability'],'partial')
        self.assertEqual(statistics([])['usage_availability'],'unknown')
    def test_events_required_fields_and_secret_redaction(self):
        with patch.dict(os.environ,{'OPENAI_API_KEY':'secret-abcdefgh'}):
            e=self.log().emit('tool_result',result={'token':'secret-abcdefgh'},api_key='another-secret')
        self.assertEqual(set(e),{'id','time','session_id','run_id','type','data'})
        self.assertNotIn('secret-abcdefgh',json.dumps(e));self.assertNotIn('another-secret',json.dumps(e))
    def test_doctor_problem_and_similar_normal(self):
        log=self.log()
        for i in range(2):log.emit('tool_result',name='read_file',result={'ok':False,'error':'not found'})
        for i in range(3):log.emit('tool_result',name='read_file',result={'ok':True,'content':'same'})
        findings=diagnose(read_events(log.path))['findings'];self.assertEqual({x['type'] for x in findings},{'repeated_errors','repeated_unchanged_reads'})
        self.assertTrue(all(x['event_ids'] and x['run_id']=='run' for x in findings))
        normal=[e for i,e in enumerate(read_events(log.path)) if i in [0,2,3]]
        self.assertEqual(diagnose(normal)['findings'],[])
    def test_market_install_autoupdate_new_and_idempotent(self):
        m=Market(self.home,self.log());m.install('open-tasks')
        old=m.state['installed']['open-tasks']['hash']
        m.state['sources'][0].update(path=str(ROOT/'market/v2'),auto_update=True,gate_updates=False);m.save()
        result=m.refresh(automatic=True)
        self.assertIn('deadline-report',result['new_skills']);self.assertNotEqual(m.state['installed']['open-tasks']['hash'],old)
        history=len(m.state['history']);self.assertEqual(m.refresh()['new_skills'],[]);self.assertEqual(len(m.state['history']),history)
        self.assertEqual(m.rollback('open-tasks')['hash'],old)
    def test_market_disabled_update_and_bad_package_preserves_copy(self):
        m=Market(self.home,self.log());m.install('open-tasks');old=(self.home/'installed/open-tasks/SKILL.md').read_bytes()
        m.state['sources'][0].update(path=str(ROOT/'market/v2'),auto_update=False);m.save();m.refresh()
        self.assertEqual((self.home/'installed/open-tasks/SKILL.md').read_bytes(),old)
        bad=self.root/'bad-market';shutil.copytree(ROOT/'market/v2',bad)
        (bad/'open-tasks/SKILL.md').write_text('broken')
        m.state['sources'][0].update(path=str(bad),auto_update=True);m.refresh()
        self.assertEqual((self.home/'installed/open-tasks/SKILL.md').read_bytes(),old)
    def test_manual_install_cannot_bypass_update_gate(self):
        m=Market(self.home);m.install('open-tasks');old=m.state['installed']['open-tasks']['hash']
        m.state['sources'][0]['path']=str(ROOT/'market/v2');m.save()
        with patch('workbench.updates.evaluate_candidate',return_value={'accepted':False}) as gate:
            m.install('open-tasks');gate.assert_called_once()
        self.assertEqual(Market(self.home).state['installed']['open-tasks']['hash'],old)
        other=Market(self.root/'other');other.state['sources'][0]['path']=str(ROOT/'market/v2')
        with self.assertRaises(ValueError):other.install('open-tasks')
    def test_update_decision_accept_reject_unknown_and_regression(self):
        rows=[dict(version=v,case_id=c,outcome_pass=True,input_tokens=100,output_tokens=20,usage_availability='complete') for v in ['old','new'] for c in ['a','b','c','d','e'] for t in range(3)]
        self.assertTrue(decision(rows,True)['accepted']);self.assertFalse(decision(rows,False)['accepted'])
        x=copy.deepcopy(rows);x[-1]['outcome_pass']=False;self.assertFalse(decision(x,True)['accepted'])
        x=copy.deepcopy(rows);x[-1]['usage_availability']='unknown';self.assertFalse(decision(x,True)['accepted'])
        x=copy.deepcopy(rows)
        for r in x:
            if r['version']=='new':r['input_tokens']=500
        self.assertFalse(decision(x,True)['accepted'])
    def test_update_gate_applies_or_keeps_and_supports_rollback(self):
        from workbench.updates import evaluate_candidate
        rows=[dict(version=v,case_id=c,outcome_pass=True,input_tokens=100,output_tokens=20,usage_availability='complete',routing_pass_or_na=True,tool_calls={},mcp_calls={},error=None) for v in ['old','new'] for c in ['a','b','c','d','e'] for t in range(3)]
        for accepted in [True,False]:
            home=self.root/str(accepted);m=Market(home);m.install('open-tasks');old=m.state['installed']['open-tasks']['hash']
            m.state['sources'][0]['path']=str(ROOT/'market/v2');m.save();m.refresh()
            data=copy.deepcopy(rows)
            if not accepted:data[-1]['usage_availability']='partial'
            with patch('workbench.evals.run_suite',return_value=data),patch('workbench.report.report'),patch('workbench.updates.guardrails',return_value=True):
                result=evaluate_candidate(home,'open-tasks',self.root/('update-'+str(accepted)))
            current=Market(home).state['installed']['open-tasks']['hash']
            self.assertEqual(result['accepted'],accepted)
            self.assertEqual(current==old,not accepted)
            if accepted:self.assertEqual(Market(home).rollback('open-tasks')['hash'],old)
    def test_portable_session_rebases_paths_without_model(self):
        from workbench.portable import export_session,import_session
        cfg=read_json(ROOT/'workbench.json');cfg['servers']={};cfg['market_enabled']=False
        s=Session.create(self.home,self.workspace,cfg)
        export_session(s,self.root/'export')
        imported=import_session(self.root/'other-home',self.root/'export')
        other=Session(self.root/'other-home',imported)
        self.assertEqual((Path(other.meta['workspace'])/'tasks.json').read_bytes(),(self.workspace/'tasks.json').read_bytes())
        self.assertEqual(import_session(self.root/'other-home',self.root/'export'),imported)
    def test_a_has_no_catalog_loader_or_skill_instructions(self):
        r=ExtendedRuntime.create(self.workspace,ROOT/'policy-hw2.json',self.home/'runs','Copy note',run_id='test')
        r.setup(dict(session_id='s',events_path=str(self.root/'events.jsonl'),skills={},skills_enabled=False,mcp_tools={},servers={},market_enabled=False))
        self.assertNotIn('load_skill',{x['function']['name'] for x in r.tools({'phase':'plan'})})
        self.assertNotIn('Available skills',r.s['messages'][0]['content'])
        with self.assertRaises(ValueError):r.parse_call('load_skill','{"name":"open-tasks"}')
    def test_mcp_policy_denial_happens_before_server_call(self):
        r=ExtendedRuntime.create(self.workspace,ROOT/'policy-hw2.json',self.home/'runs','Read task',run_id='test')
        rule={'effect':'read','paths':{'path':'read'}}
        tool=dict(server='fs',tool='read',rule=rule,schema={'type':'object','properties':{'path':{'type':'string'}}},description='read')
        r.setup(dict(session_id='s',events_path=str(self.root/'events.jsonl'),skills={},skills_enabled=False,mcp_tools={'mcp__fs__read':tool},servers={'fs':{'tools':{'read':rule}}},market_enabled=False))
        r.accept({'tool_calls':[{'id':'x','type':'function','function':{'name':'mcp__fs__read','arguments':'{"path":"../private"}'}}]})
        with patch('workbench.extension.request') as call:r.step();call.assert_not_called()
        self.assertFalse(r.s['calls']['x']['result']['ok'])
        self.assertTrue(any(e['type']=='tool_result' for e in read_events(self.root/'events.jsonl')))
    def test_mcp_read_plan_requires_runtime_evidence(self):
        r=ExtendedRuntime.create(self.workspace,ROOT/'policy-hw2.json',self.home/'runs','Read MCP',run_id='proof')
        rule={'effect':'read','paths':{}}
        tool=dict(server='tracker',tool='read_tasks',rule=rule,schema={'type':'object','properties':{},'additionalProperties':False},description='Read tasks')
        r.setup(dict(session_id='s',events_path=str(self.root/'events.jsonl'),skills={},skills_enabled=False,mcp_tools={'mcp__tracker__read_tasks':tool},servers={'tracker':{'tools':{'read_tasks':rule}}},market_enabled=False))
        task=dict(id='inspect',description='Read MCP',depends_on=[],tools=['mcp__tracker__read_tasks'],result={'kind':'read','paths':[]})
        r.set_plan(dict(goal='Read source',tasks=[task],risks=[],assumptions=[],done_when='Actual MCP result'))
        r.s['status']='wait_plan';r.approve_plan(True)
        with self.assertRaises(ValueError):r.verify_task(r.current_task())
        r.accept({'tool_calls':[{'id':'read-mcp','type':'function','function':{'name':'mcp__tracker__read_tasks','arguments':'{"task_id":"inspect"}'}}]})
        with patch('workbench.extension.request',return_value={'isError':False,'content':[]}):r.step()
        self.assertEqual(r.verify_task(r.current_task()),['read-mcp'])
    def test_truncated_response_keeps_real_usage(self):
        import io
        cfg=read_json(ROOT/'workbench.json');cfg['servers']={};cfg['market_enabled']=False
        s=Session.create(self.home,self.workspace,cfg)
        payload={'choices':[{'finish_reason':'length','message':{'content':'partial'}}],'usage':{'prompt_tokens':23,'completion_tokens':3000}}
        with patch('agent.model.urlopen',return_value=io.BytesIO(json.dumps(payload).encode())):r=s.start('Read note.txt')
        self.assertEqual(r.s['status'],'model_error');self.assertIn('truncated',r.s['error'])
        self.assertEqual(s.stats()['input_tokens'],23);self.assertEqual(s.stats()['output_tokens'],3000)
    def test_real_mcp_discovery_call_and_timeout(self):
        cfg=copy.deepcopy(read_json(ROOT/'workbench.json')['servers']['tracker']);cfg['env']={'TRACKER_SNAPSHOT':str(ROOT/'datasets/tasks.json')}
        self.assertIn('read_tasks',{t['name'] for t in request(cfg,'list')})
        self.assertFalse(request(cfg,'read_tasks')['isError'])
        cfg['timeout']=.15
        with self.assertRaises(Exception):request(cfg,'slow_probe')
    def test_ui_loopback_csrf_and_saved_settings(self):
        from starlette.testclient import TestClient
        from workbench.web import create_app
        with TestClient(create_app(self.home),base_url='http://127.0.0.1') as c:
            self.assertEqual(c.post('/api/action',json={'action':'new'}).status_code,403)
            import re
            token=re.search("const TOKEN='([^']+)'",c.get('/').text)[1]
            r=c.post('/api/action',headers={'x-workbench-token':token},json={'action':'new'})
            self.assertEqual(r.status_code,200)
            sid=r.json()['session'];state=c.get('/api/state?session='+sid).json();self.assertEqual(state['session']['id'],sid)
            self.assertEqual(c.get('/',headers={'host':'evil.example'}).status_code,403)
            tools=c.post('/api/action',headers={'x-workbench-token':token},json={'action':'mcp-discover'}).json()['tools']
            self.assertIn('mcp__tracker__read_tasks',tools)
