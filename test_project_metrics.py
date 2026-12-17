"""Acceptance and edge-case coverage for the shipped reporting feature."""
import copy
import unittest
from engineering_demo import METRICS, DASHBOARD
from project_metrics import summarize_tasks


class Tests(unittest.TestCase):
    def test_original_metrics_contract(self):
        exec(compile(METRICS, '<metrics acceptance>', 'exec'), {})

    def test_original_dashboard_contract(self):
        exec(compile(DASHBOARD, '<dashboard acceptance>', 'exec'), {})

    def test_dashboard_failure_reports_expected_and_actual(self):
        from unittest.mock import patch
        from project_dashboard import render
        def wrong(*args, **kwargs):
            page = render(*args, **kwargs)
            page.write_text(page.read_text(encoding='utf8').replace('Remaining tasks<strong>1</strong>', 'Remaining tasks<strong>99</strong>'), encoding='utf8')
            return page
        with patch('project_dashboard.render', side_effect=wrong):
            with self.assertRaises(AssertionError) as error:
                exec(compile(DASHBOARD, '<dashboard acceptance>', 'exec'), {})
        self.assertIn('Remaining tasks<strong>1</strong>', str(error.exception))
        self.assertIn('Remaining tasks<strong>99</strong>', str(error.exception))

    def test_multiple_status_counts_and_no_mutation(self):
        rows = {'a': {'status': 'verified', 'tokens': 10},
                'b': {'status': 'verified', 'model_calls': 2},
                'c': {'status': 'pending'}, 'd': {'status': 'pending'}}
        before = copy.deepcopy(rows)
        self.assertEqual(summarize_tasks(rows), {
            'total': 4, 'verified': 2, 'remaining': 2,
            'model_calls': 2, 'tokens': 10,
            'statuses': {'verified': 2, 'pending': 2}})
        self.assertEqual(rows, before)


if __name__ == '__main__':
    unittest.main()
