"""Regression checks for model-independent repair completion and game routing."""
from pathlib import Path
import sys
import tempfile
import unittest

from jarvis import JarvisAgent
from jarvis_app_check import (duplicate_fraction_repair, extract_fenced_javascript, literal_division_format_repair,
                              minesweeper_checks, normalize_generated_checks, percentage_units_repair,
                              positive_count_repair)
from jarvis_app_system_probe import TASK as BILL_TASK
from jarvis_model_comparison import MINE_TASK, completed_decode_metrics
import json
from jarvis_site import eligible
from jarvis_tools import JarvisWorkspace


class RepairCompletionTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        base=Path(self.temp.name)
        self.root=base/'workspace';self.root.mkdir()
        self.ws=JarvisWorkspace(self.root,base/'state',True,commands=True,
                                verify=[sys.executable,'-c',"assert open('sample.py').read() == 'answer = 42\\n'"])
        self.ws.call('write_file',{'path':'sample.py','content':'answer = 42\n'})
        self.agent=JarvisAgent.__new__(JarvisAgent)
        self.agent.ws=self.ws;self.agent.require_changes=True
        self.agent.task='Fix sample.py and run the tests.'
        self.agent.receipts=[];self.agent.accept_test_pass=False
        self.events=[];self.agent.on_event=lambda kind,data:self.events.append((kind,data))

    def tearDown(self):
        self.ws.db.close();self.temp.cleanup()

    def test_runs_authorized_verifier_after_successful_script(self):
        result=self.agent.observe_tool_result('run_project',{'path':'sample.py'},'exit=0\n')
        self.assertIn('Authorized verification',result)
        self.assertEqual(self.ws.verified['exit'],0)
        self.assertTrue(self.agent.accept_test_pass)
        self.assertEqual(self.ws.verified['hashes'],self.ws.snapshot())
        self.assertIn('tool_result',[kind for kind,_ in self.events])

    def test_failed_verification_keeps_work_open(self):
        self.ws.verify_argv=[sys.executable,'-c','raise AssertionError("bad result")']
        result=self.agent.observe_tool_result('run_project',{'path':'sample.py'},'exit=0\n')
        self.assertIn('bad result',result)
        self.assertNotEqual(self.ws.verified['exit'],0)
        self.assertFalse(self.agent.accept_test_pass)

    def test_does_not_verify_unrelated_or_incomplete_work(self):
        for arguments,result in (({'path':'other.py'},'exit=0\n'),
                                 ({'path':'sample.py','arguments':['one']},'exit=0\n'),
                                 ({'path':'sample.py'},'exit=1\nfailed')):
            self.assertEqual(self.agent.observe_tool_result('run_project',arguments,result),result)
        self.ws.plan=['Edit','Test'];self.ws.plan_completed=1
        self.agent.observe_tool_result('run_project',{'path':'sample.py'},'exit=0\n')
        self.assertIsNone(self.ws.verified)

    def test_opening_page_keeps_follow_up_actions_available(self):
        self.agent.require_changes = False
        self.agent.task = 'Open the report and summarize the totals.'
        self.ws.opened_page = {'path': 'report.html', 'evidence': 'Report visible'}
        for tool in ('run_project', 'show_visual'):
            with self.subTest(tool=tool):
                self.assertIsNone(self.agent.finish_after_tool(tool))

    def test_does_not_finish_before_other_requested_actions(self):
        self.agent.task='Fix sample.py, run tests, and document the changes.'
        self.agent.observe_tool_result('run_project',{'path':'sample.py'},'exit=0\n')
        self.assertIsNone(self.ws.verified)


