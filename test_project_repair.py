import json
import tempfile
import unittest
from pathlib import Path
from project_runner import Project
from project_audit import audit, mark_dirty
from project_repair import repair
from project_dashboard import render


class Tests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup);self.base=Path(t.name)
        self.work=self.base/'work';self.work.mkdir()
        self.a=self.work/'a.txt';self.b=self.work/'b.txt'
        self.a.write_text('broken');self.b.write_text('ok')
        tasks=[]
        for key in ('a','b','c'):
            p=self.base/(key+'_check.py');p.write_text('from pathlib import Path\nassert Path('+repr(key+'.txt')+').read_text()=="ok"\n')
            tasks.append({'id':key,'objective':'Preserve '+key,'depends':[] if key=='a' else ['a'],'verify_python':p.name})
        manifest=self.base/'project.json';manifest.write_text(json.dumps({'tasks':tasks}));self.project=Project(self.work,manifest,self.base)
        data=self.project.load();data['tasks']['a']['status']='verified';data['tasks']['b']['status']='verified';self.project.save(data)

    def test_repairs_and_rechecks_all(self):
        before=self.project.load()
        def runner(ws,task,cp,**kwargs):
            self.assertEqual(json.loads((self.project.state/'audit.json').read_text())['status'],'checking')
            self.assertIn('Preserve a',task);self.assertIn('AssertionError',task)
            self.assertTrue(kwargs['accept_test_pass']);self.a.write_text('ok')
            return {'status':'verified','model_calls':2}
        result=repair(self.project,runner=runner)
        self.assertEqual(result['status'],'restored');self.assertEqual(self.project.load(),before)
        self.assertEqual(self.project.ready(before),['c']);self.assertEqual(len(result['audit']['checks']),2)
        self.assertIn('Latest regression repair',render(self.project,self.project.state/'dashboard.html').read_text())

    def test_new_regression_stays_blocked(self):
        def runner(*args,**kwargs):
            self.a.write_text('ok');self.b.write_text('broken');return {'status':'verified'}
        self.assertEqual(repair(self.project,runner=runner)['status'],'incomplete')
        self.assertEqual(self.project.ready(self.project.load()),[])

    def test_no_regression_no_model(self):
        self.a.write_text('ok')
        self.assertEqual(repair(self.project,runner=lambda *a,**k:self.fail('inference'))['status'],'no_regression')

    def test_pending_repair_blocks_other_tasks(self):
        def runner(ws,task,cp,**kw):
            cp.write_text(json.dumps({'pending':{'tool':'edit_file'}}));return {'status':'interrupted'}
        result=repair(self.project,runner=runner)
        self.assertTrue(result['pending']);self.assertEqual(self.project.ready(self.project.load()),[])
        with self.assertRaises(RuntimeError):self.project.run(runner=lambda *a,**k:self.fail('inference'))
        with self.assertRaises(RuntimeError):repair(self.project)

    def test_checking_blocks_ready(self):
        self.a.write_text('ok');data=self.project.load();audit(self.project,data)
        self.assertEqual(self.project.ready(data),['c']);mark_dirty(self.project);self.assertEqual(self.project.ready(data),[])

    def test_pending_task_blocks_repair(self):
        (self.project.state/'c.json').write_text(json.dumps({'pending':{'tool':'verify'}}))
        with self.assertRaises(RuntimeError):repair(self.project)

if __name__=='__main__':unittest.main()
