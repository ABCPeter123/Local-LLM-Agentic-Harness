import contextlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from jarvis_projects import Jarvis, answer, worker, options
from local_app import save_json
from project_runner import Project

PLAN={'tasks':[{'id':'core','objective':'Implement identity(value)','depends':[],'module':'core','function':'identity','cases':[{'args_json':'[1]','expect_json':'1','raises':''},{'args_json':'[2]','expect_json':'2','raises':''}]}]}

class API:
    def __init__(self,content):self.content=content;self.requests=[]
    def request(self,path,data,timeout):
        self.requests.append(data);return {'choices':[{'finish_reason':'stop','message':{'content':self.content}}],'timings':{'predicted_per_second':30}}

class Tests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup);self.root=Path(temp.name)
        self.c=Jarvis(self.root)
    def test_chat_has_no_tools_and_bounded_history(self):
        api=API('Hello');r=answer(api,'Question',[{'role':'user','text':'older'}]*20,{'audit':'passed'})
        self.assertEqual(r['text'],'Hello');p=api.requests[0];self.assertNotIn('tools',p);self.assertEqual(len(p['messages']),11);self.assertIn('passed',p['messages'][1]['content'])
    def fake_launch(self,args,key,action,ident):
        self.c.job={'id':ident,'project':key,'action':action,'status':'running'};return self.c.job.copy()
    def finish(self, result):
        j=self.c.job;save_json(self.c.state/(j['id']+'.result.json'),result);j.update(status='finished',exit=0);self.c.refresh_job()
    def test_chat_persistence_and_idempotence(self):
        with patch.object(self.c,'launch',side_effect=self.fake_launch):self.c.assistant({'action':'chat','prompt':'Hello'})
        self.finish({'text':'Hi','timings':{}});self.c.refresh_job();self.assertEqual(len(self.c.chat),2)
        self.assertEqual(Jarvis(self.root).chat[-1]['text'],'Hi')
    def test_approval_requires_reviewed_revision_and_preserves_tests(self):
        with patch.object(self.c,'launch',side_effect=self.fake_launch):j=self.c.assistant({'action':'draft','prompt':'Implement identity(value)'})
        row=self.c.drafts[j['project']];save_json(Path(row['draft']),{'workspace':row['workspace'],'objective':row['objective'],'plan':PLAN});self.finish({'tasks':1})
        v=self.c.snapshot()['drafts'][j['project']];base={'action':'approve','draft':j['project'],'revision':v['revision']}
        with self.assertRaises(ValueError):self.c.assistant(base)
        with self.assertRaises(ValueError):self.c.assistant({**base,'approved':True,'revision':'wrong'})
        result=self.c.assistant({**base,'approved':True});p=self.c.project(result['project']);self.assertEqual(p.ready(p.load()),['core']);self.assertFalse((Path(row['workspace'])/'core.py').exists())
        with self.assertRaises(ValueError):self.c.assistant({**base,'approved':True})
    def test_busy_and_microphone_guards(self):
        with self.assertRaises(ValueError):self.c.assistant({'action':'listen'})
        self.c.job={'status':'running'}
        with self.assertRaises(ValueError):self.c.assistant({'action':'chat','prompt':'Hi'})
    def test_worker_drafts_and_reviews(self):
        work=self.root/'work';work.mkdir();draft=self.root/'draft.json';out=self.root/'out.json'
        @contextlib.contextmanager
        def fake(*a,**k):yield API(json.dumps(PLAN))
        with patch('jarvis_projects.server',fake),patch('jarvis_projects.CoolingAPI',lambda api,deadline:api):
            worker(self.root,8081,{'action':'draft','prompt':'identity(value)','workspace':str(work),'draft':str(draft)},out)
        self.assertEqual(json.loads(draft.read_text())['plan'],PLAN);self.assertEqual(json.loads(out.read_text())['tasks'],1)
        self.assertEqual(list(work.iterdir()),[])
        with self.assertRaises(ValueError):worker(self.root,8081,{'action':'review','workspace':str(work),'draft':str(draft),'revision':'wrong'},out)

if __name__=='__main__':unittest.main()
