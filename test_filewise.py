import contextlib
import tempfile
import unittest
from pathlib import Path
from developer_lab import CandidateWorkspace
from engineering_queue import ScopedWorkspace
from filewise import run_filewise, source_response, failure_targets
from test_patch_first import API
import sys


class Tests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup)
        self.base=Path(t.name);self.root=self.base/'src';self.root.mkdir()
        self.cart=self.root/'cart.py';self.cart.write_bytes(b'def checkout(items):\r\n    return sum(items)\r\n')
        self.module=self.root/'discounts.py'
        self.check=self.base/'check.py'
        self.check.write_text('import sys\nfrom pathlib import Path\nsys.path.insert(0,str(Path.cwd()))\n'
                              'from discounts import apply_discount\nfrom cart import checkout\n'
                              'assert apply_discount(100, "SAVE10")==90\nassert checkout([100], "SAVE10")==90\nassert checkout([100])==100\n')
        self.ws=ScopedWorkspace(self.root,self.base/'state',('cart.py','discounts.py'),[sys.executable,str(self.check)])
        self.addCleanup(self.ws.db.close)
        self.cp=self.ws.state/'checkpoint.json'
        self.good_module='def apply_discount(total, code=None):\n    return total-total//10 if code=="SAVE10" else total'
        self.good_caller='from discounts import apply_discount\n\ndef checkout(items, code=None):\n    return apply_discount(sum(items), code)'
    def execute(self,answers):
        api=API(answers);loads=[]
        @contextlib.contextmanager
        def server(*args,**kw):
            loads.append(1);yield api
        r=run_filewise(self.ws,'Create discounts.apply_discount and integrate cart.checkout.',self.cp,self.base,8081,60,server,lambda a,d:a)
        self.assertEqual(len(loads),1)
        return r,api
    def test_missed_integration_repaired_only_caller(self):
        r,api=self.execute([self.good_module,'NO_CHANGE',self.good_caller])
        self.assertEqual(r['status'],'verified',r)
        self.assertEqual(r['model_calls'],3)
        self.assertEqual([x['path'] for x in r['attempts']],['discounts.py','cart.py','cart.py'])
        self.assertIn('checkout()',api.payloads[2]['messages'][1]['content'])
        self.assertIn('def apply_discount',api.payloads[2]['messages'][1]['content'])
        self.assertEqual(self.module.read_text(),self.good_module+'\n')
        self.assertIn(b'\r\n',self.cart.read_bytes())
    def test_invalid_source_retry_is_local(self):
        r,api=self.execute([self.good_module,'not valid Python!!', '```python\n'+self.good_caller+'\n```'])
        self.assertEqual(r['status'],'verified',r)
        self.assertEqual(r['attempts'][1]['status'],'invalid_patch')
        self.assertIn('invalid syntax',api.payloads[2]['messages'][1]['content'])
        self.assertEqual(r['model_calls'],3)
    def test_no_change_creation_rejected(self):
        r,_=self.execute(['NO_CHANGE','NO_CHANGE'])
        self.assertEqual(r['status'],'incomplete',r)
        self.assertFalse(self.module.exists())
        self.assertEqual(r['model_calls'],2)
    def test_fenced_response_preserves_indentation(self):
        self.assertEqual(source_response('```python\n    return 2\n```'),'    return 2')
        self.assertIsNone(source_response(' NO_CHANGE '))
        for s in ('```python\nx=1\n```\nExplanation','```python\nx=1\n```\n```python\ny=2\n```',''):
            with self.assertRaises(ValueError):source_response(s)
    def test_timeout_stops_other_files(self):
        r,_=self.execute([TimeoutError('timed out')])
        self.assertEqual(r['status'],'interrupted');self.assertFalse(self.module.exists())
        self.assertEqual(r['model_calls'],1)
    def test_missing_creation_still_blocked_in_maintenance(self):
        ws=CandidateWorkspace(self.root,self.base/'maintenance',('cart.py','discounts.py'),self.ws.verify_argv)
        self.addCleanup(ws.db.close)
        @contextlib.contextmanager
        def server(*a,**kw):
            self.fail('Unauthorized creation must fail before inference')
            yield
        r=run_filewise(ws,'Add discount',ws.state/'run.json',self.base,8081,60,server,lambda a,d:a)
        self.assertEqual(r['status'],'interrupted')
        self.assertIn('not authorized',r['answer'])


if __name__=='__main__':unittest.main()
