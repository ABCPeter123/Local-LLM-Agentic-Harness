"""Regression tests for retaining and refreshing source evidence."""
import json
from pathlib import Path
import tempfile
import unittest

from agent import Agent, spec
from jarvis_tools import JarvisWorkspace


class SourceContextTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name)
        self.root = base / 'workspace'
        self.root.mkdir()
        self.target = self.root / 'a.py'
        self.target.write_text('value = 1\n', encoding='utf8')
        self.ws = JarvisWorkspace(self.root, base / 'state', allow_write=True)
        self.addCleanup(self.ws.db.close)
        self.base = base

    def test_pins_only_missing_current_workspace_windows(self):
        result = self.ws.call('read_file', {'path':'a.py'})
        context = self.ws.source_context
        self.assertEqual(context.pins([{'role':'tool','content':result}]), '')
        self.assertIn('value = 1', context.pins([]))
        self.target.write_text('value = 2\n', encoding='utf8')
        self.assertEqual(context.lookup({'path':'a.py'})[0], 'stale')
        self.assertEqual(context.pins([]), '')
        self.assertEqual(context.lookup({'path':'../outside.py'})[0], 'unavailable')

    def test_batch_repeat_replays_source_and_allows_edit(self):
        payloads = []
        class API:
            def request(inner, path, payload, timeout):
                if path != '/v1/chat/completions':raise NotImplementedError
                payloads.append(payload)
                turn = len(payloads)
                if turn == 1:name,args = 'read_files', {'paths':['a.py']}
                elif turn == 2:name,args = 'read_file', {'path':'a.py'}
                elif turn == 3:
                    text = json.dumps(payload['messages'])
                    self.assertIn('Current source window', text)
                    self.assertIn('value = 1', text)
                    self.assertNotIn('read_file', [t['function']['name'] for t in payload['tools']])
                    name,args = 'edit_file', {'path':'a.py','old':'value = 1','new':'value = 2'}
                else:return {'choices':[{'message':{'content':'Updated.'},'finish_reason':'stop'}]}
                call = {'id':str(turn),'function':{'name':name,'arguments':json.dumps(args)}}
                return {'choices':[{'message':{'tool_calls':[call]},'finish_reason':'tool_calls'}]}
        agent = Agent(API(), self.ws, 'Update a.py', self.base / 'checkpoint.json', steps=6)
        agent.tools.append(spec('read_files','Read files',{'paths':'array'},['paths']))
        agent.require_changes = True
        agent.repeat_guard = True
        self.assertEqual(agent.run()['status'], 'completed_unverified')
        self.assertIn('value = 2', self.target.read_text(encoding='utf8'))

    def test_external_change_refreshes_before_edit(self):
        turns = []
        class API:
            def request(inner, path, payload, timeout):
                if path != '/v1/chat/completions':raise NotImplementedError
                turns.append(payload)
                turn = len(turns)
                if turn == 1:name,args = 'read_file', {'path':'a.py'}
                elif turn == 2:
                    self.target.write_text('value = 3\n', encoding='utf8')
                    name,args = 'read_file', {'path':'a.py'}
                elif turn == 3:
                    self.assertIn('value = 3', json.dumps(payload['messages'][-1]))
                    name,args = 'edit_file', {'path':'a.py','old':'value = 3','new':'value = 4'}
                else:return {'choices':[{'message':{'content':'Updated.'},'finish_reason':'stop'}]}
                call = {'id':str(turn),'function':{'name':name,'arguments':json.dumps(args)}}
                return {'choices':[{'message':{'tool_calls':[call]},'finish_reason':'tool_calls'}]}
        agent = Agent(API(), self.ws, 'Update a.py', self.base / 'checkpoint.json', steps=6)
        agent.require_changes = True
        agent.repeat_guard = True
        self.assertEqual(agent.run()['status'], 'completed_unverified')
        self.assertIn('value = 4', self.target.read_text(encoding='utf8'))

    def test_batch_refreshes_changed_files_and_replays_unchanged_files(self):
        other = self.root / 'b.py'
        other.write_text('other = 1\n', encoding='utf8')
        turns = []
        class API:
            def request(inner, path, payload, timeout):
                if path != '/v1/chat/completions':raise NotImplementedError
                turns.append(payload)
                turn = len(turns)
                if turn == 1:name,args = 'read_files', {'paths':['a.py','b.py']}
                elif turn == 2:
                    other.write_text('other = 2\n', encoding='utf8')
                    name,args = 'read_files', {'paths':['a.py','b.py']}
                elif turn == 3:
                    text = json.dumps(payload['messages'][-1])
                    self.assertIn('value = 1', text)
                    self.assertIn('other = 2', text)
                    name,args = 'edit_file', {'path':'b.py','old':'other = 2','new':'other = 3'}
                else:return {'choices':[{'message':{'content':'Updated.'},'finish_reason':'stop'}]}
                call = {'id':str(turn),'function':{'name':name,'arguments':json.dumps(args)}}
                return {'choices':[{'message':{'tool_calls':[call]},'finish_reason':'tool_calls'}]}
        agent = Agent(API(), self.ws, 'Update b.py', self.base / 'checkpoint.json', steps=6)
        agent.tools.append(spec('read_files','Read files',{'paths':'array'},['paths']))
        agent.require_changes = True
        self.assertEqual(agent.run()['status'], 'completed_unverified')
        self.assertIn('other = 3', other.read_text(encoding='utf8'))

    def test_compaction_restores_evicted_source(self):
        result = self.ws.call('read_file', {'path':'a.py'})
        agent = Agent(object(), self.ws, 'Update a.py', self.base / 'checkpoint.json')
        agent.require_changes = True
        agent.groups = [[{'role':'tool','content':result}, {'role':'user','content':'evict-marker'}],
                        [{'role':'user','content':'keep this'}]]
        agent.size = lambda p: 9000 if any(m.get('content')=='evict-marker' for m in p['messages']) else 100
        payload = agent.compact()
        self.assertIn('Current source retained', json.dumps(payload['messages']))
        self.assertIn('value = 1', json.dumps(payload['messages']))
        self.assertNotIn('evict-marker', json.dumps(payload['messages']))


if __name__ == '__main__':
    unittest.main()
