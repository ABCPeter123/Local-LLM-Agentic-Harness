"""Offline checks for live telemetry and bounded coding discovery."""
import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from jarvis import JarvisAgent
from jarvis_live_dashboard import LiveDashboard
from jarvis_tools import JarvisWorkspace
from jarvis_workflow import coding_cap, focus_payload, should_focus, followup_context, jarvis_dashboard_context


def call(name,args):
    return {'id':'call','type':'function','function':{'name':name,'arguments':json.dumps(args)}}


def response(name=None,args=None,reason='stop'):
    message={'content':'Done.'} if name is None else {'tool_calls':[call(name,args or {})]}
    return {'choices':[{'message':message,'finish_reason':reason}]}


class DashboardTests(unittest.TestCase):
    def test_clock_phases_and_final_snapshot(self):
        now=[10.0];live=LiveDashboard(lambda:now[0]);live.start()
        now[0]+=2;live.event('model_start',{})
        now[0]+=3;live.event('model_metrics',{'tokens':1})
        now[0]+=5;live.event('tool_start',{'name':'read_file','target':'app.py'})
        now[0]+=1;live.event('tool_result',{'name':'read_file','result':'source'})
        live.event('tool_start',{'name':'edit_file','target':'app.py'})
        now[0]+=2;live.event('tool_result',{'name':'edit_file','target':'app.py','result':'Written app.py'})
        live.finish('completed');snapshot=live.snapshot();now[0]+=50
        self.assertEqual(snapshot,live.snapshot())
        self.assertEqual(snapshot['elapsed'],13)
        self.assertEqual(snapshot['times']['prefill'],3)
        self.assertEqual(snapshot['times']['decode'],5)
        self.assertEqual(snapshot['major'],{'label':'Updated file','target':'app.py'})
        live.start();self.assertIsNone(live.snapshot()['major'])

    def test_bounded_actions_and_private_commands(self):
        live=LiveDashboard();live.start()
        for i in range(1000):
            live.event('tool_start',{'name':'run_powershell','target':'secret command'})
            live.event('tool_result',{'name':'read_file','result':'source'})
        live.event('tool_start',{'name':'run_powershell','target':'secret command'})
        snap=live.snapshot()
        self.assertEqual(snap['target'],'')
        self.assertLess(len(snap['times']),8)
        self.assertIsNone(snap['major'])

    def test_hub_publishes_live_state(self):
        from jarvis_ui import Hub
        hub=Hub();hub.engine='ready';job=hub.submit('Fix dashboard')
        hub.progress('model_start',{});hub.progress('model_metrics',{'tokens':5,'decode_tps':30})
        self.assertEqual(hub.snapshot(0)['live_dashboard']['phase'],'decode')
        hub.progress('tool_start',{'name':'edit_file','target':'app.py'})
        hub.progress('tool_result',{'name':'edit_file','target':'app.py','result':'Written app.py'})
        hub.finish(job,{'status':'completed_unverified','answer':'Done.'})
        snap=hub.snapshot(0)['live_dashboard']
        self.assertEqual(snap['status'],'completed');self.assertEqual(snap['major']['target'],'app.py')


