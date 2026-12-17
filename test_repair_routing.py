import contextlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
from agent import Agent, Workspace
from orchestrator import run_staged
from test_agent import Fake, call


class Tests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name); work=self.root/'work'; work.mkdir()
        self.ws=Workspace(work,self.root/'state',True,
                          [sys.executable,'-c','from pathlib import Path; assert Path("answer").read_text()=="42", "answer contract"'],
                          approval=lambda _: False)
        self.addCleanup(self.ws.db.close); self.cp=self.ws.state/'cp.json'

    def run_route(self,factory,**kwargs):
        return run_staged(self.ws,'Write answer',self.cp,root=self.root,
                          server_factory=factory,wrap_api=lambda api,deadline:api,**kwargs)

    def test_advisor_repair_reserve(self):
        model=self.root/'model.gguf';model.write_bytes(b'GGUF');started=[]
        @contextlib.contextmanager
        def factory(*args,**kw):
            started.append(kw['model'])
            if kw['model']:
                yield Fake([{'content':'{"advice":"Return the required value."}'}])
            else:
                yield Fake([call('write_file',path='answer',content='41'),
                            call('edit_file',path='answer',old='41',new='42'),{'content':'fixed'}])
        result=self.run_route(factory,fallback=model,advisor_first=True,fallback_steps=1)
        self.assertEqual(result['status'],'verified');self.assertEqual(started,[model,None])
        self.assertEqual(result['stages'][-1]['repair_reserve_granted'],3)
        self.assertEqual(result['stages'][-1]['automatic_verifications'],2)
        self.assertEqual(result['model_calls'],4)

    def test_resume_exhausted_repair_without_advisor(self):
        # Construct an incomplete older run with a recorded failed verification.
        a=Agent(Fake([call('write_file',path='answer',content='41')]),self.ws,'Write answer',self.cp,1,smart=True)
        self.assertEqual(a.run()['status'],'incomplete')
        self.ws.call('verify',{});a.save()
        self.cp.with_suffix('.stages.json').write_text(json.dumps({'stages':[
            {'stage':'advisor','status':'advised'},{'stage':'repair','status':'incomplete'},
            {'stage':'resume-repair','status':'incomplete'}]}))
        starts=[];case=self
        class Repair(Fake):
            def request(inner,path,data=None,timeout=0):
                if path=='/v1/chat/completions':
                    case.assertIn('answer contract',str(data['messages']))
                return super().request(path,data,timeout)
        @contextlib.contextmanager
        def factory(*args,**kw):
            starts.append(kw['model'])
            yield Repair([call('read_file',path='answer'),call('edit_file',path='answer',old='41',new='42'),{'content':'fixed'}])
        result=self.run_route(factory,resume=True)
        self.assertEqual(starts,[None]);self.assertEqual(result['status'],'verified')
        self.assertEqual(result['stages'][-1]['stage'],'resume-repair')
        self.assertEqual(result['stages'][-1]['automatic_verifications'],1)
        self.assertEqual((self.ws.root/'answer').read_text(),'42')
        self.assertEqual(self.ws.failure_count,1);self.assertEqual(result['reasoning_escalations'],0)

if __name__=='__main__':unittest.main()
