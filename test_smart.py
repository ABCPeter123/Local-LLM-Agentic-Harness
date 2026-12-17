import unittest,tempfile,sys
from pathlib import Path
from agent import Agent,Workspace
from test_agent import Fake,call
from smart_context import prepare
from evaluate_v6 import CASES

class SmartTests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup);base=Path(t.name);self.root=base/'repo';self.root.mkdir();self.state=base/'state';self.ws=Workspace(self.root,self.state,True,approval=lambda _:False);self.addCleanup(self.ws.db.close)
    def agent(self,responses,task='task'):
        return Agent(Fake(responses),self.ws,task,self.state/'c.json',smart=True)
    def test_empty(self):
        a=self.agent([], 'Implement graph.py');self.assertIn('no accessible files',a.prefix[-1]['content']);self.assertNotIn('recall',[t['function']['name'] for t in a.tools]);self.assertIn('write_file',[t['function']['name'] for t in a.tools])
    def test_memory_available(self):
        self.ws.db.execute('insert into notes values (?)',('example',));a=self.agent([]);self.assertIn('recall',[t['function']['name'] for t in a.tools])
    def test_prefetch_edit(self):
        (self.root/'pricing.py').write_text('def subtotal(x):\n    return x\n');a=self.agent([call('edit_file',path='pricing.py',old='return x',new='return x+1'),{'content':'done'}],'Fix pricing.subtotal');r=a.run();self.assertEqual(r['prefetched_files'],['pricing.py']);self.assertIn('return x+1',(self.root/'pricing.py').read_text());self.assertEqual(r['model_calls'],2)
    def test_stale_prefetch(self):
        p=self.root/'pricing.py';p.write_text('x=1');a=self.agent([],'Fix pricing.py');p.write_text('x=2');self.assertIn('ERROR',self.ws.call('edit_file',{'path':'pricing.py','old':'2','new':'3'}))
    def test_secrets_and_large(self):
        (self.root/'.env').write_text('secret');(self.root/'pricing.py').write_text('x=1\n'*80);source,names=prepare(self.ws,'pricing .env');self.assertEqual(names,[]);self.assertNotIn('secret',source)
    def test_incomplete_plan(self):
        self.ws.verify_argv=[sys.executable,'-c','pass'];a=self.agent([call('set_plan',steps=['first','second'],completed=1),{'content':'done'},{'content':'done'},{'content':'done'}]);r=a.run();self.assertEqual(r['status'],'incomplete');self.assertIsNone(r['verification'])
    def test_plan_completed(self):
        self.ws.verify_argv=[sys.executable,'-c','pass'];a=self.agent([call('set_plan',steps=['first','second'],completed=1),{'content':'done'},call('set_plan',steps=['first','second'],completed=2),{'content':'done'}]);self.assertEqual(a.run()['status'],'verified')
    def test_resume_clears_hash(self):
        (self.root/'pricing.py').write_text('x=1');a=self.agent([],'pricing.py');a.save();b=self.agent([],'pricing.py');b.restore();self.assertFalse(self.ws.read_hash)
    def test_unshown_source_not_authorized(self):
        (self.root/'pricing.py').write_text('x=1');_,names=prepare(self.ws,'pricing.py',max_chars=1);self.assertEqual(names,[]);self.assertFalse(self.ws.read_hash)
    def test_equivalent_listing(self):
        a=self.agent([call('list_files'),call('list_files',path='.'),{'content':'done'}]);self.assertEqual(a.run()['duplicate_queries_avoided'],1)
    def test_fixture_syntax(self):
        for _,_,files,test in CASES:
            compile(test,'test','exec')
            for name,content in files.items():compile(content,name,'exec')
if __name__=='__main__':unittest.main()
