import unittest
from types import SimpleNamespace

from agent import calculate
from jarvis_fast_math import answer


class FastMathTests(unittest.TestCase):
    def test_exact_decimal_and_fraction(self):
        self.assertEqual(answer('What is 0.1 + 0.2?')['answer'], '0.1 + 0.2 = 0.3')
        self.assertEqual(answer('calculate 1 / 3')['answer'], '1 / 3 = 1/3')
        self.assertEqual(calculate('0.100000000000000001 + 0.2'), '300000000000000001/1000000000000000000')
        self.assertEqual(answer('compute (12 + 3) * 4')['answer'], '(12 + 3) * 4 = 60')

    def test_only_explicit_math_is_routed(self):
        for task in ('What is 2 + 2 in dollars?', 'What is Python?', 'calculate 2 +',
                     'write a calculator app', 'what is 42?'):
            self.assertIsNone(answer(task),task)
        self.assertIn('undefined',answer('what is 1 / 0?')['answer'])
        with self.assertRaises(ValueError):calculate('1e99999999999999999999')

    def test_jarvis_answers_without_a_model_call(self):
        from jarvis import execute_task
        def unexpected(*args, **kwargs):
            raise AssertionError('Unexpected model call')
        result=execute_task(SimpleNamespace(request=unexpected),None,None,'calculate 1.25 + 2.75',[],
            commands=False,web=False,servers={},read_only=True,verify=None,budget=10,steps=2,rounds=1)
        self.assertEqual(result['answer'],'1.25 + 2.75 = 4')


if __name__ == '__main__':unittest.main()
