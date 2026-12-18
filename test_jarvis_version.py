import subprocess
import sys
import unittest
from jarvis_ui import Hub
from jarvis_version import VERSION


class VersionTests(unittest.TestCase):
    def test_cli_version(self):
        result=subprocess.run([sys.executable,'jarvis.py','--version'],capture_output=True,text=True,check=True)
        self.assertEqual(result.stdout.strip(),'JARVIS V'+VERSION)

    def test_backend_version(self):
        self.assertEqual(Hub().snapshot(0)['version'],VERSION)


if __name__=='__main__':unittest.main()
