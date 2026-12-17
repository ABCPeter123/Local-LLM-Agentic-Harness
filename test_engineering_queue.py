import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from engineering_queue import init_queue,run_queue,load,save
from engineering_demo import prepare_demo


class Tests(unittest.TestCase):
    def setUp(self):
        if not shutil.which('git'):self.skipTest('git unavailable')
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup);self.base=Path(tmp.name);self.source=self.base/'source';self.source.mkdir();self.root=self.base/'root';self.root.mkdir();self.q=self.root/'engineering-queues'/'trial';self.tests=self.base/'checks';self.tests.mkdir()
        (self.source/'core.py').write_text('def one(): return 1\n');(self.source/'unchanged.py').write_text('x=1\n')
        def git(*args):return subprocess.run(['git','-C',str(self.source),*args],check=True,capture_output=True)
        git('init');git('config','user.name','Test');git('config','user.email','test@example.invalid');git('add','.');git('commit','-m','baseline')
        self.model=self.root/'model.gguf';self.model.write_bytes(b'GGUF')
        (self.tests/'reg.py').write_text('from core import one\nassert one()==1\n')
        (self.tests/'first.py').write_text('from extra import two\nassert two()==2\n')
        (self.tests/'second.py').write_text('from extra import two,three\nassert two()==2 and three()==3\n')
        self.manifest=self.tests/'manifest.json';self.spec={'regression':'reg.py','tasks':[{'id':'first','objective':'Create extra.py with two()','depends':[],'files':['extra.py'],'route':'fast','verify_python':'first.py'},{'id':'second','objective':'Implement extra.three','depends':['first'],'files':['extra.py'],'route':'compact','verify_python':'second.py'}]};save(self.manifest,self.spec)
    def init(self):return init_queue(self.source,self.manifest,self.q,self.root)
    def run(self, result=None):return super().run(result)
    def step(self,runner,max_tasks=4):return run_queue(self.q,self.root,self.model,budget=30,max_tasks=max_tasks,runner=runner)
    def reference(self,ws,goal,cp,**kw):
        if 'Create' in goal:
            self.assertIn('restricted',ws.call('write_file',{'path':'evil.py','content':'pass'}))
            self.assertIn('Written',ws.call('write_file',{'path':'extra.py','content':'def two(): return 2\n'}))
        else:
            self.assertTrue(kw['larger_only']);self.assertTrue(ws.compact_context);self.assertEqual((ws.root/'extra.py').read_text(),'def two(): return 2\n');ws.call('read_file',{'path':'extra.py'});self.assertIn('Written',ws.call('edit_file',{'path':'extra.py','old':'def two(): return 2','new':'def two(): return 2\ndef three(): return 3'}))
        return {'status':'verified','model_calls':1,'tokens':10}
    def test_resume_dependency_and_cumulative_patch(self):
        self.init();(self.source/'core.py').write_text('dirty')
        a=self.step(self.reference,1);self.assertEqual(a['accepted'],['first']);self.assertEqual(a['rows']['second']['status'],'pending')
        b=self.step(self.reference);self.assertEqual(b['accepted'],['first','second']);self.assertEqual(b['head'],'candidate-second')
        self.assertEqual((self.source/'core.py').read_text(),'dirty');self.assertFalse((self.source/'extra.py').exists())
        patch=(self.q/'proposal.patch').read_text();self.assertIn('--- /dev/null',patch);self.assertIn('+def three(): return 3',patch)
        subprocess.run(['git','-C',str(self.source),'apply','--check',str(self.q/'proposal.patch')],check=True,capture_output=True)
    def test_reject_regression_and_keep_accepted_head(self):
        self.init();self.step(self.reference,1)
        def wrong(ws,*a,**kw):
            ws.call('read_file',{'path':'extra.py'});ws.call('edit_file',{'path':'extra.py','old':'def two(): return 2','new':'def two(): return 0\ndef three(): return 3'});return {'status':'verified'}
        b=self.step(wrong);self.assertEqual(b['accepted'],['first']);self.assertEqual(b['rows']['second']['status'],'rejected');self.assertIn('CHECK first',b['rows']['second']['check']['output']);self.assertNotIn('def three',(self.q/'proposal.patch').read_text())
    def test_pinned_checks_and_interruption(self):
        self.init()
        def broken(ws,goal,cp,**kw):save(cp,{'pending':{'tool':'write_file'},'api_calls':3,'tokens':15});return {'status':'interrupted'}
        b=self.step(broken);self.assertEqual(b['rows']['first']['status'],'interrupted');self.assertEqual(b['rows']['first']['model_calls'],3);self.assertEqual(b['rows']['second']['status'],'pending')
        with self.assertRaisesRegex(RuntimeError,'Unresolved'):self.step(self.reference)
    def test_contract_and_pinned_tamper(self):
        self.spec['tasks'][0]['depends']=['second'];save(self.manifest,self.spec)
        with self.assertRaisesRegex(ValueError,'cycle'):self.init()
        self.spec['tasks'][0]['depends']=[];save(self.manifest,self.spec);self.init();(self.q/'checks'/'first.py').write_text('pass')
        with self.assertRaisesRegex(ValueError,'Snapshot changed'):self.step(self.reference)
    def test_retry_preserves_accepted_head_and_failed_candidate(self):
        self.init();self.step(self.reference,1)
        def timed_out(ws,goal,cp,**kw):
            ws.call('read_file',{'path':'extra.py'});ws.call('edit_file',{'path':'extra.py','old':'def two(): return 2','new':'def two(): return 0'})
            save(cp,{'pending':None,'root':str(ws.root),'api_calls':6,'tokens':669,'verified':{'exit':1,'output':'expected two()==2'}})
            return {'status':'interrupted','answer':'timed out'}
        a=self.step(timed_out);self.assertEqual(a['head'],'candidate-first')
        def repair(ws,goal,cp,**kw):
            self.assertEqual(ws.root.name,'candidate-second.retry-2');self.assertEqual((ws.root/'extra.py').read_text(),'def two(): return 2\n')
            self.assertNotIn('larger_only',kw);self.assertIn('expected two()==2',goal);self.assertIn('assert two()==2 and three()==3',goal)
            ws.call('read_file',{'path':'extra.py'});self.assertIn('Written',ws.call('edit_file',{'path':'extra.py','old':'def two(): return 2','new':'def two(): return 2\ndef three(): return 3'}))
            return {'status':'verified','model_calls':2}
        b=run_queue(self.q,self.root,budget=30,max_tasks=1,runner=repair,retry='second',retry_route='fast')
        self.assertEqual(b['accepted'],['first','second']);self.assertEqual(b['head'],'candidate-second.retry-2');self.assertEqual(b['rows']['second']['history'][0]['model_calls'],6)
        self.assertEqual((self.q/'candidate-second'/'extra.py').read_text(),'def two(): return 0\n')
        c=self.step(lambda *a,**k:self.fail('already accepted'));self.assertEqual(c['accepted'],b['accepted'])
    def test_retry_refuses_pending_checkpoint(self):
        self.init()
        def broken(ws,goal,cp,**kw):
            save(cp,{'pending':{'tool':'write_file'}});return {'status':'interrupted'}
        self.step(broken)
        with self.assertRaisesRegex(RuntimeError,'Unresolved checkpoint'):
            run_queue(self.q,self.root,self.model,budget=30,runner=self.reference,retry='first')
        self.assertEqual(load(self.q/'state.json')['rows']['first']['status'],'interrupted')
        self.assertFalse((self.q/'candidate-first.retry-2').exists())

    def test_demo_contract(self):
        p=prepare_demo(self.base/'demo');spec=load(p);self.assertEqual([t['id'] for t in spec['tasks']],['metrics','dashboard']);self.assertEqual(spec['tasks'][1]['depends'],['metrics'])
        for f in p.parent.glob('*.py'):compile(f.read_bytes(),str(f),'exec')

if __name__=='__main__':unittest.main()
