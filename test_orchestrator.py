import contextlib,tempfile,unittest,sys,json
from pathlib import Path
from unittest.mock import patch
from agent import Workspace
from engine import ThermalStop, check_guard
from orchestrator import run_staged,CoolingAPI
from test_agent import Fake,call

class Tests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup);self.base=Path(t.name);self.work=self.base/'work';self.work.mkdir();self.state=self.base/'state';self.ws=Workspace(self.work,self.state,True,approval=lambda _:False);self.addCleanup(self.ws.db.close);self.cp=self.state/'cp.json'
    def run_fake(self,server,**kwargs):
        return run_staged(self.ws,'write answer',self.cp,root=self.base,server_factory=server,wrap_api=lambda api,deadline:api,**kwargs)
    def test_fast_success(self):
        starts=[]
        @contextlib.contextmanager
        def server(*a,**k):
            starts.append(k);yield Fake([call('write_file',path='answer',content='42'),{'content':'done'}])
        r=self.run_fake(server);self.assertEqual(r['status'],'completed_unverified');self.assertEqual(len(starts),1);self.assertTrue(self.cp.with_suffix('.stages.json').exists())
    def test_deep_repair(self):
        self.ws.verify_argv=[sys.executable,'-c','from pathlib import Path; assert Path("answer").read_text()=="42"']
        responses=[[call('write_file',path='answer',content='41'),call('verify')],[call('read_file',path='answer'),call('edit_file',path='answer',old='41',new='42'),{'content':'done'}]]
        @contextlib.contextmanager
        def server(*a,**k):yield Fake(responses.pop(0))
        r=self.run_fake(server,fast_steps=2,deep_steps=4);self.assertEqual(r['status'],'verified');self.assertEqual([s['stage'] for s in r['stages']],['fast','deep'])
    def test_thermal_retry(self):
        calls=[]
        @contextlib.contextmanager
        def server(*a,**k):
            calls.append(1)
            if len(calls)==1:raise ThermalStop('Temperature reached 85 C')
            yield Fake([{'content':'done'}])
        r=self.run_fake(server);self.assertEqual(len(calls),2);self.assertEqual(r['stages'][0]['status'],'thermal_pause')
    def test_thermal_after_success(self):
        @contextlib.contextmanager
        def server(*a,**k):
            yield Fake([{'content':'done'}]);raise ThermalStop('Temperature reached 85 C')
        r=self.run_fake(server);self.assertEqual(r['status'],'completed_unverified');self.assertIn('thermal_after_completion',r)
    def test_cooling(self):
        class API:
            def request(self,path,data,timeout):return 'ok'
        with patch('orchestrator.u.gpu',return_value={'temp':81}),patch('orchestrator.u.wait_cool') as cool:
            a=CoolingAPI(API(),100,clock=lambda:0);self.assertEqual(a.request('/v1/chat/completions',{}),'ok');cool.assert_called_once_with(75,60,None)
    def test_monitor_failure_is_not_thermal(self):
        from types import SimpleNamespace
        with self.assertRaises(RuntimeError) as err:
            check_guard(SimpleNamespace(reason='GPU monitoring failed: missing telemetry'))
        self.assertNotIsInstance(err.exception,ThermalStop)
    def test_thermal_respects_stage_budget(self):
        seen=[]
        @contextlib.contextmanager
        def server(*a,**k):
            seen.append(k)
            yield Fake([call('list_files')]) if len(seen)==1 else Fake([{'content':'done'}])
            if len(seen)==1:raise ThermalStop('Temperature reached 85 C')
        r=self.run_fake(server,fast_steps=1,deep_steps=2)
        self.assertEqual(r['status'],'completed_unverified')
        self.assertEqual([s['stage'] for s in r['stages']],['fast','fast','deep'])
        self.assertEqual(r['stages'][1]['status'],'incomplete')
    def test_deadline(self):
        a=CoolingAPI(None,1,clock=lambda:2)
        with self.assertRaises(TimeoutError):a.request('/v1/chat/completions',{})
    def test_optional_fallback(self):
        model=self.base/'test.gguf';model.write_bytes(b'GGUF');seen=[]
        @contextlib.contextmanager
        def server(*a,**k):
            seen.append(k['model']);yield Fake([{'content':'done'}] if k['model'] else [call('list_files')])
        r=self.run_fake(server,fast_steps=1,deep_steps=1,fallback=model,fallback_steps=2)
        self.assertEqual(r['status'],'completed_unverified');self.assertEqual(seen,[None,None,model])

    def test_larger_only(self):
        model=self.base/'test.gguf';model.write_bytes(b'GGUF');seen=[]
        @contextlib.contextmanager
        def server(*a,**k):
            seen.append(k['model']);yield Fake([{'content':'done'}])
        r=self.run_fake(server,fallback=model,larger_only=True)
        self.assertEqual(r['status'],'completed_unverified');self.assertEqual(seen,[model])

if __name__=='__main__':unittest.main()
