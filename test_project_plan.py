import json,tempfile,unittest,sys
from pathlib import Path
from agent import Agent,Workspace
from project_plan import catalog,propose,compile_plan,validate_plan,fingerprint,write_new
from test_agent import Fake,call

class Tests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup);self.base=Path(t.name);self.work=self.base/'work';self.work.mkdir()
        self.cat=self.base/'catalog.json';self.test=self.base/'check.py';self.test.write_text('pass')
        self.cat.write_text(json.dumps({'checks':[{'id':k,'criteria':k+' contract','verify_python':'check.py'} for k in ('core','report')]}))
        self.checks=catalog(self.cat,self.work)
        self.plan={'tasks':[{'id':'report','objective':'Create report','depends':['core']},{'id':'core','objective':'Create core','depends':[]}]}
    def test_plan_order(self):
        self.assertEqual([r['id'] for r in validate_plan(self.plan,self.checks)],['core','report'])
    def test_invalid_plan(self):
        for bad in ({'tasks':[]},{'tasks':[self.plan['tasks'][0]]*2},{'tasks':[dict(self.plan['tasks'][0],depends=['report']),self.plan['tasks'][1]]},{'tasks':[dict(self.plan['tasks'][0],verify_python='evil.py'),self.plan['tasks'][1]]}):
            with self.assertRaises(ValueError):validate_plan(bad,self.checks)
    def test_compile_pins_trusted_checks(self):
        draft={'workspace':str(self.work),'catalog_sha':fingerprint(self.checks),**self.plan}
        r=compile_plan(draft,self.checks,self.work);self.assertEqual(r['tasks'][0]['verify_python'],str(self.test));self.assertIn('core contract',r['tasks'][0]['objective'])
        self.test.write_text('assert True')
        with self.assertRaises(ValueError):compile_plan(draft,catalog(self.cat,self.work),self.work)
    def test_propose_no_tools(self):
        test=self
        class API:
            def request(self,path,data,timeout):
                test.assertNotIn('tools',data);test.assertFalse(data['chat_template_kwargs']['enable_thinking'])
                test.assertNotIn(str(test.test),json.dumps(data));return {'choices':[{'finish_reason':'stop','message':{'content':json.dumps(test.plan)}}]}
        self.assertEqual(len(propose(API(),'build it',self.checks,'metadata')),2)
    def test_output_no_overwrite(self):
        p=self.base/'draft.json';write_new(p,{'a':1})
        with self.assertRaises(FileExistsError):write_new(p,{'a':2})
    def test_accept_pass_opt_in(self):
        ws=Workspace(self.work,self.base/'state',True,[sys.executable,'-c','from pathlib import Path; assert Path("answer").read_text()=="42"']);self.addCleanup(ws.db.close)
        a=Agent(Fake([call('write_file',path='answer',content='42'),call('verify'),call('list_files')]),ws,'write answer',ws.state/'cp.json',5)
        a.accept_test_pass=True;r=a.run();self.assertEqual(r['status'],'verified');self.assertEqual(r['model_calls'],2)
    def test_unfinished_plan_not_bypassed(self):
        ws=Workspace(self.work,self.base/'state',True,[sys.executable,'-c','pass']);self.addCleanup(ws.db.close)
        ws.plan=['write','additional'];ws.plan_completed=1
        a=Agent(Fake([call('write_file',path='answer',content='42'),call('verify')]),ws,'write answer',ws.state/'cp.json',2,smart=True)
        a.accept_test_pass=True;self.assertEqual(a.run()['status'],'incomplete')
if __name__=='__main__':unittest.main()
