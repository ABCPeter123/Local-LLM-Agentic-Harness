import unittest
from unittest.mock import patch

from jarvis_app_check import duplicate_id_repair, verify_and_repair


HTML = """<html><body><div id="output"></div><script>
function update() {
  const badge = document.createElement('div');
  badge.id = 'status';
  badge.textContent = 'Ready';
  document.getElementById('output').appendChild(badge);
}
update(); update();
</script></body></html>"""
FAILURE = {'error': "locator.waitFor: Error: strict mode violation: locator('#status') resolved to 2 elements:"}


class DuplicateIdRepairTests(unittest.TestCase):
    def test_reuses_proven_duplicate(self):
        fixed=duplicate_id_repair(HTML,[FAILURE])
        self.assertIn('document.getElementById("status") || document.createElement',fixed)
        self.assertIsNone(duplicate_id_repair(fixed,[FAILURE]))

    def test_requires_matching_failure_and_single_assignment(self):
        self.assertIsNone(duplicate_id_repair(HTML,[]))
        self.assertIsNone(duplicate_id_repair(HTML,[{'error':"locator('#other') timed out"}]))
        ambiguous=HTML.replace("badge.textContent", "badge.id = 'other'; badge.textContent")
        self.assertIsNone(duplicate_id_repair(ambiguous,[FAILURE]))

    def test_requires_append(self):
        self.assertIsNone(duplicate_id_repair(HTML.replace('appendChild(badge)','appendChild(other)'),[FAILURE]))

    def test_browser_rechecks_without_model_call(self):
        reports=[{'cases':[{'name':'status','passed':False,**FAILURE}]},
                 {'cases':[{'name':'status','passed':True}]}]
        class NoModel:
            def request(self,*args,**kwargs):
                raise AssertionError('Unexpected model call')
        with patch('jarvis_app_check.run_checks',side_effect=reports) as checks:
            result=verify_and_repair(NoModel(),HTML,'task',[['status',[]]],lambda *args:None)
        self.assertEqual(result['passed'],1)
        self.assertEqual(result['repairs'],1)
        self.assertEqual(checks.call_count,2)
        self.assertIn('document.getElementById("status") ||',result['html'])


if __name__=='__main__':
    unittest.main()
