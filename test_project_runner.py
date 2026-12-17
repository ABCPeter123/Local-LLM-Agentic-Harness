import json
import tempfile
import unittest
from pathlib import Path
from project_runner import Project, project_lock


class Tests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup);self.base=Path(temp.name)
        self.work=self.base/'workspace';self.work.mkdir();self.manifest=self.base/'project.json'
        (self.base/'test.py').write_text('pass')
        self.tasks=[{'id':'first','objective':'Create first module','depends':[],'verify_python':'test.py'},
                    {'id':'second','objective':'Use first module','depends':['first'],'verify_python':'test.py'}]
        self.write()

    def write(self):self.manifest.write_text(json.dumps({'tasks':self.tasks}))
    def project(self):return Project(self.work,self.manifest,self.base)

    def test_persistent_order(self):
        seen=[]
        def runner(ws,task,cp,**kwargs):
            seen.append(task);return {'status':'verified','verification':{'exit':0},'model_calls':1}
        p=self.project();self.assertEqual(p.ready(p.load()),['first']);p.run(max_tasks=1,runner=runner)
        p=self.project();self.assertEqual(p.ready(p.load()),['second']);data=p.run(runner=runner)
        self.assertEqual(seen,['Create first module','Use first module']);self.assertEqual(data['tasks']['second']['status'],'verified')

    def test_failure_blocks_dependents_and_retry(self):
        def fail(ws,task,cp,**kwargs):
            cp.write_text(json.dumps({'status':'incomplete','pending':None}));return {'status':'incomplete','verification':{'exit':1}}
        p=self.project();data=p.run(runner=fail);self.assertEqual(data['tasks']['first']['status'],'incomplete');self.assertEqual(p.ready(data),[])
        def repair(ws,task,cp,**kwargs):
            self.assertTrue(kwargs['resume']);self.assertIsNone(kwargs['fallback']);return {'status':'verified','verification':{'exit':0}}
        p.run(max_tasks=1,retry='first',fallback=self.base/'unused.gguf',runner=repair);self.assertEqual(p.ready(p.load()),['second'])

    def test_requires_real_verification(self):
        p=self.project();r=p.run(runner=lambda *a,**k:{'status':'verified'})
        self.assertEqual(r['tasks']['first']['status'],'incomplete')

    def test_cycles_and_unknown_dependencies(self):
        for deps in (['second'],['missing']):
            self.tasks[0]['depends']=deps;self.write()
            with self.assertRaises(ValueError):self.project()

    def test_manifest_and_verifier_change(self):
        p=self.project();p.save(p.load());(self.base/'test.py').write_text('assert True')
        with self.assertRaises(ValueError):self.project().load()

    def test_reject_verifier_inside_workspace(self):
        (self.work/'test.py').write_text('pass');self.tasks[0]['verify_python']='workspace/test.py';self.write()
        with self.assertRaises(ValueError):self.project()

    def test_lock_and_pending_checkpoint(self):
        p=self.project()
        with project_lock(p.lock_state):
            with self.assertRaises(FileExistsError):p.run()
        data=p.load();data['tasks']['first']['status']='interrupted';p.save(data)
        (p.state/'first.json').write_text(json.dumps({'pending':{'tool':'edit_file'}}))
        with self.assertRaises(RuntimeError):p.run(retry='first')

    def test_lock_shared_across_manifests(self):
        p=self.project(); other=self.base/'other.json';other.write_bytes(self.manifest.read_bytes())
        q=Project(self.work,other,self.base)
        self.assertEqual(p.lock_state,q.lock_state)
        with project_lock(p.lock_state):
            with self.assertRaises(FileExistsError):q.run()

if __name__=='__main__':unittest.main()
