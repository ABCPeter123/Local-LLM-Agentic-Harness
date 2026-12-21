import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import jarvis_app_memory as memory
import jarvis_site


HTML='<!doctype html><html><body><main>'+('verified content '*12)+'</main></body></html>'
TASK='Build a standalone browser app color contrast checker'
CASES=[['status',[['click','#go'],['text','#result','done']]]]


class AppMemoryTests(unittest.TestCase):
    def test_verified_scoped_reference_and_integrity(self):
        with tempfile.TemporaryDirectory() as d:
            state=Path(d)/'state'
            self.assertFalse(memory.remember(state,TASK,HTML,{'passed':0},CASES))
            self.assertTrue(memory.remember(state,TASK,HTML,{'passed':1},CASES))
            self.assertEqual(memory.find(state,TASK)['html'],HTML)
            self.assertIsNone(memory.find(Path(d)/'other',TASK))
            self.assertIsNone(memory.find(state,TASK+' with new features'))
            self.assertFalse(memory.remember(state,TASK+' with current data',HTML,{'passed':1},CASES))
            path=state/'app-reuse.json'
            data=json.loads(path.read_text(encoding='utf8'))
            data['entries'][0]['html']=HTML.replace('verified','changed')
            path.write_text(json.dumps(data),encoding='utf8')
            self.assertIsNone(memory.find(state,TASK))

    def test_disable_and_bound(self):
        with tempfile.TemporaryDirectory() as d:
            with patch.object(memory,'os',SimpleNamespace(environ={'JARVIS_APP_MEMORY':'0'})):
                self.assertFalse(memory.remember(d,TASK,HTML,{'passed':1},CASES))
                self.assertIsNone(memory.find(d,TASK))
            for i in range(memory.MAX_ENTRIES+2):
                self.assertTrue(memory.remember(d,TASK+str(i),HTML,{'passed':1},CASES))
            self.assertEqual(len(memory.load(d)),memory.MAX_ENTRIES)

    def test_reuse_rechecks_without_model(self):
        class NoModel:
            def request(self,*args,**kwargs):raise AssertionError('Unexpected model call')
        with tempfile.TemporaryDirectory() as d:
            memory.remember(d,TASK,HTML,{'passed':1},CASES)
            class Workspace:
                state=Path(d)
                verify_argv=None
                changed={}
                def call(self,name,args):return 'Written app'
            with patch('jarvis_site.app_preview_request',return_value=True), \
                 patch('jarvis_app_check.plan_app') as plan, \
                 patch('jarvis_app_check.verify_and_repair',return_value={
                     'html':HTML,'passed':1,'repairs':0}) as verify, \
                 patch('jarvis_visuals.visual',return_value={}):
                result=jarvis_site.run(NoModel(),Workspace(),TASK,None)
            self.assertEqual(result['status'],'verified')
            plan.assert_not_called()
            self.assertEqual(verify.call_args.args[3],CASES)
            self.assertEqual(verify.call_args.kwargs['max_model_repairs'],0)

    def test_supplied_checks_override_saved_plan(self):
        class NoModel:
            def request(self,*args,**kwargs):raise AssertionError('Unexpected model call')
        supplied=[['new',[['click','#go'],['text','#result','updated']]]]
        with tempfile.TemporaryDirectory() as d:
            memory.remember(d,TASK,HTML,{'passed':1},CASES)
            class Workspace:
                state=Path(d)
                verify_argv=None
                changed={}
                def call(self,name,args):return 'Written app'
            with patch('jarvis_site.app_preview_request',return_value=True), \
                 patch('jarvis_app_check.plan_app',return_value=supplied) as plan, \
                 patch('jarvis_app_check.verify_and_repair',return_value={
                     'html':HTML,'passed':1,'repairs':0}) as verify, \
                 patch('jarvis_visuals.visual',return_value={}):
                result=jarvis_site.run(NoModel(),Workspace(),
                    TASK+'\nBrowser checks JSON: []',None)
            self.assertEqual(result['status'],'verified')
            plan.assert_called_once()
            self.assertEqual(verify.call_args.args[3],supplied)

    def test_failed_cache_falls_back_to_fresh_draft(self):
        class API:
            def __init__(self):self.calls=[]
            def request(self,path,data):
                self.calls.append(data)
                return {'choices':[{'message':{'content':HTML}}]}
        class Workspace:
            state=Path('unused')
            verify_argv=None
            changed={}
            def __init__(self):self.writes=[]
            def call(self,name,args):
                self.writes.append((name,args))
                return 'Written app'
        api=API();ws=Workspace()
        with patch('jarvis_site.app_preview_request',return_value=True), \
             patch('jarvis_app_memory.find',return_value={'html':HTML,'cases':CASES}), \
             patch('jarvis_app_check.verify_and_repair',side_effect=[
                 {'html':HTML,'error':'failed','repairs':0},
                 {'html':HTML,'passed':1,'repairs':0}]), \
             patch('jarvis_app_memory.remember') as remember, \
             patch('jarvis_visuals.visual',return_value={}):
            result=jarvis_site.run(api,ws,TASK,None)
        self.assertEqual(result['status'],'verified')
        self.assertEqual(len(api.calls),1)
        self.assertEqual(len(ws.writes),2)
        self.assertTrue(ws.writes[0][1]['path'].endswith('index.html'))
        self.assertTrue(ws.writes[1][1]['path'].endswith('index.browser.json'))
        self.assertEqual(json.loads(ws.writes[1][1]['content']),CASES)
        remember.assert_called_once()


if __name__=='__main__':
    unittest.main()
