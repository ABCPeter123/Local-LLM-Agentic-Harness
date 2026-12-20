import json
from pathlib import Path
import re
import sys
import tempfile
import unittest
import zipfile

from jarvis import execute_task
from jarvis_chats import ChatStore
from jarvis_dashboard_builder import matches
from jarvis_filesystem import identity, read_path
from jarvis_tools import JarvisWorkspace
from agent import Agent, spec


class V28Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.root = self.base / 'project'
        self.root.mkdir()
        self.state = self.base / 'state'

    def workspace(self, system_read=True):
        ws = JarvisWorkspace(self.root, self.state, True, system_read=system_read)
        self.addCleanup(ws.db.close)
        return ws

    def test_external_and_ignored_read_without_external_write(self):
        external = self.base / 'notes.txt'
        external.write_text('outside text\nsecond line', encoding='utf8')
        ignored = self.root / '.venv' / 'info.txt'
        ignored.parent.mkdir()
        ignored.write_text('inside ignored', encoding='utf8')
        ws = self.workspace()
        self.assertIn('outside text', ws.call('read_file', {'path':str(external)}))
        self.assertIn('inside ignored', ws.call('read_file', {'path':'.venv/info.txt'}))
        self.assertEqual(Path(identity(ws, str(external))), external.resolve())
        self.assertIn('notes.txt', ws.call('list_files', {'path':str(self.base)}))
        self.assertIn('notes.txt', ws.call('find_files', {'query':'notes', 'path':str(self.base)}))
        self.assertIn('outside text', ws.call('search', {'query':'outside text', 'path':str(self.base)}))
        self.assertIn('.venv', ws.call('list_files', {'path':'.'}))
        self.assertIn('info.txt', ws.call('find_files', {'query':'info.txt','include_ignored':1}))
        self.assertIn('More entries', ws.call('list_files', {'path':str(self.base),'limit':1}))
        self.assertTrue(ws.call('write_file', {'path':str(external),'content':'bad'}).startswith('ERROR'))
        self.assertEqual(external.read_text(encoding='utf8'), 'outside text\nsecond line')
        secret = self.base / '.env'
        secret.write_text('secret', encoding='utf8')
        with self.assertRaises(ValueError):read_path(ws, str(secret))

    def test_opt_in_and_office_preview(self):
        outside = self.base / 'sample.docx'
        with zipfile.ZipFile(outside, 'w') as z:
            z.writestr('word/document.xml', '<root><t>Hello document</t></root>')
        ws = self.workspace(False)
        self.assertTrue(ws.call('read_file', {'path':str(outside)}).startswith('ERROR'))
        ws.system_read = True
        self.assertIn('Hello document', ws.call('read_file', {'path':str(outside)}))

    def test_large_log_and_utf16_preview(self):
        ws = self.workspace()
        log = self.base / 'large.log'
        log.write_text('needle\nsecond line\n' + 'x' * 4_100_000, encoding='utf8')
        self.assertIn('2: second line', ws.call('read_file', {'path':str(log),'start':2,'end':2}))
        self.assertIn('needle', ws.call('search', {'path':str(log),'query':'needle'}))
        text = self.root / 'unicode.txt'
        text.write_text('hello unicode', encoding='utf-16')
        self.assertIn('hello unicode', ws.call('read_file', {'path':'unicode.txt'}))

    def test_dashboard_without_model_and_safe_data(self):
        (self.root / 'report.txt').write_text('hello', encoding='utf8')
        if sys.platform != 'win32':
            (self.root / 'evil<').mkdir()
            (self.root / 'evil<' / 'script>.txt').write_text('x', encoding='utf8')
        events = []
        class NoModel:
            profile = {}
            def request(self, *args, **kwargs):
                raise AssertionError('The simple dashboard should not call the model')
        result = execute_task(NoModel(), self.root, self.state, 'make me a dashboard', [],
            commands=False, web=False, servers={}, read_only=False, verify=None,
            budget=10, steps=5, rounds=1, on_event=lambda k,d:events.append((k,d)))
        self.assertEqual(result['status'], 'completed_unverified')
        files = list((self.root / 'jarvis-dashboards').glob('*.html'))
        self.assertEqual(len(files), 1)
        html = files[0].read_text(encoding='utf8')
        data = json.loads(re.search(r'<script type="application/json" id="data">(.*?)</script>', html).group(1))
        self.assertGreaterEqual(data['count'], 1)
        self.assertEqual(data['types']['.txt'], 1 if sys.platform == 'win32' else 2)
        if sys.platform != 'win32':
            self.assertNotIn('evil</script>', html)
        self.assertTrue(any(k == 'visual' for k,_ in events))
        self.assertFalse(matches('create a dashboard for sales'))
        self.assertFalse(matches('fix the dashboard'))

    def test_dashboard_runs_authorized_verifier(self):
        result = execute_task(object(), self.root, self.state, 'Can you build me a cool dashboard?', [],
            commands=False, web=False, servers={}, read_only=False,
            verify=[sys.executable, '-c', 'raise SystemExit(0)'], budget=10, steps=5, rounds=1)
        self.assertEqual(result['status'], 'verified')

    def test_chat_search_pagination_and_active_record(self):
        store = ChatStore(self.state)
        first = store.active()
        turn = store.begin(first, 'Initial')
        store.finish(turn, {'answer':'zirconium answer','status':'completed_unverified'})
        second = store.new()
        store.begin(second, 'Another topic')
        self.assertEqual(store.list(query='zirconium')['items'][0]['id'], first)
        self.assertEqual(store.get(second)['id'], second)
        page = store.list(limit=1)
        self.assertEqual(len(store.list(before=page['next'], limit=1)['items']), 1)

    def test_batch_read_then_repeat_moves_to_edit(self):
        target = self.root / 'a.py'
        target.write_text('x=1', encoding='utf8')
        ws = self.workspace()
        payloads = []
        class API:
            def request(self, path, payload, timeout):
                if path != '/v1/chat/completions':
                    raise NotImplementedError
                payloads.append(payload)
                turn = len(payloads)
                if turn == 1: name, args = 'read_files', {'paths':['a.py']}
                elif turn == 2: name, args = 'read_file', {'path':'a.py'}
                elif turn == 3:
                    self_names = {t['function']['name'] for t in payload['tools']}
                    if 'read_file' in self_names:raise AssertionError('Repeated read was not restricted')
                    name, args = 'edit_file', {'path':'a.py','old':'x=1','new':'x=2'}
                else:
                    return {'choices':[{'message':{'content':'Updated.'},'finish_reason':'stop'}]}
                call = {'id':str(turn),'function':{'name':name,'arguments':json.dumps(args)}}
                return {'choices':[{'message':{'tool_calls':[call]},'finish_reason':'tool_calls'}]}
        agent = Agent(API(), ws, 'Update a.py', self.base / 'checkpoint.json', steps=6)
        agent.tools.append(spec('read_files','Read files',{'paths':'array'},['paths']))
        agent.require_changes = True
        agent.repeat_guard = True
        result = agent.run()
        self.assertEqual(result['status'], 'completed_unverified', result)
        self.assertEqual(target.read_text(encoding='utf8'), 'x=2')


if __name__ == '__main__':
    unittest.main()
