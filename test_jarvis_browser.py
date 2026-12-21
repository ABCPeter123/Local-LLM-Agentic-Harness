"""Opt-in integration tests for the isolated browser checker."""
import os
import unittest

from jarvis_app_check import run_checks


@unittest.skipUnless(os.environ.get('JARVIS_BROWSER_TESTS') == '1', 'Set JARVIS_BROWSER_TESTS=1 to run browser tests')
class BrowserCheckTests(unittest.TestCase):
    def test_cases_have_independent_state_and_can_read_input_values(self):
        html = """<html><body>
        <input id="color" type="color" value="#112233">
        <button id="go" onclick="document.querySelector('#out').textContent='done'">Go</button>
        <div id="out">ready</div></body></html>"""
        cases = [
            ['Click', [['click', '#go'], ['text', '#out', 'done']]],
            ['Fresh page', [['text', '#color', '#112233'], ['value', '#out', 'ready'], ['click', '#go']]],
            ['Color input', [['fill', '#color', '#445566'], ['value', '#color', '#445566']]],
        ]
        report = run_checks(html, cases)
        self.assertNotIn('error', report)
        self.assertEqual([case['passed'] for case in report['cases']], [True, True, True], report)

    def test_syntax_errors_are_reported_for_all_cases(self):
        cases = [['One', [['click', '#go'], ['text', '#out', 'done']]],
                 ['Two', [['click', '#go'], ['text', '#out', 'done']]]]
        report = run_checks('<html><body><script>const = ;</script></body></html>', cases)
        self.assertEqual(report['diagnostic']['kind'], 'javascript-syntax')
        self.assertEqual([case['passed'] for case in report['cases']], [False, False])


if __name__ == '__main__':
    unittest.main()
