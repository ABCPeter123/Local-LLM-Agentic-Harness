import tempfile, unittest, sys, json
from pathlib import Path
from agent import Workspace, digest
from solution_memory import SolutionMemory
from project_runner import Project

class Tests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup);self.root=Path(t.name);self.work=self.root/'work';self.work.mkdir()
        self.test=self.root/'check.py';self.test.write_text('pass')
        self.task={'id':'core','objective':'Implement core clamp','depends':[],'verify_python':str(self.test),'verifier_sha':digest(self.test.read_bytes())}
        self.ws=Workspace(self.work,self.root/'state',True,[sys.executable,str(self.test)],approval=lambda _:False);self.addCleanup(self.ws.db.close)
        self.path=self.root/'state'/'verified.json';self.mem=SolutionMemory(self.path,self.ws,{'core':self.task})
    def receipt(self):
        self.ws.call('write_file',{'path':'core.py','content':'def clamp(x): return x\n'});self.ws.call('verify',{})
        return {'status':'verified','verification':self.ws.verified,'model_calls':2,'tokens':40}
    def test_verified_recall(self):
        self.assertTrue(self.mem.remember(self.task,self.receipt()));self.assertEqual(len(self.mem.retrieve('Import core clamp')),1)
        self.assertEqual(self.mem.retrieve('unrelated database'),[]);self.assertNotIn('def clamp',self.path.read_text())
        self.assertFalse(SolutionMemory(self.path,self.ws,{}).retrieve('core'))
    def test_changed_source_and_verifier(self):
        self.mem.remember(self.task,self.receipt());p=self.work/'core.py';original=p.read_bytes();p.write_text('changed')
        self.assertFalse(self.mem.retrieve('core'));p.write_bytes(original);self.test.write_text('assert False');self.assertFalse(self.mem.retrieve('core'))
    def test_reject_unverified(self):
        r=self.receipt();r['status']='incomplete';self.assertFalse(self.mem.remember(self.task,r));self.assertFalse(self.path.exists())
        r['status']='verified';r['verification']={'exit':0,'hashes':{}};self.assertFalse(self.mem.remember(self.task,r))
    def test_workspace_isolation(self):
        self.mem.remember(self.task,self.receipt());other=self.root/'other';other.mkdir();ws=Workspace(other,self.root/'otherstate');self.addCleanup(ws.db.close)
        with self.assertRaises(ValueError):SolutionMemory(self.path,ws,{'core':self.task}).retrieve('core')
    def test_project_handoff(self):
        manifest=self.root/'project.json';tasks=[{k:v for k,v in self.task.items() if k!='verifier_sha'}, {'id':'report','objective':'Use core clamp in report','depends':['core'],'verify_python':str(self.test)}]
        manifest.write_text(json.dumps({'tasks':tasks}));project=Project(self.work,manifest,self.root);seen=[]
        def runner(ws,task,cp,**kwargs):
            seen.append(kwargs['memory_hints']);name='core.py' if len(seen)==1 else 'report.py';ws.call('write_file',{'path':name,'content':'x=1'});ws.call('verify',{});return {'status':'verified','verification':ws.verified}
        project.run(max_tasks=1,runner=runner,verified_memory=True);r=Project(self.work,manifest,self.root).run(runner=runner,verified_memory=True)
        self.assertFalse(seen[0]);self.assertEqual(seen[1][0]['files'],['core.py']);self.assertTrue(r['tasks']['report']['memory_saved'])

if __name__=='__main__':unittest.main()
