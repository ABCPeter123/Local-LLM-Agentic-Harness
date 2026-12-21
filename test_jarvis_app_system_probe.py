from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from jarvis_app_system_probe import acceptance_cases, run_trial


class AppSystemProbeTests(unittest.TestCase):
    def test_only_independent_browser_success_passes(self):
        def execute(api,workspace,*args,**kwargs):
            (workspace/'index.html').write_text('<html></html>',encoding='utf8')
            return {'status':'verified','preview_path':'index.html'}
        for passed in (True,False):
            with self.subTest(passed=passed), tempfile.TemporaryDirectory() as tmp:
                report={'cases':[{'passed':passed} for _ in acceptance_cases()]}
                with patch('jarvis_app_system_probe.execute_task',side_effect=execute), \
                     patch('jarvis_app_system_probe.run_checks',return_value=report):
                    result=run_trial(object(),Path(tmp)/'trial')
                self.assertEqual(result['passed'],passed)
                self.assertTrue((Path(tmp)/'trial'/'report.json').is_file())


if __name__=='__main__':unittest.main()
