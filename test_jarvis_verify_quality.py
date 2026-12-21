import json
import os
from pathlib import Path
import py_compile
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from jarvis_quality_probe import TASKS, assess, summarize


class VerificationQualityTests(unittest.TestCase):
    def test_focused_runner_ignores_stale_workspace_bytecode(self):
        runner=Path(__file__).with_name('jarvis_test_runner.py')
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            source=root/'example.py'
            source.write_text('value = 1\n',encoding='utf8')
            stamp=source.stat().st_mtime_ns
            py_compile.compile(str(source),doraise=True)
            source.write_text('value = 2\n',encoding='utf8')
            os.utime(source,ns=(stamp,stamp))
            (root/'test_example.py').write_text(
                'import unittest, example\nclass TestExample(unittest.TestCase):\n'
                '    def test_value(self): self.assertEqual(example.value, 2)\n',encoding='utf8')
            result=subprocess.run([sys.executable,str(runner),'--root',str(root),'test_example'],
                                  cwd=root,capture_output=True,text=True)
            self.assertEqual(result.returncode,0,result.stderr)

    def test_static_only_and_partial_coverage_are_not_verified(self):
        script = Path(__file__).with_name('jarvis_verify.py')
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root/'a.py').write_text('value = 1\n', encoding='utf8')
            (root/'b.py').write_text('value = 2\n', encoding='utf8')
            (root/'index.html').write_text('<html><body>Hi</body></html>', encoding='utf8')
            def verify(*names):
                return subprocess.run([sys.executable, str(script), '--workspace', str(root),
                                       '--changed', *names], capture_output=True, text=True)
            self.assertEqual(verify('a.py').returncode, 3)
            self.assertEqual(verify('index.html').returncode, 3)
            (root/'test_a.py').write_text(
                'import unittest\nimport a\nclass TestA(unittest.TestCase):\n'
                '    def test_value(self): self.assertEqual(a.value, 1)\n', encoding='utf8')
            self.assertEqual(verify('a.py').returncode, 0)
            partial = verify('a.py', 'b.py')
            self.assertEqual(partial.returncode, 3)
            self.assertIn('b.py', partial.stdout)
            (root/'a.py').write_text('value = 0\n', encoding='utf8')
            self.assertEqual(verify('a.py').returncode, 1)
            (root/'test_a.py').write_text('import a\n', encoding='utf8')
            self.assertEqual(verify('a.py').returncode, 3)
            (root/'test_a.py').write_text(
                'import unittest\nimport a\n@unittest.skip("not available")\n'
                'class TestA(unittest.TestCase):\n    def test_value(self): pass\n', encoding='utf8')
            self.assertEqual(verify('a.py').returncode, 3)

    def test_quality_probe_requires_correct_complete_results(self):
        self.assertTrue(assess('ledger', json.dumps({
            'balances': [951, 1431, 1306, 1356], 'final': 1356, 'debits': 424}))['passed'])
        self.assertFalse(assess('ledger', '{"final":1356}')['passed'])
        with patch('jarvis_quality_probe.run_checks', return_value={'cases': [{'passed': True}]}):
            self.assertFalse(assess('widget', '<html></html>')['passed'])
        rows = [{'mode': 'current', 'task': name, 'request_seconds': 1,
                 'timings': {'predicted_per_second': 40}, 'quality': {'passed': True}}
                for name in TASKS]
        self.assertTrue(summarize(rows, ['current'], 1)['current']['eligible'])
        rows[0]['quality']['passed'] = False
        self.assertFalse(summarize(rows, ['current'], 1)['current']['eligible'])


if __name__ == '__main__':
    unittest.main()
