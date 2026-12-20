"""Focused regression tests for endpointing, local context and major updates."""
import json
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from jarvis_speech_gate import ForegroundCapture
from jarvis_milestones import Milestones, milestone
from jarvis_system_inventory import find, load_cached


class GateTests(unittest.TestCase):
    def test_background_does_not_hold_endpoint(self):
        gate=ForegroundCapture()
        for _ in range(80):self.assertIsNone(gate.push('fan',.12,.03))
        self.assertEqual(gate.state,'idle')
        for _ in range(12):gate.push('voice',.04,.95)
        self.assertEqual(gate.state,'recording')
        transitions=[gate.push('fan',.12,.03) for _ in range(40)]
        self.assertIn('end',transitions)
        self.assertIn('ready',transitions)

    def test_quiet_background_after_speech_does_not_extend_it(self):
        gate=ForegroundCapture()
        for _ in range(15):gate.push('voice',.05,.9)
        transitions=[gate.push('distant voice',.003,.9) for _ in range(40)]
        self.assertIn('ready',transitions)

    def test_tail_resumes_same_buffer(self):
        gate=ForegroundCapture()
        for _ in range(12):gate.push('first',.04,.9)
        for _ in range(round(gate.silence/gate.dt)+1):gate.push('pause',.001,.02)
        self.assertEqual(gate.state,'ending')
        transitions=[gate.push('last',.04,.9) for _ in range(5)]
        self.assertIn('resume',transitions)
        self.assertIn('first',gate.frames)
        self.assertIn('last',gate.frames)

    def test_idle_never_times_out(self):
        gate=ForegroundCapture()
        for _ in range(1000):self.assertIsNone(gate.push('room',.002,.02))
        self.assertEqual(gate.state,'idle')

    def test_followup_after_long_wait(self):
        try:import numpy as np
        except ImportError:self.skipTest('numpy unavailable')
        from jarvis_live_audio import listen_conversation
        cancel=threading.Event();followup=threading.Event();followup.set();events=[]
        class Mic:
            def __init__(self,_):self.i=0
            def __enter__(self):return self
            def __exit__(self,*_):pass
            def read(self):
                self.i+=1
                if self.i>450:cancel.set()
                return np.full(480,.04 if 350<=self.i<365 else .001,dtype='float32')
        class Detector:
            def __init__(self,*_):pass
            def reset(self):pass
            def push(self,_):return False
        with patch('jarvis_wake.WakeDetector',Detector):
            listen_conversation(None,object(),'Hey Jarvis',None,cancel,microphone=Mic,
                transcribe=lambda *a:'second request',emit=lambda e,**d:events.append((e,d)),followup=followup)
        self.assertIn(('utterance',{'text':'second request'}),events)
        self.assertFalse(any(e in ('timeout','cancelled') for e,_ in events))

    def test_speech_during_final_decode_is_included(self):
        try:import numpy as np
        except ImportError:self.skipTest('numpy unavailable')
        from jarvis_live_audio import listen_once_live
        cancel=threading.Event();events=[];decoded=[];started=threading.Event()
        class Mic:
            def __init__(self,_):self.i=0
            def __enter__(self):return self
            def __exit__(self,*_):pass
            def read(self):
                self.i+=1
                if self.i==42:started.wait(1)
                if self.i>100:cancel.set()
                v=.04 if self.i<=12 or 42<=self.i<55 else .001
                return np.full(480,v,dtype='float32')
        def transcribe(_,audio,wake,*,cancel=None):
            if len(audio)>7000 and not started.is_set():
                started.set();time.sleep(.08)
            decoded.append(audio)
            return 'complete'
        listen_once_live(None,None,cancel,microphone=Mic,transcribe=transcribe,
                         emit=lambda e,**d:events.append((e,d)))
        self.assertIn(('utterance',{'text':'complete'}),events)
        self.assertTrue(any(len(a)>480*55 for a in decoded))


class ContextTests(unittest.TestCase):
    def test_milestones_persist_and_page_without_reads(self):
        with tempfile.TemporaryDirectory() as tmp:
            store=Milestones(tmp)
            store.record('tool_result',{'name':'read_file','result':'text'},'task')
            store.record('tool_result',{'name':'edit_file','target':'x.py','result':'Written x.py; revision 1'},'task')
            store.record('tool_result',{'name':'edit_file','target':'x.py','result':'Written x.py; revision 1'},'task')
            store.record('tool_result',{'name':'verify','result':'exit=0\npassed'},'task')
            store.finish('task','verified')
            reopened=Milestones(tmp)
            self.assertEqual(reopened.latest()['count'],3)
            self.assertEqual([r['id'] for r in reopened.page(before=3,limit=1)['items']],[2])
            self.assertIsNone(milestone('tool_result',{'name':'edit_file','result':'ERROR: failure'}))

    def test_inventory_lookup_and_missing_cache(self):
        data={'tools':[{'name':'git','path':'C:/git.exe'}],
              'binaries':[{'name':'llama-server.exe','path':'E:/runtime/llama-server.exe'}],
              'models':[{'path':'E:/models/qwen.gguf'}]}
        self.assertEqual(find(data,'llama-server')[0]['kind'],'binaries')
        self.assertEqual(find(data,'qwen')[0]['kind'],'models')
        with tempfile.TemporaryDirectory() as tmp:self.assertEqual(load_cached(tmp),{})

    def test_import_existing_operations(self):
        with tempfile.TemporaryDirectory() as tmp:
            rows=[{'kind':'user','data':{'text':'fix'},'time':1},
                  {'kind':'tool_result','data':{'name':'write_file','target':'a','result':'Written a'},'time':2}]
            (Path(tmp)/'operations.jsonl').write_text('\n'.join(map(json.dumps,rows)),encoding='utf8')
            self.assertEqual(Milestones(tmp).latest()['items'][0]['task'],'fix')

    def test_workspace_tools_read_and_inspect(self):
        from jarvis_tools import JarvisWorkspace
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/'project';root.mkdir()
            (root/'one.py').write_text('value = 1\n',encoding='utf8')
            (root/'two.py').write_text('value = 2\n',encoding='utf8')
            ws=JarvisWorkspace(root,Path(tmp)/'state')
            try:
                result=ws.call('read_files',{'paths':['one.py','two.py']})
                self.assertIn('value = 1',result)
                self.assertIn('value = 2',result)
                self.assertEqual(len(ws.read_hash),2)
                outline=json.loads(ws.call('project_outline',{}))
                self.assertEqual(outline['files_scanned'],2)
                self.assertIn('ERROR',ws.call('read_files',{'paths':['../outside']}))
            finally:ws.db.close()


if __name__=='__main__':unittest.main()
