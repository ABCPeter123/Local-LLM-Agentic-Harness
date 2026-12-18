import contextlib
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path

from coding_curriculum import EVAL
from repair_assessment import assess, solve, repair_prompt
from patch_first import run_patch_first
from developer_lab import CandidateWorkspace


class API:
    def __init__(self, answers):
        self.answers=iter(answers);self.payloads=[]
    def request(self,path,payload,timeout):
        self.payloads.append(payload);answer=next(self.answers)
        if isinstance(answer,Exception):raise answer
        return {'choices':[{'finish_reason':'stop','message':{'content':answer}}],
                'usage':{'completion_tokens':15}}


class Tests(unittest.TestCase):
    def test_test_feedback_repairs_without_reference(self):
        api=API(['def f(x):\n    return x', 'def f(x):\n    return x+1'])
        saved=[]
        rows=solve(api,'Increment f','def f(x): return x','assert f(1)==2',
                   time.monotonic()+30,save_response=lambda n,s:saved.append((n,s)),retry_mode='repair')
        self.assertEqual([r['status'] for r in rows],['failed','passed'])
        self.assertNotIn('assert f(1)==2',str(api.payloads[0]))
        self.assertIn('left',str(api.payloads[1]))
        self.assertIn('right',str(api.payloads[1]))
        self.assertIn('Previous candidate',str(api.payloads[1]))
        self.assertEqual(len(saved),2)

    def test_invalid_then_fixed_and_truncated(self):
        api=API(['def f(:','```python\ndef f(): return 2\n```'])
        rows=solve(api,'Return 2','def f(): return 1','assert f()==2',time.monotonic()+30)
        self.assertEqual([r['status'] for r in rows],['invalid','passed'])
        self.assertIn('invalid syntax',str(api.payloads[1]))
        self.assertEqual(rows[1]['tokens'],15)

    def test_cases_retry_guidance_does_not_change_first_prompt(self):
        first=repair_prompt('task','def f(): return 1')
        legacy=repair_prompt('task','def f(): return 1',targeted=False)
        self.assertEqual(first,legacy)
        retry=repair_prompt('task','def f(): return 1','def f(): return 1','bad')
        old_retry=repair_prompt('task','def f(): return 1','def f(): return 1','bad',targeted=False)
        self.assertIn('change the algorithm',retry['messages'][1]['content'])
        self.assertNotIn('change the algorithm',old_retry['messages'][1]['content'])

    def test_rebuild_uses_evidence_without_previous_source(self):
        api=API(['def f(x): return x # unique previous code','def f(x): return x+1'])
        rows=solve(api,'Increment f','def f(x): return x','assert f(1)==2',time.monotonic()+30)
        self.assertEqual([r['status'] for r in rows],['failed','passed'])
        retry=api.payloads[1]
        self.assertNotIn('unique previous code',str(retry))
        self.assertIn('Solve again',str(retry))
        self.assertIn('left',str(retry))
        self.assertEqual(retry['temperature'],0.2)
        self.assertEqual(retry['seed'],43)
        self.assertEqual(api.payloads[0]['temperature'],0)
        with self.assertRaises(ValueError):
            solve(api,'task','pass','',time.monotonic()+30,retry_mode='unknown')

    def test_timeout_stops_and_no_budget_no_call(self):
        api=API([TimeoutError('timeout')])
        rows=solve(api,'task','def f(): pass','assert False',time.monotonic()+30,3)
        self.assertEqual(len(rows),1);self.assertEqual(rows[0]['status'],'inference_error')
        self.assertEqual(solve(api,'task','pass','',time.monotonic()-1),[])
        with self.assertRaises(ValueError):solve(api,'task','pass','',time.monotonic()+30,4)

    def test_warm_server_and_separate_results(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);directory=root/'coding-assessments'/'test'
            api=API([x[3] for x in EVAL]);loads=[]
            @contextlib.contextmanager
            def server(*a,**kw):loads.append(1);yield api
            r=assess(root,directory,90,attempts=2,authorized=True,server_factory=server,wrap_api=lambda a,d:a)
            self.assertEqual(loads,[1]);self.assertEqual(r['first_passed'],len(EVAL))
            self.assertEqual(r['passed'],len(EVAL));self.assertEqual(r['model_calls'],len(EVAL))
            self.assertEqual(len(list((directory/'responses').glob('*.txt'))),len(EVAL))
            self.assertEqual(json.loads((directory/'result.json').read_text()),r)

    def test_authorization_and_timeout_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);out=root/'coding-assessments'/'test'
            with self.assertRaises(ValueError):assess(root,out)
            self.assertFalse(out.exists())
            @contextlib.contextmanager
            def server(*a,**kw):yield API([TimeoutError('timeout')])
            r=assess(root,out,30,authorized=True,server_factory=server,wrap_api=lambda a,d:a)
            self.assertEqual(r['model_calls'],1)
            self.assertEqual(r['rows'][0]['status'],'inference_error')
            self.assertEqual(r['rows'][1]['status'],'unattempted')

    def test_subset_and_feedback_modes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);out=root/'coding-assessments'/'subset'
            api=API([EVAL[0][3]])
            @contextlib.contextmanager
            def server(*a,**kw):yield api
            r=assess(root,out,30,authorized=True,server_factory=server,wrap_api=lambda a,d:a,
                     task_ids=[EVAL[0][0]],feedback_mode='plain')
            self.assertEqual(r['total'],1);self.assertEqual(r['passed'],1)
            self.assertEqual(r['protocol'],'raw-python-feedback-v1')
            with self.assertRaises(ValueError):
                assess(root,root/'coding-assessments'/'bad',authorized=True,task_ids=['unknown'])

    def test_single_file_json_failure_switches_to_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp);work=base/'work';work.mkdir();(work/'a.py').write_text('def f(): return 1\n')
            check=base/'check.py'
            check.write_text('import sys\nsys.path.insert(0, ".")\nfrom a import f\nassert f()==2\n')
            ws=CandidateWorkspace(work,base/'state','a.py',[sys.executable,str(check)])
            api=API(['{"edits":', 'def f(): return 2'])
            @contextlib.contextmanager
            def server(*a,**kw):yield api
            try:
                r=run_patch_first(ws,'Fix f to return 2',ws.state/'cp.json',base,8081,60,server,lambda a,d:a)
                self.assertEqual(r['status'],'verified',r)
                self.assertEqual(r['model_calls'],2)
                self.assertIn('Last failure',api.payloads[1]['messages'][1]['content'])
                self.assertIn('return 2',(work/'a.py').read_text())
            finally:ws.db.close()


if __name__=='__main__':unittest.main()
