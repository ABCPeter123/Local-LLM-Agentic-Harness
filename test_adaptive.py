import tempfile, unittest, json, sys
from pathlib import Path
from agent import Agent, Workspace
from engine import validate_model,command,EXE,BASE
from test_agent import Fake,call
from evaluate import QUICK_CASES, RETRIEVAL_CASE
from unittest.mock import patch

class AdaptiveTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.base=Path(self.temp.name);self.root=self.base/'repo';self.root.mkdir();self.state=self.base/'state';self.ws=Workspace(self.root,self.state,True,approval=lambda _:False);self.addCleanup(self.ws.db.close)
    def test_rank(self):
        (self.root/'a.py').write_text('def irrelevant(): pass');(self.root/'payments.py').write_text('def settle_invoice(): pass');(self.root/'.env').write_text('settle_invoice secret');idx=self.ws.repo_index();self.assertEqual(idx.rank('settle invoice')[0][1],'payments.py');self.assertNotIn('.env',idx.docs);self.assertIn('settle_invoice',idx.locate('settle invoice'))
    def test_index_after_edit(self):
        self.ws.repo_index();self.ws.call('write_file',{'path':'new.py','content':'def remarkable_function(): pass'});self.assertIn('new.py',self.ws.repo_index().docs)
    def test_plan_checkpoint(self):
        self.ws.call('set_plan',{'steps':['inspect','verify'],'completed':1});a=Agent(Fake([]),self.ws,'task',self.state/'checkpoint.json');a.save();self.ws.plan=[];a.restore();self.assertEqual(self.ws.plan,['inspect','verify']);self.assertEqual(self.ws.plan_completed,1);self.assertIn('ERROR',self.ws.call('set_plan',{'steps':['one'],'completed':1}))
    def test_duplicate(self):
        a=Agent(Fake([call('list_files'),call('list_files'),{'content':'done'}]),self.ws,'task',self.state/'c.json');r=a.run();self.assertEqual(r['duplicate_queries_avoided'],1)
    def test_adaptive_thinking(self):
        a=Agent(Fake([]),self.ws,'task',self.state/'c.json');a.stalls=3;a.maybe_escalate();self.assertTrue(a.payload()['chat_template_kwargs']['enable_thinking']);self.assertEqual(a.escalations,1);self.assertEqual(a.think_turns,2);a.think_turns=0;a.ws.failure_count=4;a.maybe_escalate();self.assertEqual(a.escalations,2);a.think_turns=0;a.stalls=10;a.maybe_escalate();self.assertEqual(a.escalations,2)
    def test_live_loop_reasoning_switch(self):
        class Recording(Fake):
            def __init__(self,responses):super().__init__(responses);self.flags=[]
            def request(self,path,data=None,timeout=0):
                if path=='/v1/chat/completions':self.flags.append(data['chat_template_kwargs']['enable_thinking'])
                return super().request(path,data,timeout)
        api=Recording([call('search',query='no match'),call('search',query='no match'),call('search',query='no match'),{'content':'done'}]);a=Agent(api,self.ws,'task',self.state/'c.json');r=a.run();self.assertEqual(api.flags,[False,False,False,True]);self.assertEqual(r['reasoning_escalations'],1)
    def test_control(self):
        a=Agent(Fake([]),self.ws,'task',self.state/'c.json',adaptive=False);a.stalls=9;a.maybe_escalate();self.assertFalse(a.payload()['chat_template_kwargs']['enable_thinking']);self.assertNotIn('locate',[t['function']['name'] for t in a.tools]);self.assertEqual(len(a.prefix),2)
    def test_failure_output(self):
        self.ws.verify_argv=[sys.executable,'-c','raise AssertionError("specific failure")'];self.ws.call('verify',{});self.assertIn('specific failure',self.ws.verified['output']);self.assertEqual(self.ws.failure_count,1)
    def test_fallback_command(self):
        model=self.base/'reason.gguf';model.write_bytes(b'GGUF');exe=self.base/EXE;exe.parent.mkdir(parents=True);exe.touch()
        self.assertEqual(validate_model(self.base,model),model)
        with patch('engine.u.device_for',return_value='CUDA0'):
            cmd=command(self.base,8081,' '.join(BASE)+' --spec-type draft-mtp --spec-draft-n-max',depth=0,model=model,layers=0)
        self.assertEqual(cmd[cmd.index('--gpu-layers')+1],'0');self.assertNotIn('draft-mtp',cmd)
        model.write_bytes(b'bad');self.assertRaises(ValueError,validate_model,self.base,model)
    def test_fixtures(self):
        for _,_,files,test in QUICK_CASES:
            compile(test,'test','exec')
            for name,content in files.items():
                if name.endswith('.py'):compile(content,name,'exec')
if __name__=='__main__':unittest.main()
