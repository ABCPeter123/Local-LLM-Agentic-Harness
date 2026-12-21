import unittest
from pathlib import Path
from unittest.mock import patch

from jarvis_lookup_tuning_probe import (
    DEFAULT_MODES, MODE_BATCH, MODES, corpus, edit_workloads, matches_edit, quality_notes,
)
from jarvis_ssd_lookup_probe import server_command


class LookupTuningTests(unittest.TestCase):
    def test_long_drafts_have_room_in_the_batch(self):
        self.assertNotIn('long_cold',DEFAULT_MODES)
        for mode,batch in MODE_BATCH.items():
            draft_max=MODES[mode][0]['--spec-ngram-mod-n-max']
            self.assertGreater(int(batch['--batch-size']),draft_max)
            self.assertGreater(int(batch['--ubatch-size']),draft_max)

    def test_lookup_options_are_validated_and_passed_to_server(self):
        flag='--spec-ngram-mod-n-match'
        with patch('jarvis_ssd_lookup_probe.engine.command',return_value=['server','--spec-type','x']):
            cmd=server_command(Path('.'),flag,{},'baseline',None,'key',{flag:16})
            self.assertEqual(cmd[cmd.index(flag)+1],'16')
            with self.assertRaises(ValueError):
                server_command(Path('.'),flag,{},'baseline',None,'key',{flag:0})
            with self.assertRaises(ValueError):
                server_command(Path('.'),flag,{},'baseline',None,'key',{'--unsafe':1})

    def test_corpus_and_checks(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(ValueError): corpus(Path(d))
            (Path(d)/'jarvis_speed_log.py').write_text('value = 1',encoding='utf8')
            text,manifest=corpus(Path(d))
            self.assertIn('value = 1',text)
            self.assertEqual(manifest[0]['path'],'jarvis_speed_log.py')
        self.assertTrue(quality_notes('python','```python\nx = 1\n```')['python_parses'])
        self.assertFalse(quality_notes('web_app','<html>')['html_closed'])

    def test_edits_require_exact_preservation(self):
        self.assertTrue(matches_edit('```python\nx = 1\n```','x = 1\n'))
        self.assertFalse(matches_edit('x = 2','x = 1'))
        prompts,expected=edit_workloads(Path(__file__).parent)
        self.assertEqual(prompts.keys(),expected.keys())


if __name__=='__main__':
    unittest.main()
