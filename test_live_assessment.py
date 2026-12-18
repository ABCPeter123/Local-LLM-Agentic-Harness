import contextlib
import json
import tempfile
import unittest
from pathlib import Path

from coding_curriculum import EVAL
from coding_assessment import suite_id
from live_assessment import assess


class Tests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name);self.directory=self.root/'coding-assessments'/'trial'

    def fake_server(self, fail=False):
        responses=iter(EVAL);self.calls=0;self.loads=0
        owner=self
        class Api:
            def request(self,path,payload,timeout):
                owner.calls+=1
                if fail:raise TimeoutError('timed out')
                key,task,old,reference,checks=next(responses)
                content=payload['messages'][1]['content']
                owner.assertIn(task,content);owner.assertNotIn(checks,content)
                owner.assertNotIn(reference,content)
                owner.assertNotIn('tools',payload)
                output={'edits':[{'path':'candidate.py','start':1,'end':len(old.splitlines()),'replacement':reference}]}
                return {'choices':[{'message':{'content':json.dumps(output)},'finish_reason':'stop'}],'usage':{'completion_tokens':25}}
        @contextlib.contextmanager
        def server(*args,**kwargs):
            owner.loads+=1
            yield Api()
        return server

    def run_assess(self,fail=False):
        return assess(self.root,self.directory,60,authorized=True,server_factory=self.fake_server(fail),wrap_api=lambda a,d:a)

    def test_full_warm_server_scoring(self):
        result=self.run_assess()
        self.assertEqual(self.loads,1)
        self.assertEqual(result['suite_sha256'],suite_id())
        self.assertEqual(result['passed'],len(EVAL),result)
        self.assertEqual(result['model_calls'],len(EVAL))
        self.assertEqual(result['attempted'],len(EVAL))
        self.assertTrue(all('prompt_sha256' in row for row in result['rows']))
        self.assertEqual(json.loads((self.directory/'result.json').read_text()),result)

    def test_timeout_counts_remaining_and_stops(self):
        result=self.run_assess(True)
        self.assertEqual(self.calls,1)
        self.assertEqual(result['attempted'],1)
        self.assertEqual(result['total'],len(EVAL))
        self.assertEqual(result['rows'][0]['status'],'inference_error')
        self.assertTrue(all(r['status']=='unattempted' for r in result['rows'][1:]))

    def test_explicit_authorization(self):
        with self.assertRaises(ValueError):assess(self.root,self.directory,60)
        self.assertFalse(self.directory.exists())


if __name__=='__main__':unittest.main()
