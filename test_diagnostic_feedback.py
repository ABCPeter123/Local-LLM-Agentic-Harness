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
