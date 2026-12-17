import copy
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from project_contract import compile_contract, propose, validate, json_data
from project_runner import Project


def case(args, expected=None, raises=''):
    return {'args_json':json.dumps(args),'expect_json':json.dumps(expected),'raises':raises}


class Tests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup);self.base=Path(t.name)
        self.work=self.base/'workspace';self.work.mkdir()
        self.plan={'tasks':[
            {'id':'report','objective':'Summarize clamped values','depends':['core'],'module':'report','function':'summarize','cases':[case([[-1,3,12]],{'count':3,'total':13}),case([[]],{'count':0,'total':0})]},
            {'id':'core','objective':'Clamp integer values','depends':[],'module':'core','function':'clamp','cases':[case([-1,0,10],0),case([12,0,10],10),case([3,0,10],3),case([3,10,0],raises='ValueError')]}]}
        self.draft={'workspace':str(self.work),'objective':'Build core and report','plan':self.plan}
    def test_order_and_invalid_inputs(self):
        self.assertEqual([x['id'] for x in validate(self.plan)],['core','report'])
        for field,val in [('depends',['report']),('module','../core'),('function','__dict__'),('id','class'),('cases',[])]:
            p=copy.deepcopy(self.plan);p['tasks'][0][field]=val
            with self.assertRaises(ValueError):validate(p)
        for text in ('NaN','1e999','{"a":1,"a":2}'):
            with self.assertRaises(ValueError):json_data(text)
    def test_no_tools_planning(self):
        test=self
        class API:
            def request(inner,path,data,timeout):
                test.assertNotIn('tools',data);test.assertFalse(data['chat_template_kwargs']['enable_thinking'])
                return {'choices':[{'finish_reason':'stop','message':{'content':json.dumps(test.plan)}}]}
        self.assertEqual(propose(API(),'Build project','metadata'),self.plan)
    def test_duplicate_cases_and_wrong_exception(self):
        p=copy.deepcopy(self.plan);p['tasks'][0]['cases']=[case([[]],0),case([[]],1)]
        with self.assertRaises(ValueError):validate(p)
        p['tasks'][0]['cases']=[case([[]],0),case([[1]],raises='SystemExit')]
        with self.assertRaises(ValueError):validate(p)
    def test_compile_and_cumulative_verification(self):
        output=self.base/'approved';manifest=compile_contract(self.draft,self.work,output)
        project=Project(self.work,manifest,self.base);self.assertEqual(list(project.tasks),['core','report'])
        def run(name):return subprocess.run([sys.executable,str(output/(name+'_check.py'))],cwd=self.work,capture_output=True,text=True,timeout=10).returncode
        self.assertNotEqual(run('core'),0)
        (self.work/'core.py').write_text('def clamp(v,lo,hi):\n    if lo>hi: raise ValueError()\n    return max(lo,min(v,hi))\n')
        (self.work/'report.py').write_text('from core import clamp\ndef summarize(values): return {"count":len(values),"total":sum(clamp(v,0,10) for v in values)}\n')
        self.assertEqual(run('core'),0);self.assertEqual(run('report'),0)
        (self.work/'core.py').write_text('def clamp(*args): return True\n');self.assertNotEqual(run('report'),0)
        with self.assertRaises(FileExistsError):compile_contract(self.draft,self.work,output)
    def test_type_strict_and_literal_data(self):
        self.plan['tasks']=[{'id':'core','objective':'Return strings as data','depends':[],'module':'core','function':'identity','cases':[case([True],True),case(["'); raise RuntimeError('injected"],"'); raise RuntimeError('injected")]}]
        out=self.base/'approved';compile_contract(self.draft,self.work,out)
        p=self.work/'core.py';p.write_text('def identity(x): return x\n')
        def run():return subprocess.run([sys.executable,'-O',str(out/'core_check.py')],cwd=self.work,capture_output=True,timeout=10).returncode
        self.assertEqual(run(),0);p.write_text('def identity(x): return 1 if x is True else x\n');self.assertNotEqual(run(),0)
    def test_compile_no_write_inside_workspace(self):
        with self.assertRaises(ValueError):compile_contract(self.draft,self.work,self.work/'approved')
        self.assertFalse((self.work/'approved').exists())
        self.draft['workspace']=str(self.base)
        with self.assertRaises(ValueError):compile_contract(self.draft,self.work,self.base/'approved')
    def test_regression_gate_remains_active_after_start(self):
        manifest=compile_contract(self.draft,self.work,self.base/'approved');project=Project(self.work,manifest,self.base)
        data=project.load();data['tasks']['core']['status']='verified';project.save(data)
        p=self.work/'core.py';p.write_text('def clamp(v,lo,hi):\n    if lo>hi: raise ValueError()\n    return max(lo,min(v,hi))\n')
        from project_audit import audit
        self.assertEqual(audit(project,data)['status'],'passed')
        def runner(*a,**k):
            p.write_text('def clamp(*args): return 0\n');return {'status':'verified','verification':{'exit':0}}
        project.run(runner=runner)
        self.assertEqual(json.loads((project.state/'audit.json').read_text())['status'],'failed')

    def test_failed_task_cannot_leave_passing_audit(self):
        manifest=compile_contract(self.draft,self.work,self.base/'approved');project=Project(self.work,manifest,self.base)
        data=project.load();data['tasks']['core']['status']='verified';project.save(data)
        p=self.work/'core.py';p.write_text('def clamp(v,lo,hi):\n    if lo>hi: raise ValueError()\n    return max(lo,min(v,hi))\n')
        from project_audit import audit
        self.assertEqual(audit(project,data)['status'],'passed')
        def runner(*a,**k):
            p.write_text('def clamp(*args): return 0\n');return {'status':'incomplete','verification':{'exit':1}}
        project.run(runner=runner)
        self.assertEqual(json.loads((project.state/'audit.json').read_text())['status'],'failed')
        self.assertEqual(project.ready(project.load()),[])

if __name__=='__main__':unittest.main()
