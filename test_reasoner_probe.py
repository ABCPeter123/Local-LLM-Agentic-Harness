import contextlib
import tempfile
import unittest
from pathlib import Path
from agent import Agent, Workspace
from orchestrator import run_staged
from reasoner_probe import measure, tool_ok
from test_agent import Fake, call

class Tests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup);self.root=Path(t.name);self.work=self.root/'work';self.work.mkdir()
        self.state=self.root/'state';self.ws=Workspace(self.work,self.state,True,approval=lambda _:False);self.addCleanup(self.ws.db.close)
        self.model=self.root/'model.gguf';self.model.write_bytes(b'GGUF');self.cp=self.state/'cp.json'

    def test_probe_payload(self):
        class API:
            def request(inner,path,data,timeout):
                self.assertEqual(path,'/v1/chat/completions');self.assertEqual(data['max_tokens'],64)
                self.assertFalse(data['chat_template_kwargs']['enable_thinking']);self.assertEqual(timeout,90)
                return {'choices':[{'message':{'content':'abc'},'finish_reason':'stop'}],'timings':{'predicted_per_second':5}}
        self.assertEqual(measure(API(),'test',64)['timings']['predicted_per_second'],5)

    def test_tool_check(self):
        self.assertTrue(tool_ok({'finish':'stop','message':call('read_file',path='config.json')}))
        self.assertFalse(tool_ok({'finish':'length','message':call('read_file',path='config.json')}))
        self.assertFalse(tool_ok({'finish':'stop','message':call('write_file',path='config.json')}))

    def test_bounded_fallback(self):
        class API(Fake):
            def request(inner,path,data=None,timeout=0):
                if path=='/v1/chat/completions':
                    self.assertEqual(data['max_tokens'],512);self.assertTrue(data['chat_template_kwargs']['enable_thinking'])
                return super().request(path,data,timeout)
        @contextlib.contextmanager
        def factory(*a,**k):
            self.assertEqual(k['depth'],2);self.assertEqual(k['config'],{'--reasoning-budget':'96'})
            yield API([{'content':'done'}])
        r=run_staged(self.ws,'task',self.cp,root=self.root,fallback=self.model,larger_only=True,fallback_depth=2,server_factory=factory,wrap_api=lambda api,deadline:api)
        self.assertEqual(r['status'],'completed_unverified')

    def test_fast_defaults(self):
        a=Agent(None,self.ws,'task',self.cp)
        self.assertEqual(a.payload()['max_tokens'],1024);a.think=True;self.assertEqual(a.payload()['max_tokens'],1536)

    def test_truncated_tool_not_executed(self):
        class API(Fake):
            def request(inner,path,data=None,timeout=0):
                r=super().request(path,data,timeout)
                if path=='/v1/chat/completions':r['choices'][0]['finish_reason']='length'
                return r
        a=Agent(API([call('write_file',path='answer',content='oops')]),self.ws,'task',self.cp,1)
        self.assertEqual(a.run()['status'],'incomplete');self.assertFalse((self.work/'answer').exists())

if __name__=='__main__':unittest.main()
