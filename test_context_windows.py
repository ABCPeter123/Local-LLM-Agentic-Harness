import json
import tempfile
import unittest
from pathlib import Path

from agent import Agent, Workspace
from context_windows import best_window
from developer_lab import CandidateWorkspace
from smart_context import prepare, locate_source
from test_agent import Fake, call


class Tests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.root = self.base / 'repo'
        self.root.mkdir()
        self.ws = Workspace(self.root, self.base / 'state', True)
        self.addCleanup(self.ws.db.close)

    def write(self, path, source):
        p = self.root / path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(source, encoding='utf8')
        return p

    def large(self, name, body):
        return 'padding = 0\n' * 120 + f'\ndef {name}(value):\n    {body}\n'

    def test_implicit_definition_and_editor(self):
        p = self.write('billing.py', self.large('calculate_invoice_total', 'return value - 1'))
        self.write('README.md', 'calculate invoice total ' * 500)
        a = Agent(Fake([call('edit_file', path='billing.py', old='return value - 1',
                             new='return value + 1'), {'content':'done'}]),
                  self.ws, 'Correct the invoice total calculation', self.ws.state/'run.json', smart=True)
        self.assertIn('complete definition calculate_invoice_total', a.prefix[-1]['content'])
        self.assertNotIn('padding = 0', a.prefix[-1]['content'])
        self.assertEqual(a.run()['model_calls'], 2)
        self.assertIn('return value + 1', p.read_text())

    def test_multifile_retrieval_and_scope(self):
        self.write('billing.py', self.large('invoice_total', 'return value'))
        self.write('ui.py', self.large('display_invoice_total', 'return str(value)'))
        self.write('unrelated.py', self.large('unrelated', 'return value'))
        ws = CandidateWorkspace(self.root, self.base/'scoped', ('billing.py','ui.py'), None)
        self.addCleanup(ws.db.close)
        content, paths = prepare(ws,'Correct invoice total in billing and display invoice total in ui')
        self.assertEqual(set(paths), {'billing.py','ui.py'})
        self.assertIn('return str(value)', content)
        self.assertLessEqual(len(content), 2800)
        ws.call('read_file', {'path':'unrelated.py','start':122})
        self.assertIn('restricted', ws.call('edit_file',{'path':'unrelated.py','old':'return value','new':'return 0'}))

    def test_live_locate_reads_before_edit(self):
        p = self.write('billing.py', self.large('reconcile_invoice', 'return value - 1'))
        a = Agent(Fake([call('locate',query='reconcile invoice'),
                        call('edit_file',path='billing.py',old='return value - 1',new='return value + 2'),
                        {'content':'done'}]), self.ws, 'Look into the task',self.ws.state/'run.json',smart=True)
        self.assertNotIn(str(p), self.ws.read_hash)
        r = a.run()
        self.assertEqual(r['model_calls'],3)
        self.assertEqual(r['status'],'completed_unverified')
        self.assertIn('return value + 2',p.read_text())
        tool = a.groups[0][1]['content']
        self.assertIn('revision', tool)
        self.assertIn('return value - 1', tool)

    def test_stale_locate_and_secret_guard(self):
        p = self.write('billing.py', self.large('invoice_total','return value'))
        self.write('.env', 'invoice_total=SECRET_MARKER')
        evidence = locate_source(self.ws,'invoice total')
        self.assertNotIn('SECRET_MARKER', evidence)
        p.write_text(p.read_text().replace('return value','return value + 1'))
        result = self.ws.call('edit_file',{'path':'billing.py','old':'return value + 1','new':'return 0'})
        self.assertIn('Read current file', result)

    def test_window_preserves_long_line_boundaries(self):
        source = 'x=1\n' + 'x'*4000 + '\nlet invoiceTotal = wrong;\nreturn invoiceTotal;\n'
        start,end,page,label = best_window('screen.js',source,'invoice total',150)
        self.assertEqual((start,end),(3,4))
        self.assertEqual(page,'3: let invoiceTotal = wrong;\n4: return invoiceTotal;')
        self.assertLessEqual(len(page),150)
        self.assertIsNone(best_window('screen.js','x=1\n'*80,'invoice total',150))

    def test_compaction_refreshes_changed_source(self):
        self.write('billing.py', self.large('invoice_total', 'return value - 1'))
        a = Agent(Fake([]),self.ws,'Correct invoice total',self.ws.state/'run.json',smart=True,ctx=3500)
        self.assertIn('return value - 1',a.prefix[-1]['content'])
        self.assertIn('Written',self.ws.call('edit_file',{'path':'billing.py','old':'return value - 1','new':'return value + 9'}))
        a.groups=[[{'role':'user','content':'obsolete '+('x'*8000)}],[{'role':'user','content':'latest evidence'}]]
        a.size=lambda payload: sum(len(m.get('content','')) for m in payload['messages'])//2
        payload=a.compact()
        content='\n'.join(m.get('content','') for m in payload['messages'])
        self.assertIn('return value + 9',content)
        self.assertNotIn('return value - 1',content)
        self.assertNotIn('obsolete',content)
        self.assertIn('latest evidence',content)
        self.assertEqual(a.compactions,1)

    def test_long_line_exact_column_reads_and_edit(self):
        raw = ('x = "' + '\\'*2000 + 'replace_me' + 'Z'*1800 + '"\r\n').encode()
        p = self.root/'long.py'
        p.write_bytes(raw)
        self.assertIn('column=1',self.ws.call('read_file',{'path':'long.py'}))
        parts=[]; cursor={'start':1,'column':1}
        while cursor:
            out=self.ws.call('read_file',{'path':'long.py',**cursor})
            self.assertLessEqual(len(out),2600)
            page=json.loads(out); parts.append(page['text']); cursor=page['next']
        self.assertEqual(''.join(parts).encode(),raw)
        result=self.ws.call('edit_file',{'path':'long.py','old':'replace_me','new':'changed','line':1})
        self.assertIn('Written',result)
        self.assertEqual(p.read_bytes(),raw.replace(b'replace_me',b'changed'))

    def test_line_anchor_and_revision_guard(self):
        p=self.root/'billing.py'
        p.write_bytes(b'x = 1\r\ny = 2\r\nx = 1\r\n')
        args={'path':'billing.py','old':'x = 1','new':'x = 3','line':3}
        self.assertIn('Read current file',self.ws.call('edit_file',args))
        self.ws.call('read_file',{'path':'billing.py'})
        self.assertIn('Written',self.ws.call('edit_file',args))
        self.assertEqual(p.read_bytes(),b'x = 1\r\ny = 2\r\nx = 3\r\n')
        p.write_bytes(b'x = 1\r\ny = 2\r\nx = 1\r\n')
        self.assertIn('Read current file',self.ws.call('edit_file',args))
        self.ws.call('read_file',{'path':'billing.py'})
        self.assertIn('does not match',self.ws.call('edit_file',{**args,'line':2}))
        self.ws.allow_write=False
        self.assertIn('Read-only',self.ws.call('edit_file',args))

    def test_ambiguous_same_line_and_invalid_column(self):
        p=self.write('billing.py','x = "aaaa"\n')
        self.assertIn('ERROR',self.ws.call('read_file',{'path':'billing.py','column':999}))
        self.assertNotIn(str(p),self.ws.read_hash)
        self.ws.call('read_file',{'path':'billing.py'})
        args={'path':'billing.py','old':'aaa','new':'b'}
        self.assertIn('overlapping',self.ws.call('edit_file',args))
        self.assertIn('ambiguous',self.ws.call('edit_file',{**args,'line':1}))
        self.assertEqual(p.read_text(),'x = "aaaa"\n')

    def test_mismatch_feedback_no_mutation(self):
        p=self.write('billing.py','x = 1\ny = 0\nx = 1\n')
        self.ws.call('read_file',{'path':'billing.py'})
        msg=self.ws.call('edit_file',{'path':'billing.py','old':'x = 1','new':'x = 2'})
        self.assertIn('lines 1, 3',msg)
        msg=self.ws.call('edit_file',{'path':'billing.py','old':'    x = 1','new':'x = 2'})
        self.assertIn('lines 1, 3',msg)
        self.assertEqual(p.read_text(),'x = 1\ny = 0\nx = 1\n')
        self.assertFalse(self.ws.changed)


if __name__=='__main__':
    unittest.main()
