import hashlib
import tempfile
import unittest
from pathlib import Path
from source_review import inspect_source, preview_patch


class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name); self.file = self.root / 'sample.py'

    def test_long_line_reconstructs_exact_source(self):
        raw = ('x = ' + repr('a' * 7000) + '\r\ny = 2\r\n').encode()
        self.file.write_bytes(raw)
        pos = {'start': 1, 'column': 1}; chunks = []
        while pos:
            result = inspect_source(self.root, 'sample.py', limit=1000, **pos)
            chunks.extend(s['text'] for s in result['segments']); pos = result['next']
        self.assertEqual(''.join(chunks).encode(), raw)
        self.assertEqual(result['revision'], hashlib.sha256(raw).hexdigest())

    def test_duplicate_lines_can_be_replaced_without_exact_match(self):
        raw = b'x = 1\r\nx = 1\r\ny = 2\r\n'; self.file.write_bytes(raw)
        rev = inspect_source(self.root, 'sample.py')['revision']
        result = preview_patch(self.root, 'sample.py', rev, [{'start': 2, 'end': 2, 'replacement': 'x = 3\n'}])
        self.assertIn('+x = 3\r\n', result['patch'])
        self.assertEqual(result['candidate_revision'], hashlib.sha256(b'x = 1\r\nx = 3\r\ny = 2\r\n').hexdigest())
        self.assertEqual(self.file.read_bytes(), raw)

    def test_multiple_hunks_and_no_newline(self):
        self.file.write_bytes(b'x = 1\ny = 2\nz = 3')
        rev = inspect_source(self.root, 'sample.py')['revision']
        result = preview_patch(self.root, 'sample.py', rev, [{'start': 3, 'end': 3, 'replacement': 'z = 4'}, {'start': 1, 'end': 1, 'replacement': 'x = 0\n'}])
        self.assertIn('\\ No newline at end of file', result['patch'])
        self.assertEqual(result['candidate_revision'], hashlib.sha256(b'x = 0\ny = 2\nz = 4').hexdigest())

    def test_stale_overlap_syntax_and_scope_rejected(self):
        self.file.write_text('x = 1\ny = 2\n'); rev = inspect_source(self.root, 'sample.py')['revision']
        with self.assertRaises(ValueError): preview_patch(self.root, 'sample.py', 'bad', [{'start': 1, 'end': 1, 'replacement': 'x = 2\n'}])
        with self.assertRaises(ValueError): preview_patch(self.root, 'sample.py', rev, [{'start': 1, 'end': 2, 'replacement': ''}, {'start': 2, 'end': 2, 'replacement': ''}])
        with self.assertRaises(SyntaxError): preview_patch(self.root, 'sample.py', rev, [{'start': 1, 'end': 1, 'replacement': 'def \n'}])
        with self.assertRaises(ValueError): inspect_source(self.root, '../outside.py')
        self.assertEqual(self.file.read_text(), 'x = 1\ny = 2\n')

    def test_read_only_model_review_tools(self):
        import json
        from agent import Agent, Workspace
        from test_agent import Fake
        self.file.write_text('x = 1\nx = 1\n')
        state = tempfile.TemporaryDirectory(); self.addCleanup(state.cleanup)
        ws = Workspace(self.root, state.name, False)
        self.addCleanup(ws.db.close)
        ws.review_tools = True
        agent = Agent(Fake([]), ws, 'Review sample.py', Path(state.name)/'cp.json')
        names = {t['function']['name'] for t in agent.payload()['tools']}
        self.assertTrue({'inspect_source', 'preview_lines'} <= names)
        self.assertNotIn('edit_file', names)
        read = json.loads(ws.call('inspect_source', {'path':'sample.py'}))
        result = json.loads(ws.call('preview_lines', {'path':'sample.py', 'revision':read['revision'], 'edits_json':json.dumps([{'start':2,'end':2,'replacement':'x = 2\n'}])}))
        self.assertFalse(result['source_modified'])
        self.assertIn('+x = 2', result['patch'])
        self.assertEqual(self.file.read_text(), 'x = 1\nx = 1\n')
        ws.allow_write = True
        self.assertIn('ERROR', ws.call('preview_lines', {'path':'sample.py'}))

    def test_empty_and_eof(self):
        self.file.write_bytes(b''); self.assertEqual(inspect_source(self.root, 'sample.py')['segments'], [])
        self.file.write_bytes(b'x = 1'); self.assertIsNone(inspect_source(self.root, 'sample.py', start=2)['next'])


if __name__ == '__main__': unittest.main()
