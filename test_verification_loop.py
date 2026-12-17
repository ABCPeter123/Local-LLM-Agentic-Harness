import tempfile
import unittest
import sys
from pathlib import Path
from agent import Agent, Workspace
from verification_loop import VerificationLoop
from test_agent import Fake, call


class Tests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)/'repo'; root.mkdir()
        self.ws = Workspace(root, Path(tmp.name)/'state', True,
                            [sys.executable, '-c', 'from pathlib import Path; assert Path("answer").read_text()=="42", "answer contract"'],
                            approval=lambda _: False)
        self.addCleanup(self.ws.db.close)
        self.cp = self.ws.state/'cp.json'

    def agent(self, responses, steps=5, reserve=3):
        a = Agent(Fake(responses), self.ws, 'Write answer', self.cp, steps, smart=True)
        a.auto_verify = True; a.repair_reserve = reserve
        return a

    def test_failure_feedback_before_next_call(self):
        case = self
        class Recording(Fake):
            def request(self, path, data=None, timeout=0):
                if path == '/v1/chat/completions' and case.ws.changed:
                    case.assertIn('answer contract', str(data['messages']))
                return super().request(path, data, timeout)
        a = self.agent([], steps=3)
        a.api = Recording([call('write_file',path='answer',content='41'), call('edit_file',path='answer',old='41',new='42'), {'content':'Fixed'}])
        r = a.run()
        self.assertEqual(r['status'], 'verified'); self.assertEqual(r['automatic_verifications'], 2)
        self.assertEqual(r['repair_reserve_granted'], 0)

    def test_one_bounded_reserve(self):
        a = self.agent([call('write_file',path='answer',content='41'), call('edit_file',path='answer',old='41',new='42'), {'content':'Fixed'}], steps=1)
        r = a.run(); self.assertEqual(r['status'],'verified'); self.assertEqual(r['repair_reserve_granted'],3)
        self.assertEqual(r['model_calls'],3); self.assertLessEqual(r['automatic_verifications'],3)

    def test_no_repeated_verification_unchanged(self):
        a = self.agent([call('write_file',path='answer',content='41'), call('list_files'), call('list_files')],steps=3,reserve=0)
        r=a.run(); self.assertEqual(r['automatic_verifications'],1); self.assertEqual(self.ws.failure_count,1)

    def test_no_reserve_without_authorization_or_with_pending(self):
        a=self.agent([],steps=1); self.ws.call('write_file',{'path':'answer','content':'41'});self.ws.call('verify',{})
        policy=VerificationLoop(a,3); a.pending={'tool':'edit_file'}
        self.assertFalse(policy.reserve_if_failed());a.pending=None;self.ws.verify_argv=None
        self.assertFalse(policy.reserve_if_failed())

    def test_no_reserve_when_passed(self):
        a=self.agent([call('write_file',path='answer',content='42')],steps=1)
        r=a.run();self.assertEqual(r['repair_reserve_granted'],0);self.assertEqual(r['verification']['exit'],0)
        self.assertEqual(r['status'],'incomplete') # stage boundary decides completion

    def test_no_reserve_for_stale_result(self):
        a=self.agent([],steps=1);self.ws.call('write_file',{'path':'answer','content':'41'});self.ws.call('verify',{})
        (self.ws.root/'answer').write_text('42');self.assertFalse(VerificationLoop(a,3).reserve_if_failed())

if __name__=='__main__':unittest.main()