class StandardGameTests(unittest.TestCase):
    def test_game_request_reaches_browser_app_route(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertTrue(eligible(MINE_TASK,folder,False,None))
            self.assertFalse(eligible(MINE_TASK+' Update src/game.js.',folder,False,None))

    def test_standard_dimensions_use_real_browser_checks(self):
        self.assertEqual(minesweeper_checks(MINE_TASK),minesweeper_checks('Build minesweeper'))
        self.assertIsNotNone(minesweeper_checks('Build minesweeper with a 9x9 board and 10 mines'))

    def test_custom_dimensions_and_rules_stay_custom(self):
        for request in ('Build minesweeper with a 12x12 board',
                        'Build minesweeper with 9 by 9 board and 20 mines',
                        'Build minesweeper with custom rules'):
            self.assertIsNone(minesweeper_checks(request))


class GeneratedPlanTests(unittest.TestCase):
    def test_fenced_script_and_percentage_units(self):
        self.assertEqual(extract_fenced_javascript('Here is the code:\n```js\nlet x = 1;\n```'),
                         'let x = 1;')
        source=('<script>function toCents(v) { return Math.round(Number(v) * 100); }\n'
                'const bill = toCents(billInput.value); const tip = toCents(tipInput.value);\n'
                'const total = bill + tip;</script>')
        failure=[{'error':'Expected "14.38", found "16.25"'}]
        fixed=percentage_units_repair(source,failure,BILL_TASK)
        self.assertIn('bill + Math.round(bill * tip / 10000)',fixed)
        self.assertIsNone(percentage_units_repair(source,[],BILL_TASK))
        scaled=source.replace('bill + tip','Math.round(bill * (tip / 100))')
        self.assertIn('tip / 10000',percentage_units_repair(scaled,failure,BILL_TASK))

    def test_positive_count_and_rounding_check(self):
        failure=[{'error':'["valid","#people",false]: Expected validity false, found true'}]
        fixed=positive_count_repair('<input id="people" type="number">',failure,BILL_TASK)
        self.assertIn('min="1"',fixed)
        plan=[['Tip',[['fill','#bill','50'],['fill','#people','4'],['fill','#tip','15'],
                      ['click','#split'],['text','#share','14.38']]]]
        self.assertEqual(normalize_generated_checks(plan,BILL_TASK)[-1][0],'Uneven split rounding')

    def test_duplicate_fraction_repair_needs_browser_evidence(self):
        source=("<script>const dollars = Math.floor(centsValue / 100); "
                "return dollars.toLocaleString('en-US', {minimumFractionDigits:2, maximumFractionDigits:2}) + '.';</script>")
        failure=[{'error':'Expected "28.75", found "28.00.75"'}]
        self.assertIn('minimumFractionDigits:0, maximumFractionDigits:0',duplicate_fraction_repair(source,failure))
        self.assertIsNone(duplicate_fraction_repair(source,[]))

    def test_cents_formatting_syntax_is_repaired_only_with_evidence(self):
        html='<html><script>out.textContent = `${cents / 100.toFixed(2)}`;</script></html>'
        failure=[{'error':'JavaScript syntax error at HTML line 1'}]
        self.assertIn('(cents / 100).toFixed(2)',literal_division_format_repair(html,failure))
        self.assertIsNone(literal_division_format_repair(html,[{'error':'Expected value'}]))

    def test_output_validity_is_moved_to_the_invalid_input(self):
        plan=[['Valid',[['fill','#bill','50'],['click','#split'],
                         ['text','#share','28.75'],['valid','#share',True]]],
              ['Zero people',[['fill','#bill','100'],['fill','#people','0'],['click','#split'],
                               ['text','#share','0'],['valid','#share',False]]],
              ['Negative bill',[['fill','#bill','-20'],['fill','#people','1'],['click','#split'],
                                ['valid','#share',False]]]]
        fixed=normalize_generated_checks(plan,BILL_TASK)
        self.assertNotIn(['valid','#share',True],fixed[0][1])
        self.assertIn(['valid','#people',False],fixed[1][1])
        self.assertNotIn(['text','#share','0'],fixed[1][1])
        self.assertIn(['valid','#bill',False],fixed[2][1])

    def test_validation_message_is_not_compared_to_a_number_input(self):
        plan=[['Negative',[['fill','#bill','-20'],['click','#split'],
                            ['text','#bill','Please enter a positive number.']]]]
        self.assertIn(['valid','#bill',False],normalize_generated_checks(plan,BILL_TASK)[0][1])

    def test_ambiguous_output_validity_requires_replanning(self):
        plan=[['Invalid',[['fill','#bill','-1'],['fill','#tip','-2'],['click','#split'],
                          ['valid','#share',False]]]]
        with self.assertRaises(ValueError):normalize_generated_checks(plan,BILL_TASK)

    def test_decode_rate_excludes_unfinished_samples(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'events.jsonl'
            rows=[{'kind':'model_metrics','data':{'final':True,'predicted_n':20,'predicted_ms':1000}},
                  {'kind':'model_metrics','data':{'final':False,'tokens':999}}]
            path.write_text('\n'.join(map(json.dumps,rows)),encoding='utf8')
            metrics=completed_decode_metrics(path)
            self.assertEqual(metrics['decode_tps'],20)
            self.assertEqual(metrics['completed_requests'],1)


if __name__=='__main__':unittest.main()
