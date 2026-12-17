import tempfile
import unittest
from pathlib import Path
from agent import Agent
from advisor import evidence
from developer_lab import CandidateWorkspace, CASES, check, write_snapshot
from test_agent import Fake, call

HERE=Path(__file__).resolve().parent


class Tests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup);self.base=Path(tmp.name)

    def test_absolute_import_regression_and_acceptance_evidence(self):
        files={p.name:p.read_bytes() for p in HERE.glob('*.py')}
        candidate=self.base/'candidate';write_snapshot(candidate,files)
        p=candidate/'project_graph.py'
        source=p.read_text().replace("    kind, name, level = ref\n", "    kind, name, level = ref\n    if kind=='py' and not level:return None\n")
        p.write_text(source)
        driver=self.base/'pinned.py';driver.write_bytes(files['developer_checks.py'])
        result=check(driver,'relative-imports','all',candidate)
        self.assertEqual(result['exit'],2,result)
        output=result['output']
        for label in ('test_cache_reuse_and_content_invalidation','test_import_graph','test_partial_scan_removes_stale_edges','test_reverse_and_forward_retrieval','Absolute import at root','ACCEPTANCE FAILED'):
            self.assertIn(label,output)
        self.assertNotIn('Running authorized verification:',output)
        self.assertLess(len(output),2800)

    def test_advisor_reads_named_resolver_without_authorizing_edit(self):
        work=self.base/'work';work.mkdir();(work/'project_graph.py').write_bytes((HERE/'project_graph.py').read_bytes())
        ws=CandidateWorkspace(work,self.base/'state','project_graph.py',None);self.addCleanup(ws.db.close)
        a=Agent(None,ws,CASES['relative-imports'][1],ws.state/'checkpoint.json',smart=True)
        ws.read_hash.clear()
        text='\n'.join(evidence(a)['source'])
        self.assertIn('def resolve(path, ref, nodes):',text);self.assertIn('if level:',text)
        self.assertIn("stems = [suffix, 'src/'+suffix]",text);self.assertFalse(ws.read_hash)

    def test_scoped_first_edit_is_checked_before_extra_exploration(self):
        work=self.base/'work';work.mkdir();(work/'target.py').write_text('def value():\n    return 1\n')
        verifier=self.base/'verify.py';verifier.write_text('from pathlib import Path\nassert "return 2" in Path("target.py").read_text(), "expected 2"\n')
        import sys
        ws=CandidateWorkspace(work,self.base/'state','target.py',[sys.executable,str(verifier)]);self.addCleanup(ws.db.close)
        a=Agent(Fake([call('edit_file',path='target.py',old='return 1',new='return 2')]),ws,'Fix target.value',ws.state/'checkpoint.json',steps=6,smart=True)
        a.auto_verify=True;a.focus_first_failure=True;a.accept_test_pass=True
        result=a.run();self.assertEqual(result['status'],'verified',result);self.assertEqual(result['model_calls'],1)

if __name__=='__main__':unittest.main()
