import contextlib
import json
import tempfile
import unittest
from pathlib import Path
from agent import Workspace
from developer_lab import run_trial, write_snapshot, check, STAGES
from orchestrator import run_staged
from smart_context import prepare
from test_agent import Fake, call
from developer_test_fixtures import broken_readiness_files

HERE=Path(__file__).resolve().parent


class Tests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup);self.base=Path(t.name)
        self.files=broken_readiness_files(HERE)
        self.driver=self.base/'pinned.py';self.driver.write_bytes(self.files['developer_checks.py'])

    def test_actual_target_excerpts(self):
        work=self.base/'work';write_snapshot(work,self.files)
        ws=Workspace(work,self.base/'state',True);self.addCleanup(ws.db.close)
        for _,target,objective in STAGES['project-readiness']:
            source,names=prepare(ws,objective)
            self.assertEqual(names[0],target)
            if target=='project_runner.py':
                self.assertIn('complete symbol Project.ready',source);self.assertIn('def ready(self,data)',source)
            else:
                self.assertIn('symbol prefix; remaining lines omitted render',source);self.assertIn("elif status=='pending'",source)
            self.assertIn(str(work/target),ws.read_hash)

    def test_staged_candidate(self):
        seen=[]
        def runner(ws,goal,cp,**kw):
            self.assertEqual(len(ws.allowed),1);target=next(iter(ws.allowed));seen.append(target)
            ws.call('read_file',{'path':target})
            if target=='project_runner.py':
                old="        rows=data['tasks']\n        audit_path="
                new="        rows=data['tasks']\n        if any(r['status']=='running' for r in rows.values()):return []\n        audit_path="
            else:
                old="        elif status=='pending' and any(rows[d]['status']!='verified' for d in t['depends']):status='blocked'"
                new="        elif status=='pending':status='ready' if name in project.ready(data) else 'blocked'"
                self.assertIn('restricted',ws.call('edit_file',{'path':'project_runner.py','old':'import json','new':'import json\n# wrong scope'}))
            self.assertIn('Written',ws.call('edit_file',{'path':target,'old':old,'new':new}))
            return {'status':'verified','model_calls':2,'tokens':100}
        r=run_trial(self.base,self.files,self.driver,'project-readiness','staged',self.base,8081,30,runner=runner)
        self.assertEqual(r['status'],'proposal_ready',r);self.assertEqual(seen,['project_runner.py','project_dashboard.py'])
        self.assertEqual(r['model_calls'],4);self.assertEqual(r['tokens'],200)
        self.assertTrue(all(s['independent_check']['exit']==0 for s in r['stages']))
        self.assertEqual(r['independent_check']['exit'],0)

    def test_stage_failure_stops_next_stage_and_preserves_counts(self):
        seen=[]
        def runner(ws,goal,cp,**kw):
            seen.append(goal);cp.write_text(json.dumps({'api_calls':5,'tokens':241,'pending':None}))
            p=ws.root/'project_runner.py';p.write_text(p.read_text()+'\n# incomplete\n')
            return {'status':'interrupted','answer':'simulated timeout'}
        r=run_trial(self.base,self.files,self.driver,'project-readiness','staged',self.base,8081,30,runner=runner)
        self.assertEqual(r['status'],'rejected');self.assertEqual(len(seen),1);self.assertEqual(r['model_calls'],5);self.assertEqual(r['tokens'],241)
        self.assertIn('failed',r['reason'])

    def test_interruption_returns_counters(self):
        work=self.base/'work';work.mkdir();ws=Workspace(work,self.base/'state',True);self.addCleanup(ws.db.close)
        cp=self.base/'state'/'cp.json'
        class Failing(Fake):
            def request(self,path,data=None,timeout=300):
                if path=='/v1/chat/completions' and not self.responses:raise TimeoutError('simulated timeout')
                return super().request(path,data,timeout)
        @contextlib.contextmanager
        def server(*a,**k):yield Failing([call('list_files')])
        r=run_staged(ws,'inspect',cp,root=self.base,server_factory=server,wrap_api=lambda a,b:a)
        self.assertEqual(r['status'],'interrupted');self.assertGreaterEqual(r['model_calls'],1)
        self.assertEqual(r['model_calls'],json.loads(cp.read_text())['api_calls'])

if __name__=='__main__':unittest.main()
