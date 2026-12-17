import contextlib,json,tempfile,unittest,sys
from pathlib import Path
from agent import Agent,Workspace
from advisor import consult,evidence
from orchestrator import run_staged
from test_agent import Fake,call


class Tests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup);self.root=Path(tmp.name)
        self.work=self.root/'work';self.work.mkdir();self.state=self.root/'state'
        self.ws=Workspace(self.work,self.state,True,approval=lambda _:False);self.addCleanup(self.ws.db.close)
        self.model=self.root/'model.gguf';self.model.write_bytes(b'GGUF');self.cp=self.state/'cp.json'

    def run_route(self,factory,**kwargs):
        return run_staged(self.ws,'fix answer.py',self.cp,root=self.root,fallback=self.model,
                          server_factory=factory,wrap_api=lambda api,deadline:api,**kwargs)

    def test_fresh_bounded_source(self):
        p=self.work/'answer.py';p.write_text('answer = 41');(self.work/'.env').write_text('answer secret sentinel')
        a=Agent(None,self.ws,'fix answer.py',self.cp,smart=True);before=dict(self.ws.read_hash)
        p.write_text('answer = 42');self.ws.index_dirty=True
        data=evidence(a);text=json.dumps(data)
        self.assertIn('answer = 42',text);self.assertNotIn('answer = 41',text);self.assertNotIn('secret sentinel',text)
        self.assertEqual(self.ws.read_hash,before);self.assertLessEqual(sum(map(len,data['source'])),1600)

    def test_advice_is_read_only(self):
        a=Agent(None,self.ws,'fix answer.py',self.cp)
        class API:
            def request(inner,path,data,timeout):
                self.assertNotIn('tools',data);self.assertEqual(data['max_tokens'],192)
                self.assertEqual(timeout,90);self.assertFalse(data['chat_template_kwargs']['enable_thinking'])
                return {'choices':[{'message':{'content':'{"advice":"Fix boundary conditions."}'},'finish_reason':'stop'}],'usage':{'completion_tokens':10}}
        r=consult(API(),a);self.assertEqual(r['status'],'advised');self.assertEqual(r['tokens'],10)
        self.assertFalse(self.ws.changed)

    def test_reject_partial_or_tool_response(self):
        a=Agent(None,self.ws,'fix answer.py',self.cp)
        for finish,msg in [('length',{'content':'partial'}),('stop',call('write_file',path='answer.py',content='bad'))]:
            class API:
                def request(self,*args,**kwargs):return {'choices':[{'message':msg,'finish_reason':finish}]}
            self.assertEqual(consult(API(),a)['status'],'advisor_failed')
        self.assertFalse((self.work/'answer.py').exists())

    def test_advisor_first_handoff(self):
        starts=[];active=[]
        self.ws.verify_argv=[sys.executable,'-c','from pathlib import Path; assert Path("answer.py").read_text()=="answer = 42"']
        class Executor(Fake):
            def request(inner,path,data=None,timeout=0):
                if path=='/v1/chat/completions':self.assertIn('Use answer = 42',json.dumps(data['messages']))
                return super().request(path,data,timeout)
        @contextlib.contextmanager
        def factory(*args,**kw):
            self.assertFalse(active);active.append(1);starts.append((kw['model'],kw['depth']))
            try:
                if kw['model']:
                    self.assertEqual(kw['config'],{'--reasoning-budget':'0'})
                    yield Fake([{'content':'{"advice":"Use answer = 42"}'}])
                else:yield Executor([call('write_file',path='answer.py',content='answer = 42'),{'content':'done'}])
            finally:active.pop()
        r=self.run_route(factory,advisor_first=True)
        self.assertEqual(r['status'],'verified');self.assertEqual(starts,[(self.model,2),(None,2)])
        self.assertEqual([x['stage'] for x in r['stages']],['advisor','repair']);self.assertEqual(r['model_calls'],3)
        self.assertIn('Use answer = 42',self.cp.read_text())

    def test_no_advisor_when_fast_succeeds(self):
        starts=[]
        @contextlib.contextmanager
        def factory(*args,**kw):
            starts.append(kw['model']);yield Fake([{'content':'done'}])
        r=self.run_route(factory,advisor=True);self.assertEqual(r['status'],'completed_unverified');self.assertEqual(starts,[None])

    def test_advisor_failure_does_not_execute_tools(self):
        @contextlib.contextmanager
        def factory(*args,**kw):
            if kw['model']:yield Fake([call('write_file',path='answer.py',content='bad')])
            else:yield Fake([{'content':'done'}])
        r=self.run_route(factory,advisor_first=True);self.assertEqual(r['status'],'completed_unverified')
        self.assertEqual(r['stages'][0]['status'],'advisor_failed');self.assertFalse((self.work/'answer.py').exists())

if __name__=='__main__':unittest.main()
