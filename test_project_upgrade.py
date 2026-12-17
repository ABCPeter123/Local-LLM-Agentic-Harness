import json
import tempfile
import unittest
from pathlib import Path
from memory_rank import rank
from project_runner import Project
from project_audit import audit
from project_dashboard import render


class Tests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup);self.base=Path(t.name)
        self.workspace=self.base/'work';self.workspace.mkdir();self.manifest=self.base/'project.json'
        self.check=self.base/'check.py';self.check.write_text('from pathlib import Path\nassert Path("value.txt").read_text()=="ok"\n')
        self.manifest.write_text(json.dumps({'tasks':[{'id':'first','objective':'Create <script>alert(1)</script>','depends':[],'verify_python':'check.py'},{'id':'second','objective':'Use first','depends':['first'],'verify_python':'check.py'}]}))
        self.project=Project(self.workspace,self.manifest,self.base)
    def test_concept_rank(self):
        scores=rank('bound input',['clamp values','database schema']);self.assertGreater(scores[0],.07);self.assertEqual(scores[1],0)
    def test_audit_empty_and_regression(self):
        data=self.project.load();self.assertEqual(audit(self.project,data)['status'],'not_checked')
        data['tasks']['first']['status']='verified';self.project.save(data)
        (self.workspace/'value.txt').write_text('ok');self.assertEqual(audit(self.project,data)['status'],'passed')
        (self.workspace/'value.txt').write_text('broken');self.assertEqual(audit(self.project,data)['status'],'failed')
        self.assertEqual(self.project.load()['tasks']['first']['status'],'verified')
    def test_regression_blocks_downstream(self):
        data=self.project.load();data['tasks']['first']['status']='verified';self.project.save(data)
        result=self.project.run(regression_check=True,runner=lambda *a,**k:self.fail('must not execute'))
        self.assertEqual(result['tasks']['second']['status'],'pending')
    def test_audit_guard_persists(self):
        data=self.project.load();data['tasks']['first']['status']='verified';self.project.save(data);audit(self.project,data)
        self.project.run(runner=lambda *a,**k:self.fail('must not execute'))
    def test_dashboard_escape(self):
        p=render(self.project,self.project.state/'dashboard.html');s=p.read_text()
        self.assertIn('&lt;script&gt;',s);self.assertNotIn('<script>',s);self.assertIn('blocked',s)
        with self.assertRaises(ValueError):render(self.project,self.workspace/'report.html')
        render(self.project,p)

if __name__=='__main__':unittest.main()
