"""Tests for content-free, bounded voice diagnostics."""
import json
from pathlib import Path
import tempfile
import unittest

from jarvis_audio_diagnostics import record


class AudioDiagnosticsTests(unittest.TestCase):
    def test_filters_content_and_invalid_measurements(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'audio-diagnostics.jsonl'
            record(path, 'capture', {'mode':'followup', 'endpoint':'settled',
                'outcome':'recognized', 'seconds':2.4, 'floor':float('nan'),
                'text':'private speech', 'audio':b'private', 'status':'private'})
            row = json.loads(path.read_text(encoding='utf8'))
            self.assertEqual(row['mode'], 'followup')
            self.assertEqual(row['seconds'], 2.4)
            self.assertNotIn('floor', row)
            self.assertNotIn('text', row)
            self.assertNotIn('audio', row)
            self.assertNotIn('status', row)

    def test_rotates_and_ignores_unknown_events(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'audio-diagnostics.jsonl'
            record(path, 'unknown', {'text':'private'})
            self.assertFalse(path.exists())
            record(path, 'health', {'status':'connected'})
            record(path, 'health', {'status':'reconnecting'}, limit=1)
            self.assertIn('connected', path.with_suffix('.jsonl.1').read_text(encoding='utf8'))
            self.assertEqual(json.loads(path.read_text(encoding='utf8'))['status'], 'reconnecting')


if __name__ == '__main__':unittest.main()
