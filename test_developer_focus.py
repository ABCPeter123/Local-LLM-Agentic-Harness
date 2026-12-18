import contextlib
import json
import tempfile
import unittest
from pathlib import Path
from agent import Agent
from developer_lab import CandidateWorkspace, check, write_snapshot, STAGES, run_trial
from repair_context import focus
from orchestrator import run_staged
from test_agent import Fake, call
import sys

HERE=Path(__file__).resolve().parent

def broken_readiness_files():
    files={p.name:p.read_bytes() for p in HERE.glob('*.py')}
    runner=files['project_runner.py'].decode()
    runner=runner.replace("        if any(row['status']=='running' for row in rows.values()):return []\n","",1)
    dashboard=files['project_dashboard.py'].decode().replace(
        "        elif status=='pending':status='ready' if name in ready else 'blocked'",
        "        elif status=='pending' and any(rows[d]['status']!='verified' for d in t['depends']):status='blocked'")
    files['project_runner.py']=runner.encode()
    files['project_dashboard.py']=dashboard.encode()
    return files

class Tests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup);self.base=Path(tmp.name)
        self.work=self.base/'work';self.work.mkdir()
        self.src=self.work/'target.py';self.src.write_text('x=0\n'*80+'def value():\n    return 1\n')
        (self.work/'unrelated.py').write_text('def value():\n    return 999\n')
        self.check=self.base/'check.py';self.check.write_text('import sys\nsys.path.insert(0,'+repr(str(self.work))+')\nfrom target import value\nassert value()==2, "expected 2"\n')
        self.ws=CandidateWorkspace(self.work,self.base/'state','target.py',[sys.executable,str(self.check)])
        self.addCleanup(self.ws.db.close);self.cp=self.ws.state/'cp.json'
        self.task='Edit target.value in target.py; return 2, not 1.'
    def test_focus_external_assertion(self):
        a=Agent(Fake([]),self.ws,self.task,self.cp,smart=True)
        a.groups=[[{'role':'user','content':'obsolete approach'}]]
        self.ws.call('verify',{});self.assertTrue(focus(a))
        payload=a.payload();text=json.dumps(payload['messages'])
        self.assertIn('complete symbol value',text);self.assertIn('return 1',text);self.assertIn('expected 2',text)
        self.assertNotIn('obsolete approach',text);self.assertNotIn('return 999',text)
        self.assertIn(str(self.src),self.ws.read_hash);self.assertNotIn('search',[t['function']['name'] for t in payload['tools']])
    def test_first_failed_check_focuses_and_reuses_exact_revision(self):
        a=Agent(Fake([call('edit_file',path='target.py',old='return 1',new='return 3'),call('edit_file',path='target.py',old='return 3',new='return 2')]),self.ws,self.task,self.cp,steps=2,smart=True)
        a.focus_first_failure=True;a.auto_verify=True;a.accept_test_pass=True
        r=a.run();self.assertEqual(r['status'],'verified',r);self.assertEqual(r['model_calls'],2);self.assertEqual(r['focus_resets'],1)
    def test_focus_does_not_authorize_unrelated_source(self):
        a=Agent(Fake([]),self.ws,self.task,self.cp,smart=True)
        self.ws.call('verify',{});focus(a)
        self.assertNotIn(str(self.work/'unrelated.py'),self.ws.read_hash)
        self.assertIn('restricted',self.ws.call('edit_file',{'path':'unrelated.py','old':'999','new':'1'}))
    def test_diagnostic_reports_all_scenarios(self):
        files=broken_readiness_files();base=self.base/'baseline';write_snapshot(base,files)
        driver=self.base/'driver.py';driver.write_bytes(files['developer_checks.py'])
        r=check(driver,'project-readiness','acceptance',base);self.assertEqual(r['exit'],1)
        for label in ('Initially pending','First task running','First task verified','expected','got'):
            self.assertIn(label,r['output'])
        self.assertNotIn('<td>',r['output'])
    def test_staged_adaptive_preserves_independent_gate(self):
        files=broken_readiness_files()
        driver=self.base/'driver.py';driver.write_bytes(files['developer_checks.py'])
        fallback=self.base/'model.gguf';fallback.write_bytes(b'GGUF')
        seen=[]
        def runner(ws,goal,cp,**kw):
            self.assertTrue(kw['advisor']);self.assertEqual(kw['fallback'],fallback)
            self.assertTrue(kw['focus_first_failure']);self.assertEqual(kw['deep_steps'],0)
            target=next(iter(ws.allowed));seen.append(target);ws.call('read_file',{'path':target})
            if target=='project_runner.py':
                old="        rows=data['tasks']\n        audit_path="
                new="        rows=data['tasks']\n        if any(row['status']=='running' for row in rows.values()):return []\n        audit_path="
            else:
                old="        elif status=='pending' and any(rows[d]['status']!='verified' for d in t['depends']):status='blocked'"
                new="        elif status=='pending':status='ready' if name in ready else 'blocked'"
            self.assertIn('Written',ws.call('edit_file',{'path':target,'old':old,'new':new}))
            return {'status':'verified','model_calls':1,'tokens':50}
        r=run_trial(self.base,files,driver,'project-readiness','staged-adaptive',self.base,8081,120,fallback,runner)
        self.assertEqual(r['status'],'proposal_ready',r);self.assertEqual(seen,['project_runner.py','project_dashboard.py'])
        self.assertTrue(all(s['independent_check']['exit']==0 for s in r['stages']))
    def test_second_stage_mentions_dependency_method(self):
        from smart_context import prepare
        files={p.name:p.read_bytes() for p in HERE.glob('*.py')};base=self.base/'candidate';write_snapshot(base,files)
        ws=CandidateWorkspace(base,self.base/'scope','project_dashboard.py',None);self.addCleanup(ws.db.close)
        text,names=prepare(ws,STAGES['project-readiness'][1][2]);self.assertIn('project_dashboard.py',names)
        self.assertIn('project_runner.py',names);self.assertIn('complete symbol Project.ready',text)

if __name__=='__main__':unittest.main()
