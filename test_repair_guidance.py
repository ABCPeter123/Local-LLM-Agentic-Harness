import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from filewise import payload
from patch_first import patch_payload
from repair_guidance import retry_guidance


class Tests(unittest.TestCase):
    def test_evidence_selects_relevant_hints(self):
        self.assertIn('required exception',retry_guidance('AssertionError: expected ValueError'))
        self.assertIn('type, shape, order and formatting',retry_guidance('{"left":"1","right":"2"}'))
        self.assertIn('dictionary key',retry_guidance("TypeError: unhashable type: 'list'"))
        self.assertIn('missing-key',retry_guidance('KeyError: missing'))
        self.assertNotIn('required exception',retry_guidance('AssertionError: wrong result'))

    def test_syntax_rejection_uses_format_guidance(self):
        self.assertIn('delimiters',retry_guidance('SyntaxError: invalid syntax'))
        self.assertIn('delimiters',retry_guidance("Expecting ',' delimiter"))

    def test_patch_prompt_adds_guidance_only_for_retry(self):
        initial=patch_payload('task','source')
        retry=patch_payload('task','source','AssertionError: wrong')
        self.assertNotIn('Repair the cause',str(initial))
        self.assertIn('Repair the cause',str(retry))

    def test_filewise_retry_includes_guidance(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/'a.py').write_text('def f(): return 1\n')
            ws=SimpleNamespace(allowed={'a.py'},path=lambda name:root/name)
            req=payload(ws,'a.py','task',('hash',1,1,'def f(): return 1'), 'AssertionError: expected ValueError')
            self.assertIn('required exception',str(req))


if __name__=='__main__':unittest.main()
