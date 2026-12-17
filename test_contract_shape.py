import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from project_contract import validate, propose, compile_contract, json_data
from contract_shape import wrap_list_cases
from project_runner import Project


def case(args, expected=None, raises=''):
    return {'args_json':json.dumps(args),'expect_json':json.dumps(expected),'raises':raises}


class Tests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup);self.base=Path(t.name)
        self.work=self.base/'workspace';self.work.mkdir()
        self.plan={'tasks':[{'id':'clamp','objective':'Implement clamp(value, low, high)','depends':[], 'module':'core','function':'clamp',
                            'cases':[case([3,0,10],3),case([15,0,10],10)]},
                           {'id':'summary','objective':'Implement report.summarize(values)','depends':['clamp'],'module':'report','function':'summarize',
                            'cases':[case([5,15,3],{'count':3,'total':18}),case([],{'count':0,'total':0})]}]}
        self.draft={'workspace':str(self.work),'objective':'Build core.clamp(value, low, high) and report.summarize(values)','plan':self.plan}
    def revised(self):return wrap_list_cases(self.draft,'report.summarize',json_data)
    def test_reject_flattened_arguments(self):
        with self.assertRaisesRegex(ValueError,'expected 1 positional arguments, got 3'):validate(self.plan,self.draft['objective'])
        with self.assertRaises(ValueError):compile_contract(self.draft,self.work,self.base/'approved')
        self.assertFalse((self.base/'approved').exists())
    def test_explicit_migration_preserves_expectations(self):
        before=copy.deepcopy(self.draft);r=self.revised();self.assertEqual(self.draft,before)
        self.assertEqual(r['plan']['tasks'][0],self.plan['tasks'][0]);self.assertEqual(json_data(r['plan']['tasks'][1]['cases'][0]['args_json']),[[5,15,3]])
        self.assertEqual(json_data(r['plan']['tasks'][1]['cases'][1]['args_json']),[[]]);validate(r['plan'],r['objective'])
        with self.assertRaises(ValueError):wrap_list_cases(r,'report.summarize',json_data)
        with self.assertRaises(ValueError):wrap_list_cases(before,'core.clamp',json_data)
    def test_invalid_shape_retried(self):
        class API:
            def __init__(self,plans):self.plans=plans;self.messages=[]
            def request(self,path,data,timeout):
                self.messages.append(copy.deepcopy(data));return {'choices':[{'finish_reason':'stop','message':{'content':json.dumps(self.plans.pop(0))}}]}
        good=self.revised()['plan'];api=API([self.plan,good])
        self.assertEqual(propose(api,self.draft['objective'],''),good);self.assertEqual(len(api.messages),2)
        self.assertIn('expected 1 positional arguments',api.messages[1]['messages'][-1]['content'])
    def test_conflicting_expectations_across_tasks(self):
        r=self.revised();t=copy.deepcopy(r['plan']['tasks'][0]);t['id']='later';t['depends']=['clamp'];t['cases'][0]['expect_json']='4';r['plan']['tasks'].append(t)
        with self.assertRaisesRegex(ValueError,'conflicting expectations'):validate(r['plan'],r['objective'])
    def test_binding_failure_not_expected_exception(self):
        draft={'workspace':str(self.work),'objective':'Build function','plan':{'tasks':[{'id':'one','objective':'Identity','depends':[],'module':'core','function':'identity','cases':[case([2],2),case([3],raises='TypeError')]}]}}
        out=self.base/'approved';compile_contract(draft,self.work,out)
        (self.work/'core.py').write_text('def identity(): return 2\n')
        result=subprocess.run([sys.executable,str(out/'one_check.py')],cwd=self.work,capture_output=True,text=True,timeout=10)
        self.assertNotEqual(result.returncode,0);self.assertIn('argument binding failed',result.stderr)
    def test_reuse_passing_code_under_corrected_manifest(self):
        manifest=compile_contract(self.revised(),self.work,self.base/'approved')
        (self.work/'core.py').write_text('def clamp(value,low,high): return max(low,min(value,high))\n')
        (self.work/'report.py').write_text('from core import clamp\ndef summarize(values): return {"count":len(values),"total":sum(clamp(v,0,10) for v in values)}\n')
        p=Project(self.work,manifest,self.base)
        r=p.run(max_tasks=1,reuse_passing=True,accept_test_pass=True,regression_check=True,runner=lambda *a,**k:self.fail('no inference expected'))
        self.assertTrue(r['tasks']['clamp']['adopted']);self.assertEqual(r['tasks']['clamp']['model_calls'],0)
        r=Project(self.work,manifest,self.base).run(reuse_passing=True,accept_test_pass=True,runner=lambda *a,**k:self.fail('no inference expected'))
        self.assertTrue(r['tasks']['summary']['adopted']);self.assertEqual(r['tasks']['summary']['model_calls'],0)
    def test_reuse_requires_opt_in_and_falls_back_on_failure(self):
        manifest=compile_contract(self.revised(),self.work,self.base/'approved');p=Project(self.work,manifest,self.base)
        with self.assertRaises(ValueError):p.run(reuse_passing=True)
        calls=[]
        def runner(ws,task,cp,**kw):calls.append(task);return {'status':'incomplete','verification':{'exit':1}}
        data=p.run(reuse_passing=True,accept_test_pass=True,runner=runner);self.assertEqual(len(calls),1);self.assertEqual(data['tasks']['clamp']['status'],'incomplete')
        self.assertNotEqual(data['tasks']['clamp']['precheck']['exit'],0)

if __name__=='__main__':unittest.main()