class WorkflowTests(unittest.TestCase):
    def test_self_dashboard_routes_to_ui_and_agent_only(self):
        with tempfile.TemporaryDirectory() as tmp, contextlib.ExitStack() as stack:
            root=Path(tmp)/'project';root.mkdir();(root/'jarvis-web').mkdir()
            for rel in ('jarvis.py','jarvis_ui.py','jarvis-web/src.jsx','agent.py','project_dashboard.py'):
                (root/rel).write_text('def progress():\n    return "dashboard payload max_tokens"\n',encoding='utf8')
            ws=JarvisWorkspace(root,Path(tmp)/'state',True);stack.callback(ws.db.close)
            text,paths=jarvis_dashboard_context(ws,'Improve your progress dashboard and optimize system speed')
            self.assertIn('jarvis_ui.py',paths);self.assertIn('agent.py',paths)
            self.assertNotIn('project_dashboard.py',paths);self.assertIn('revision',text)
            self.assertEqual(jarvis_dashboard_context(ws,'Build a sales dashboard'),('',[]))
            with patch.object(ws,'repo_index',side_effect=AssertionError('Unexpected full index')):
                agent=JarvisAgent(None,ws,'Improve your progress dashboard and optimize system speed',
                                 Path(tmp)/'task.json',10)
            self.assertIn('agent.py',agent.prefetched)

    def test_focus_and_caps(self):
        from types import SimpleNamespace
        agent=SimpleNamespace(think=False,think_turns=0,discovery_streak=0,prefetched=[],ws=SimpleNamespace(epoch=0))
        self.assertEqual(coding_cap(agent),1024)
        agent.discovery_streak=1;agent.last_discovery_kind='search'
        self.assertEqual(coding_cap(agent),768)
        agent.last_discovery_kind='read_files';self.assertEqual(coding_cap(agent),1536)
        agent.discovery_streak=3;self.assertTrue(should_focus(3));self.assertFalse(should_focus(5))
        p={'tools':[{'function':{'name':n}} for n in ('search','read_file','edit_file')], 'messages':[]}
        focused=focus_payload(p)
        self.assertEqual([t['function']['name'] for t in focused['tools']],['read_file','edit_file'])
        self.assertEqual(len(p['tools']),3)

    def test_discovery_batches_then_edits(self):
        with tempfile.TemporaryDirectory() as tmp, contextlib.ExitStack() as stack:
            root=Path(tmp)/'project';root.mkdir();state=Path(tmp)/'state'
            (root/'dashboard.py').write_text('def dashboard():\n    return 1\n',encoding='utf8')
            ws=JarvisWorkspace(root,state,True);stack.callback(ws.db.close)
            replies=iter([response('list_files',{'path':'.'}),response('search',{'query':'dashboard'}),
                          response('read_file',{'path':'dashboard.py'}),
                          response('edit_file',{'path':'dashboard.py','old':'return 1','new':'return 2'}),response()])
            payloads=[]
            class API:
                def request(self,path,data=None,timeout=300):
                    if path!='/v1/chat/completions':raise ValueError('No tokenizer')
                    payloads.append(data);return next(replies)
            agent=JarvisAgent(API(),ws,'Fix dashboard.py dashboard function',Path(tmp)/'task.json',10)
            with contextlib.redirect_stdout(io.StringIO()),patch.object(JarvisAgent,'compact',lambda a:a.payload()):
                result=agent.run()
            self.assertEqual(result['status'],'completed_unverified')
            self.assertIn('return 2',(root/'dashboard.py').read_text())
            self.assertNotIn('search',[t['function']['name'] for t in payloads[3]['tools']])
            self.assertLess(payloads[1]['max_tokens'],2048)

    def test_length_retry_and_no_duplicate_prefetch(self):
        with tempfile.TemporaryDirectory() as tmp, contextlib.ExitStack() as stack:
            root=Path(tmp)/'project';root.mkdir();state=Path(tmp)/'state'
            (root/'dashboard.py').write_text('def dashboard():\n    return 1\n',encoding='utf8')
            ws=JarvisWorkspace(root,state,True);stack.callback(ws.db.close)
            self.assertEqual(followup_context(ws,'dashboard.py',{'dashboard.py'}),('',[]))
            replies=iter([response(reason='length'),response('write_file',{'path':'new.py','content':'x=1\n'}),response()])
            payloads=[]
            class API:
                def request(self,path,data=None,timeout=300):
                    if path!='/v1/chat/completions':raise ValueError('No tokenizer')
                    payloads.append(data);return next(replies)
            agent=JarvisAgent(API(),ws,'Create new.py',Path(tmp)/'task.json',10)
            with contextlib.redirect_stdout(io.StringIO()),patch.object(JarvisAgent,'compact',lambda a:a.payload()):
                result=agent.run()
            self.assertEqual(result['status'],'completed_unverified')
            self.assertEqual(payloads[1]['max_tokens'],2048)
            self.assertTrue((root/'new.py').exists())


if __name__=='__main__':unittest.main()
