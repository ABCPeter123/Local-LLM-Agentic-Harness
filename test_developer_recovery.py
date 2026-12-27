from developer_test_fixtures import maintenance_files
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from developer_lab import run_lab, changes, check

HERE=Path(__file__).resolve().parent


class Tests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup);self.base=Path(tmp.name)
        self.source=self.base/'source';self.source.mkdir()
        self.root=self.base/'root';self.root.mkdir()
        self.model=self.root/'reasoner.gguf';self.model.write_bytes(b'GGUF')
        self.files=maintenance_files(HERE)
        self.mock=patch('developer_lab.committed_files',return_value=('test-revision',self.files));self.mock.start();self.addCleanup(self.mock.stop)
        # Exercise real acceptance subprocesses; mock the unchanged component regression suite.
        def fast_check(driver,case,mode,workspace):
            if mode=='regression':return {'exit':0,'output':'Mock regression pass'}
            return check(driver,case,'acceptance',workspace)
        checks=patch('developer_lab.check',side_effect=fast_check);checks.start();self.addCleanup(checks.stop)

    def run_lab(self,runner,route='recover'):
        return run_lab(self.source,self.root,'memory-iterables',route,120,8081,self.model,runner=runner)

    def edit(self,ws,correct=True):
        ws.call('read_file',{'path':'memory_rank.py'})
        old='    q=features(query)'
        new='    documents=list(documents)\n'+old if correct else '    # rejected candidate\n'+old
        self.assertIn('Written',ws.call('edit_file',{'path':'memory_rank.py','old':old,'new':new}))

    def test_independent_retry_starts_from_original_and_records_model_route(self):
        calls=[]
        def runner(ws,goal,cp,**kw):
            calls.append((ws.root,goal,kw))
            self.assertEqual((ws.root/'memory_rank.py').read_bytes(),self.files['memory_rank.py'])
            if len(calls)==1:
                self.assertEqual(kw['fast_steps'],5);self.assertEqual(kw['deep_steps'],0);self.edit(ws,False)
                return {'status':'incomplete','model_calls':3,'tokens':100,'stages':[{'stage':'fast','status':'incomplete','calls':3,'tokens':100}]}
            self.assertTrue(kw['larger_only']);self.assertEqual(kw['fallback'],self.model)
            self.assertIn('ACCEPTANCE FAILED',goal);self.assertIn('original, regression-passing source',goal)
            self.edit(ws)
            return {'status':'verified','model_calls':2,'tokens':200,'stages':[{'stage':'larger','status':'verified','calls':2,'tokens':200}]}
        base,report=self.run_lab(runner)
        self.assertEqual(report['status'],'proposal_ready',report)
        self.assertEqual([r['route'] for r in report['trials']],['fast-screen','reasoner'])
        self.assertEqual(report['trials'][1]['stages'][0]['model_stages'][0]['stage'],'larger')
        self.assertEqual(changes(base/'baseline',self.files),[])
        self.assertIn('rejected candidate',(calls[0][0]/'memory_rank.py').read_text())
        self.assertNotIn('rejected candidate',(calls[1][0]/'memory_rank.py').read_text())
        self.assertLessEqual(calls[0][2]['budget_seconds'],48)
        self.assertLessEqual(calls[1][2]['budget_seconds'],120)

    def test_success_does_not_load_second_model(self):
        calls=[]
        def runner(ws,*a,**kw):
            calls.append(ws.root);self.edit(ws);return {'status':'verified'}
        _,report=self.run_lab(runner)
        self.assertEqual(report['status'],'proposal_ready');self.assertEqual(len(calls),1)

    def test_interrupted_or_unresolved_candidate_is_not_retried(self):
        for pending in (True,False):
            with self.subTest(pending=pending):
                calls=[]
                def runner(ws,goal,cp,**kw):
                    calls.append(ws.root);self.edit(ws,False)
                    if pending:cp.write_text(json.dumps({'pending':{'tool':'edit_file'},'api_calls':1,'tokens':5}))
                    return {'status':'incomplete' if pending else 'interrupted'}
                _,report=self.run_lab(runner)
                self.assertEqual(report['status'],'no_verified_proposal');self.assertEqual(len(calls),1)

    def test_direct_reasoner_receives_baseline_evidence(self):
        def runner(ws,goal,cp,**kw):
            self.assertTrue(kw['larger_only']);self.assertNotIn('advisor',kw)
            self.assertIn('ACCEPTANCE FAILED',goal);self.edit(ws)
            return {'status':'verified'}
        _,report=self.run_lab(runner,'reasoner')
        self.assertEqual(report['status'],'proposal_ready');self.assertEqual(len(report['trials']),1)

if __name__=='__main__':unittest.main()
