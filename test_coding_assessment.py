import json
import tempfile
import unittest
from pathlib import Path
from coding_curriculum import EVAL, TRAIN
from coding_assessment import prepare, score, compare, run_checks, suite_id


class Tests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)

    def test_all_reference_answers_and_originals(self):
        good=prepare(self.root/'good'); bad=prepare(self.root/'bad')
        for key, _, old, new, _ in EVAL:
            (good/'answers'/(key+'.py')).write_text(new,encoding='utf8')
            (bad/'answers'/(key+'.py')).write_text(old,encoding='utf8')
        a=score(bad,'original',reviewed=True); b=score(good,'reference',reviewed=True)
        self.assertEqual(a['passed'],0,a); self.assertEqual(b['passed'],len(EVAL),b)
        result=compare(bad/'result-original.json',good/'result-reference.json')
        self.assertEqual(result['change_percentage_points'],100)
        self.assertEqual(set(result['newly_passed']),{x[0] for x in EVAL})
        self.assertEqual(b['suite_sha256'],suite_id())

    def test_prompts_no_reference_or_checks_and_review_required(self):
        work=prepare(self.root/'assessment')
        for key,task,old,new,checks in EVAL:
            text=(work/'prompts'/(key+'.txt')).read_text(encoding='utf8')
            self.assertIn(old,text); self.assertNotIn(new,text); self.assertNotIn(checks,text)
        self.assertFalse({x[0] for x in EVAL}&{x[0] for x in TRAIN})
        with self.assertRaisesRegex(ValueError,'Review'):score(work,'not-reviewed')
        self.assertFalse((work/'result-not-reviewed.json').exists())
        result=score(work,'empty',reviewed=True)
        self.assertEqual(result['submitted'],0); self.assertEqual(result['pass_rate'],0)
        with self.assertRaises(FileExistsError):score(work,'empty',reviewed=True)

    def test_bad_syntax_early_exit_and_timeout(self):
        self.assertEqual(run_checks(b'def broken(', 'pass', 5)['status'],'invalid')
        r=run_checks(b'import sys\nsys.exit(0)\n','raise AssertionError("must run")',5)
        self.assertEqual(r['status'],'failed');self.assertIn('before completing',r['diagnostic'])
        r=run_checks(b'import time\ntime.sleep(3)\n','pass',1)
        self.assertEqual(r['status'],'timeout')

    def test_changed_prompt_and_report_mismatch(self):
        work=prepare(self.root/'assessment')
        (work/'prompts'/(EVAL[0][0]+'.txt')).write_text('changed')
        with self.assertRaisesRegex(ValueError,'Prompt changed'):score(work,'bad',reviewed=True)
        good=prepare(self.root/'other'); score(good,'empty',reviewed=True)
        p=good/'result-empty.json'; obj=json.loads(p.read_text()); obj['suite_sha256']='other'
        q=good/'wrong.json';q.write_text(json.dumps(obj))
        with self.assertRaisesRegex(ValueError,'different assessment'):compare(p,q)


if __name__=='__main__': unittest.main()
