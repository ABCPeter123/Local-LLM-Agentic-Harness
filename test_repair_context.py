import json
import sys
import tempfile
import unittest
from pathlib import Path
from agent import Agent, Workspace
from repair_context import focus, frames, failure_signature, relative_traceback
from test_agent import Fake, call


class Tests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.base=Path(tmp.name);self.root=self.base/'repo';self.root.mkdir()
        self.state=self.base/'state';self.ws=Workspace(self.root,self.state,True,approval=lambda _:False)
        self.addCleanup(self.ws.db.close);self.cp=self.state/'checkpoint.json'
        self.source=self.root/'lookup.py';self.source.write_text('def lookup(value):\n    return value in {"a": 1}\n')
        self.test=self.state/'test.py';self.test.write_text('import sys\nsys.path.insert(0,'+repr(str(self.root))+')\nfrom lookup import lookup\nassert lookup([]) is False\n')
        self.ws.verify_argv=[sys.executable,str(self.test)]

    def agent(self,responses=(),steps=5):
        return Agent(Fake(responses),self.ws,'Handle invalid lookup inputs',self.cp,steps,smart=True)

    def test_scope_and_fresh_context(self):
        a=self.agent();a.groups=[[{'role':'user','content':'obsolete guess'}]]
        self.ws.call('verify',{})
        self.assertEqual(list(frames(self.ws,self.ws.verified['output'])),['lookup.py'])
        self.assertTrue(focus(a));p=a.payload();text=json.dumps(p['messages'])
        self.assertNotIn('obsolete guess',text);self.assertIn('unhashable type',text);self.assertIn('check the type before',text)
        self.assertIn('return value in',text);self.assertIn(str(self.source),self.ws.read_hash)
        self.assertNotIn('search',[t['function']['name'] for t in p['tools']])
        a.turn+=2;self.assertIn('search',[t['function']['name'] for t in a.payload()['tools']])
        archives=list(self.state.glob('checkpoint.history-*.json'));self.assertEqual(len(archives),1)
        self.assertIn('obsolete guess',archives[0].read_text())

    def test_focused_edit_without_redundant_read(self):
        a=self.agent([call('edit_file',path='lookup.py',old='return value in {"a": 1}',new='return isinstance(value, str) and value in {"a": 1}'),{'content':'fixed'}])
        self.ws.call('verify',{});self.assertTrue(focus(a))
        r=a.run();self.assertEqual(r['status'],'verified');self.assertEqual(r['model_calls'],2)

    def test_stale_or_pending_failure_not_used(self):
        a=self.agent();self.ws.call('read_file',{'path':'lookup.py'});self.ws.call('edit_file',{'path':'lookup.py','old':'"a"','new':'"b"'});self.ws.call('verify',{})
        a.pending={'tool':'edit_file'};self.assertFalse(focus(a));a.pending=None
        self.source.write_text('pass\n');self.assertFalse(focus(a))

    def test_repeated_failure_resets(self):
        a=self.agent([call('edit_file',path='lookup.py',old='"a"',new='"b"'),
                      call('edit_file',path='lookup.py',old='return value in {"b": 1}',new='return isinstance(value, str) and value in {"b": 1}'),
                      {'content':'fixed'}],steps=3)
        self.ws.call('read_file',{'path':'lookup.py'});self.ws.call('verify',{})
        self.assertIn('unhashable type',failure_signature(self.ws));a.auto_verify=True
        r=a.run();self.assertEqual(r['status'],'verified');self.assertEqual(r['focus_resets'],1)
        self.assertEqual(r['automatic_verifications'],2)

    def test_traceback_paths_are_relative(self):
        self.ws.call('verify',{});out=relative_traceback(self.ws,self.ws.verified['output'])
        self.assertIn('File "lookup.py"',out);self.assertIn('[external verifier frame]',out)
        self.assertNotIn(str(self.root),out);self.assertNotIn(str(self.test),out)

if __name__=='__main__':unittest.main()
