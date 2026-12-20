import tempfile
import unittest
from pathlib import Path
from developer_lab import CandidateWorkspace, run_trial, check, write_snapshot, changes
from smart_context import prepare
from agent import Workspace
from developer_test_fixtures import broken_readiness_files

HERE=Path(__file__).resolve().parent

class Tests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup);self.root=Path(t.name)
    def test_explicit_source_outranks_noise(self):
        work=self.root/'work';work.mkdir()
        (work/'pricing.py').write_text('x=1\n'*80+'def subtotal(value):\n    return value\n')
        for i in range(12):
            (work/f'test_pricing_{i}.py').write_text('def subtotal():\n    return "pricing subtotal calculate amount invoice precision rounding"\n')
        ws=Workspace(work,self.root/'state',True);self.addCleanup(ws.db.close)
        source,names=prepare(ws,'Fix pricing.subtotal for invoice amount precision rounding',max_chars=1000)
        self.assertEqual(names[0],'pricing.py');self.assertIn('complete symbol subtotal',source)

    def test_named_edit_target_outranks_dependency(self):
        work=self.root/'work';work.mkdir()
        (work/'dashboard.py').write_text('def render():\n    return 1\n',encoding='utf8')
        (work/'runner.py').write_text('class Project:\n    def ready(self):\n        return []\n',encoding='utf8')
        ws=Workspace(work,self.root/'state',True);self.addCleanup(ws.db.close)
        _,names=prepare(ws,'Edit only DASHBOARD.py. Use runner.Project.ready for status.')
        self.assertEqual(names[0],'dashboard.py')
    def test_multi_file_gate(self):
        files=broken_readiness_files(HERE);driver=self.root/'pinned.py';driver.write_bytes(files['developer_checks.py']);baseline=self.root/'baseline';write_snapshot(baseline,files)
        self.assertEqual(check(driver,'project-readiness','acceptance',baseline)['exit'],1)
        def runner(ws,task,cp,**kw):
            ws.call('read_file',{'path':'project_runner.py'});r=ws.call('edit_file',{'path':'project_runner.py','old':"        rows=data['tasks']\n        audit_path=",'new':"        rows=data['tasks']\n        if any(row['status']=='running' for row in rows.values()):return []\n        audit_path="});self.assertIn('Written',r)
            ws.call('read_file',{'path':'project_dashboard.py'});r=ws.call('edit_file',{'path':'project_dashboard.py','old':"        elif status=='pending' and any(rows[d]['status']!='verified' for d in t['depends']):status='blocked'",'new':"        elif status=='pending':status='ready' if name in project.ready(data) else 'blocked'"});self.assertIn('Written',r)
            self.assertIn('restricted',ws.call('edit_file',{'path':'developer_checks.py','old':'x','new':'y'}))
            return {'status':'verified','model_calls':2}
        r=run_trial(self.root,files,driver,'project-readiness','fast',self.root,8081,15,runner=runner);self.assertEqual(r['status'],'proposal_ready',r);self.assertEqual(r['changed_files'],['project_dashboard.py','project_runner.py']);self.assertEqual(set(r['candidate_sha']),set(r['changed_files']));self.assertEqual(changes(baseline,files),[])
        patch=Path(r['patch']).read_text();self.assertIn('+++ b/project_runner.py',patch);self.assertIn('+++ b/project_dashboard.py',patch)
        def partial(ws,*a,**kw):
            p=ws.root/'project_runner.py';p.write_text(p.read_text()+'\n# incomplete\n');return {'status':'verified'}
        other=self.root/'other';other.mkdir();r=run_trial(other,files,driver,'project-readiness','fast',self.root,8081,10,runner=partial);self.assertEqual(r['status'],'rejected');self.assertIn('exactly',r['reason'])

if __name__=='__main__':unittest.main()
