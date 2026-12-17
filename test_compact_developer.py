import sys
import tempfile
import unittest
from pathlib import Path
from agent import Agent
from developer_lab import CandidateWorkspace, CASES, check_argv
from test_agent import Fake, call

HERE=Path(__file__).resolve().parent

class Tests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup);self.root=Path(t.name)
        self.work=self.root/'work';self.work.mkdir()
        self.source=self.work/'project_graph.py';self.source.write_bytes((HERE/'project_graph.py').read_bytes())
        self.ws=CandidateWorkspace(self.work,self.root/'state','project_graph.py',[sys.executable,'-c','pass']);self.addCleanup(self.ws.db.close)
        self.ws.compact_context=True
        self.task=CASES['relative-imports'][1]
    def names(self,a):return {t['function']['name'] for t in a.payload()['tools']}
    def test_exact_resolver_without_general_index(self):
        a=Agent(Fake([]),self.ws,self.task,self.ws.state/'cp.json',smart=True)
        self.assertTrue(a.compact_start);self.assertEqual(a.prefetched,['project_graph.py'])
        prompt=str(a.prefix);self.assertIn('complete symbol resolve',prompt);self.assertIn("stems = [suffix, 'src/'+suffix]",prompt)
        self.assertNotIn('Automatically gathered repository metadata',prompt)
        self.assertEqual(self.names(a),{'read_file','edit_file','verify'})
        a.turn=2;self.assertIn('search',self.names(a));self.assertIn('locate',self.names(a))
    def test_prefetched_edit_and_revision_guard(self):
        self.ws.verify_argv=check_argv(HERE/'developer_checks.py','relative-imports','acceptance',self.work)
        a=Agent(Fake([call('edit_file',path='project_graph.py',old='if level-1 > len(parts):',new='if level > len(parts):')]),self.ws,self.task,self.ws.state/'cp.json',steps=1,smart=True)
        a.auto_verify=True;a.accept_test_pass=True;a.focus_first_failure=True
        r=a.run();self.assertEqual(r['status'],'verified');self.assertEqual(r['model_calls'],1)
        self.source.write_text('new revision')
        self.assertIn('ERROR',self.ws.call('edit_file',{'path':'project_graph.py','old':'new revision','new':'changed'}))
    def test_fallback_and_resume(self):
        a=Agent(Fake([]),self.ws,'Fix graph',self.ws.state/'cp.json',smart=True)
        self.assertFalse(a.compact_start);self.assertIn('search',self.names(a))
        a=Agent(Fake([]),self.ws,self.task,self.ws.state/'cp.json',smart=True);a.save()
        b=Agent(Fake([]),self.ws,self.task,a.checkpoint,smart=True);b.restore()
        self.assertFalse(b.compact_start);self.assertFalse(self.ws.read_hash);self.assertIn('search',self.names(b))

if __name__=='__main__':unittest.main()
