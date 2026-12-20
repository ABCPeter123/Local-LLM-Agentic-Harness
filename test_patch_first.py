import contextlib
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from developer_checks import readiness_checks
from developer_lab import CandidateWorkspace
from engineering_queue import ScopedWorkspace, single_task
from feature_demo import prepare, OBJECTIVE
from orchestrator import run_staged
from patch_first import collect, parse, preflight, run_patch_first

def edit(path,start,end,replacement):
    return {'path':path,'start':start,'end':end,'replacement':replacement}

class API:
    def __init__(self,answers):
        self.answers=iter(answers);self.payloads=[]
    def request(self,path,payload,timeout):
        assert path=='/v1/chat/completions'
        self.payloads.append(payload)
        if 'tools' in payload or payload['chat_template_kwargs']['enable_thinking']:raise AssertionError('Unexpected tools or thinking')
        answer=next(self.answers)
        if isinstance(answer,Exception):raise answer
        return {'choices':[{'finish_reason':'stop','message':{'content':answer if isinstance(answer,str) else json.dumps({'edits':answer})}}],
                'usage':{'completion_tokens':20}}

class Tests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.base=Path(tmp.name);self.root=self.base/'src';self.root.mkdir()
        self.a=self.root/'a.py';self.a.write_bytes(b'answer = 1\r\n')
        self.b=self.root/'b.py';self.b.write_text('other = 1\n')
        self.test=self.base/'check.py';self.test.write_text('from pathlib import Path\nassert "answer = 2" in Path("a.py").read_text()\nassert "other = 3" in Path("b.py").read_text()\n')
        self.ws=CandidateWorkspace(self.root,self.base/'state',('a.py','b.py'),[sys.executable,str(self.test)])
        self.addCleanup(self.ws.db.close)
        self.cp=self.ws.state/'checkpoint.json'

    def run_patch(self,answers):
        api=API(answers)
        @contextlib.contextmanager
        def server(*a,**kw):
            yield api
        result=run_patch_first(self.ws,'Fix answer and other values in a.py and b.py',self.cp,self.base,8081,
                          60,server_factory=server,wrap_api=lambda api,deadline:api)
        return result,api

    def test_direct_multi_file_repair(self):
        r,api=self.run_patch([[edit('a.py',1,1,'answer = 2'),edit('b.py',1,1,'other = 3')]])
        self.assertEqual(r['status'],'verified')
        self.assertEqual(r['model_calls'],1);self.assertEqual(r['tool_calls'],3)
        self.assertEqual(self.a.read_bytes(),b'answer = 2\r\n')
        self.assertEqual(self.b.read_text(),'other = 3\n')
        self.assertIn('a.py lines 1-1',api.payloads[0]['messages'][1]['content'])

    def test_invalid_patch_then_repair(self):
        r,api=self.run_patch([[edit('a.py',1,1,'answer = 2'),edit('b.py',1,1,'bad syntax !')],
                              [edit('a.py',1,1,'answer = 2'),edit('b.py',1,1,'other = 3')]])
        self.assertEqual(r['status'],'verified');self.assertEqual(r['model_calls'],2)
        self.assertEqual(r['attempts'][0]['status'],'invalid_patch')
        self.assertIn('answer = 1',api.payloads[1]['messages'][1]['content'])

    def test_verification_failure_feedback(self):
        r,api=self.run_patch([[edit('a.py',1,1,'answer = 2'),edit('b.py',1,1,'other = 2')],
                              [edit('b.py',1,1,'other = 3')]])
        self.assertEqual(r['status'],'verified');self.assertEqual(r['model_calls'],2)
        self.assertIn('AssertionError',api.payloads[1]['messages'][1]['content'])
        self.assertIn('other = 2',api.payloads[1]['messages'][1]['content'])

    def test_preflight_guards(self):
        _,e=collect(self.ws,'Fix answer and other')
        for invalid in ([edit('a.py',1,1,'answer = 2'),edit('check.py',1,1,'pass')],
                        [edit('a.py',1,1,'x=1'),edit('a.py',1,1,'x=2')],
                        [edit('a.py',1,2,'x=1')],
                        [edit('a.py',1,1,'answer = 1')]):
            with self.assertRaises(ValueError):preflight(self.ws,e,invalid)
        self.a.write_text('changed=1')
        with self.assertRaisesRegex(ValueError,'revision changed'):preflight(self.ws,e,[edit('a.py',1,1,'answer = 2')])
        self.assertFalse(self.ws.changed)
        with self.assertRaises(ValueError):parse('{"edits":[],"edits":[]}')

    def test_timeout_preserves_unmodified_candidate(self):
        r,_=self.run_patch([TimeoutError('timed out')])
        self.assertEqual(r['status'],'interrupted');self.assertEqual(r['model_calls'],1)
        self.assertFalse(self.ws.changed);self.assertIsNone(r['pending'])

    def test_new_file_and_existing_integration(self):
        import shutil
        if not shutil.which('git'):self.skipTest('git unavailable')
        source,reg,check=prepare(self.base)
        api=API(['def apply_discount(subtotal, code=None):\n    if code is None: return subtotal\n    if code == "SAVE10": return subtotal - subtotal // 10\n    raise ValueError("invalid")',
                  'from discounts import apply_discount\n\ndef subtotal(items):\n    return sum(price * quantity for price, quantity in items)\n\ndef checkout(items, code=None):\n    return apply_discount(subtotal(items), code)'])
        @contextlib.contextmanager
        def server(*args,**kw):yield api
        def runner(*args,**kwargs):
            return run_staged(*args,**kwargs,server_factory=server,wrap_api=lambda api,deadline:api)
        queue,state=single_task(source,self.base,OBJECTIVE,['cart.py','discounts.py'],reg,check,budget=60,runner=runner)
        self.assertEqual(state['accepted'],['feature'],state)
        self.assertFalse((source/'discounts.py').exists())
        self.assertIn('Create ONLY discounts.py',api.payloads[0]['messages'][1]['content'])
        self.assertIn('Edit ONLY cart.py',api.payloads[1]['messages'][1]['content'])
        self.assertIn('def apply_discount',api.payloads[1]['messages'][1]['content'])
        self.assertEqual(state['rows']['feature']['model_calls'],2)
        self.assertIn('--- /dev/null',(queue/'proposal.patch').read_text())
        self.assertIn('checkout(items)',(source/'cart.py').read_text())
        self.assertTrue((queue/'candidate-feature'/'discounts.py').is_file())

    def test_demo_git_preserves_empty_config_values(self):
        import shutil
        from engineering_queue import snapshot
        if not shutil.which('git'):self.skipTest('git unavailable')
        config={'GIT_CONFIG_COUNT':'1','GIT_CONFIG_KEY_0':'demo.empty','GIT_CONFIG_VALUE_0':''}
        with patch.dict(os.environ,config):
            source,_,_=prepare(self.base)
            _,files=snapshot(source)
        self.assertTrue((source/'.git').is_dir())
        self.assertIn('cart.py',files)

    def test_new_file_preflight_guards(self):
        ws=ScopedWorkspace(self.root,self.base/'new-state',('a.py','new.py'),self.ws.verify_argv)
        self.addCleanup(ws.db.close)
        _,e=collect(ws,'Create new.py')
        with self.assertRaises(ValueError):preflight(ws,e,[edit('new.py',1,1,'pass')])
        with self.assertRaises(ValueError):preflight(ws,e,[edit('new.py',0,0,'pass'),edit('new.py',0,0,'pass')])
        with self.assertRaises(SyntaxError):preflight(ws,e,[edit('new.py',0,0,'def invalid:')])
        self.assertFalse((self.root/'new.py').exists())
        plan=preflight(ws,e,[edit('new.py',0,0,'x=1')])
        self.assertEqual(plan,[{'path':'new.py','content':'x=1\n'}])
        (self.root/'new.py').write_text('existing')
        with self.assertRaises(ValueError):preflight(ws,e,[edit('new.py',0,0,'pass')])

    def test_shipped_readiness_contract(self):
        readiness_checks()


if __name__=='__main__':unittest.main()
