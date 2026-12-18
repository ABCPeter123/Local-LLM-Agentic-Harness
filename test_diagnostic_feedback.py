import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from diagnostic_feedback import diagnose, feedback_for
from diagnostic_driver import Instrument
import ast


class Tests(unittest.TestCase):
    def test_actual_expected_and_single_evaluation(self):
        candidate=b'def twice(x):\n    return x*2\n'
        checks='assert twice(3) == 7'
        result=diagnose(candidate,checks,5)
        self.assertEqual(result['exception'],'AssertionError')
        self.assertIn('left=6',result['message'])
        self.assertIn('right=7',result['message'])
        self.assertEqual(result['line'],1)
        ns={'__localai_compare__':lambda *args:None,'f':lambda:1}
        tree=ast.fix_missing_locations(Instrument('assert f() == 1').visit(ast.parse('assert f() == 1')))
        exec(compile(tree,'checks.py','exec'),ns)

    def test_exception_and_locals(self):
        result=diagnose(b'def f(x):\n    raise ValueError("bad")\n',
                        'args=(1,2)\nassert f(args)==0',5)
        self.assertEqual(result['exception'],'ValueError')
        self.assertIn('args',result['values'])
        self.assertEqual(result['line'],2)

    def test_custom_message_and_chain_preserved(self):
        result=diagnose(b'def f(): return 0\n','assert f()==1, "custom"',5)
        self.assertIn("message='custom'",result['message'])
        self.assertIn('left=0',result['message'])
        result=diagnose(b'def f(): return 0\n','assert 1 < f() < 3',5)
        self.assertEqual(result['exception'],'AssertionError')

    def test_lazy_message_and_single_evaluation(self):
        source='calls=[]\ndef f():\n    calls.append(1)\n    return len(calls)\n'
        result=diagnose(source.encode(),'assert f()==1, 1/0\nassert f()==3, "second"',5)
        self.assertIn('left=2',result['message'])
        self.assertIn('right=3',result['message'])
        self.assertIn('second',result['message'])

    def test_collects_multiple_independent_failures(self):
        candidate=b'def f(x): return x\n'
        checks='for x,want in [(1,2),(2,3),(3,3)]:\n    assert f(x)==want, (x,want)\nassert f(4)==5'
        result=diagnose(candidate,checks,5,collect=True)
        failures=result['failures']
        self.assertEqual(len(failures),3)
        self.assertEqual(failures[0]['left'],'1')
        self.assertEqual(failures[0]['right'],'2')
        self.assertEqual(failures[1]['context']['x'],'2')
        self.assertEqual(failures[2]['left'],'4')
        self.assertIn('failures',feedback_for(candidate,checks,{'status':'failed','diagnostic':'old'},5,collect=True))

    def test_collection_is_bounded_and_exceptions_reported(self):
        result=diagnose(b'def f(x): return 0\n','for x in range(20):\n    assert f(x)==99',5,collect=True)
        self.assertEqual(len(result['failures']),4)
        result=diagnose(b'def f(): raise ValueError("bad")\n','assert f()==1',5,collect=True)
        self.assertEqual(result['failures'][0]['exception'],'ValueError')

    def test_and_reports_failing_operand_and_short_circuits(self):
        candidate=b'def label(x): return str(x)\ndef crash(): raise RuntimeError()\n'
        checks='assert label(-1)=="-1" and label(1)=="1.00" and crash()'
        result=diagnose(candidate,checks,5,collect=True)['failures'][0]
        self.assertEqual(result['assertion'],'label(1)=="1.00"')
        self.assertEqual(result['left'],"'1'")
        self.assertEqual(result['right'],"'1.00'")

    def test_records_call_when_expected_exception_is_missing(self):
        candidate=b'def visit(graph): return list(graph)\n'
        checks='try:\n    visit({"x":["x"]})\nexcept ValueError:\n    pass\nelse:\n    raise AssertionError("expected ValueError")'
        failure=diagnose(candidate,checks,5,collect=True)['failures'][0]
        self.assertEqual(failure['exception'],'AssertionError')
        self.assertIn('visit(',failure['last_call']['expression'])
        self.assertEqual(failure['last_call']['returned'],"['x']")

    def test_records_assigned_candidate_call_for_comparison(self):
        candidate=b'def f(x): return x[::-1]\n'
        checks='actual=f([1,2,3])\nassert actual==[1,2,3]'
        failure=diagnose(candidate,checks,5,collect=True)['failures'][0]
        self.assertEqual(failure['last_call']['expression'],'f([1,2,3])')
        self.assertEqual(failure['last_call']['returned'],'[3, 2, 1]')

    def test_exception_in_assertion_shows_candidate_frame_and_call(self):
        candidate=b'def visit(graph):\n    if not isinstance(graph,list):\n        raise ValueError("list required")\n'
        failure=diagnose(candidate,'assert visit({"a":[]}) == []',5,collect=True)['failures'][0]
        self.assertEqual(failure['exception'],'ValueError')
        self.assertEqual(failure['candidate_frame']['function'],'visit')
        self.assertIn("'a'",failure['candidate_frame']['arguments']['graph'])
        self.assertIn('raise ValueError',failure['candidate_frame']['source'])
        self.assertIn('visit(',failure['last_call']['expression'])
        self.assertIn('ValueError',failure['last_call']['raised'])

    def test_assertion_calls_are_evaluated_once(self):
        candidate=b'calls=[]\ndef f():\n    calls.append(1)\n    return len(calls)\n'
        failure=diagnose(candidate,'assert f()==2',5,collect=True)['failures'][0]
        self.assertEqual(failure['left'],'1')
        self.assertEqual(failure['last_call']['returned'],'1')

    def test_large_feedback_keeps_valid_json(self):
        detail={'failures':[{'assertion':'x'*300,'left':'a'*400,'right':'b'*400,
                             'context':{'x':'z'*400},'last_call':{'expression':'f(x)','returned':'y'*400}}]*4}
        with patch('diagnostic_feedback.diagnose',return_value=detail):
            text=feedback_for(b'pass','',{'status':'failed'},collect=True)
        self.assertLessEqual(len(text),1400)
        decoded=json.loads(text.removeprefix('Diagnostic rerun: '))
        self.assertTrue(decoded['failures'])
        self.assertIn('last_call',decoded['failures'][0])

    def test_large_exception_keeps_frame_and_arguments(self):
        detail={'failures':[{'exception':'ValueError','message':'m'*1000,
            'candidate_frame':{'function':'f','source':'s'*240,
                               'arguments':{str(i):'x'*400 for i in range(6)}},
            'last_call':{'expression':'f(x)','raised':'ValueError'}}]}
        with patch('diagnostic_feedback.diagnose',return_value=detail):
            text=feedback_for(b'pass','',{'status':'failed'},collect=True)
        decoded=json.loads(text.removeprefix('Diagnostic rerun: '))
        self.assertIn('arguments',decoded['failures'][0]['candidate_frame'])
        self.assertLessEqual(len(text),1400)

    def test_fallback_and_no_extra_pass(self):
        original={'status':'failed','diagnostic':'original failure'}
        with patch('diagnostic_feedback.diagnose',return_value={'exception':'ValueError','message':'bad'}):
            text=feedback_for(b'pass','assert False',original,5)
            self.assertIn('ValueError',text)
        with patch('diagnostic_feedback.diagnose',side_effect=AssertionError('must not run')):
            self.assertEqual(feedback_for(b'pass','',{'status':'passed'},5),'')
        with patch('diagnostic_feedback.diagnose',return_value={}):
            self.assertEqual(feedback_for(b'pass','',original,5),'original failure')

    def test_original_scoring_remains_authoritative(self):
        from coding_assessment import run_checks
        result=run_checks(b'def f(): return 0\n','assert f()==1',5)
        self.assertEqual(result['status'],'failed')
        self.assertIn('left=0',feedback_for(b'def f(): return 0\n','assert f()==1',result,5))
        self.assertEqual(result['status'],'failed')


if __name__=='__main__':unittest.main()
