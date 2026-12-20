"""Regression tests for coding handoff, local tools and audio recovery."""
import json
from pathlib import Path
import tempfile
import threading
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from jarvis_intent import capability_answer, recover_tool_call, requests_changes, tool_capability_question
from jarvis_tools import JarvisWorkspace


class CodingTests(unittest.TestCase):
    def test_intent_and_permissions(self):
        self.assertTrue(tool_capability_question('Can you build yourself new tools?'))
        self.assertTrue(tool_capability_question('Are you able to create tools?'))
        self.assertFalse(tool_capability_question('Build a tool that checks files'))
        self.assertTrue(requests_changes('Can you build a program with a database?'))
        self.assertTrue(requests_changes('I need you to fix the Python file'))
        self.assertFalse(requests_changes('How does the code work?'))
        self.assertIn('read-only',capability_answer(False,False))

    def test_only_explicit_allowed_tool_markup_is_recovered(self):
        tools=[{'function':{'name':'write_file'}}]
        content='<tool_call>{"name":"write_file","arguments":{"path":"a.py","content":"x=1"}}</tool_call>'
        self.assertEqual(recover_tool_call(content,tools,1)[0]['function']['name'],'write_file')
        self.assertFalse(recover_tool_call(content,[],1))
        self.assertFalse(recover_tool_call('Example: '+content,tools,1))

    def test_agent_retries_refusal_then_writes(self):
        from agent import Agent
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp);root=base/'project';root.mkdir()
            ws=JarvisWorkspace(root,base/'state',True)
            replies=iter([
                {'content':'I cannot edit files.'},
                {'content':'<tool_call>'+json.dumps({'name':'write_file','arguments':
                    {'path':'app.py','content':'print(42)\n'}})+'</tool_call>'},
                {'content':'Created app.py.'}])
            api=SimpleNamespace(request=lambda *a,**kw:{'choices':[{'finish_reason':'stop','message':next(replies)}]})
            try:
                agent=Agent(api,ws,'Build a Python program',base/'checkpoint.json')
                agent.require_changes=True
                with patch.object(Agent,'compact',lambda self:self.payload()):result=agent.run()
                self.assertEqual(result['status'],'completed_unverified')
                self.assertEqual((root/'app.py').read_text(),'print(42)\n')
            finally:ws.db.close()

    def test_workspace_tool_registration_and_permissions(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp);root=base/'project';root.mkdir()
            (root/'sum.py').write_text('import json, sys\na=json.load(sys.stdin)\nprint(a["x"]+a["y"])\n')
            (root/'.jarvis-tools.json').write_text(json.dumps({'sum':{'script':'sum.py','description':'Add numbers'}}))
            ws=JarvisWorkspace(root,base/'state',True,commands=True)
            try:
                self.assertIn('sum',json.loads(ws.call('list_workspace_tools',{})))
                result=ws.call('run_workspace_tool',{'name':'sum','arguments_json':'{"x":2,"y":3}'})
                self.assertIn('exit=0',result);self.assertIn('5',result)
                ws.commands=False
                self.assertIn('ERROR',ws.call('run_workspace_tool',{'name':'sum','arguments_json':'{}'}))
            finally:ws.db.close()

    def test_coding_tools_expand_without_enabling_unavailable_tools(self):
        from jarvis import JarvisAgent
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp);root=base/'project';root.mkdir()
            ws=JarvisWorkspace(root,base/'state',True,commands=True,web=False)
            try:
                agent=JarvisAgent(None,ws,'Build a Python program',base/'checkpoint.json',10)
                names=lambda:{t['function']['name'] for t in agent.tools}
                self.assertIn('write_file',names())
                self.assertNotIn('run_command',names())
                agent.enable_tool_group('commands')
                self.assertIn('run_command',names())
                agent.enable_tool_group('web')
                self.assertNotIn('web_search',names())
                agent.save()
                other=JarvisAgent(None,ws,'Build a Python program',base/'checkpoint.json',10)
                other.restore(allow_completed=True)
                self.assertIn('run_command',{t['function']['name'] for t in other.tools})
            finally:ws.db.close()

    def test_batch_creates_files_without_overwriting(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp);root=base/'project';root.mkdir()
            ws=JarvisWorkspace(root,base/'state',True)
            try:
                result=ws.call('write_files',{'files':[{'path':'app.py','content':'value=1\n'},
                                                       {'path':'test_app.py','content':'import app\n'}]})
                self.assertEqual(len(ws.changed),2);self.assertIn('Written app.py',result)
                self.assertIn('ERROR',ws.call('write_files',{'files':[{'path':'app.py','content':'bad'}]}))
                self.assertEqual((root/'app.py').read_text(),'value=1\n')
            finally:ws.db.close()


class AudioTests(unittest.TestCase):
    def test_low_confidence_variable_speech_and_stationary_noise(self):
        from jarvis_speech_gate import ForegroundCapture
        gate=ForegroundCapture()
        for _ in range(50):gate.push('room',.003,.02,.5)
        events=[gate.push('voice',.012 if i%2 else .009,.3,.6) for i in range(20)]
        events.extend(gate.push('room',.003,.02,.5) for _ in range(50))
        self.assertIn('start',events);self.assertIn('ready',events)

    def test_manual_capture_includes_quiet_and_queued_tail(self):
        try:import numpy as np
        except ImportError:self.skipTest('numpy unavailable')
        from jarvis_audio_host import ListenControl
        from jarvis_live_audio import listen_manual
        control=ListenControl();events=[];decoded=[]
        class Mic:
            def __init__(self,_):self.n=0
            def __enter__(self):return self
            def __exit__(self,*a):pass
            def read(self):
                self.n+=1
                if self.n==4:control.finish.set()
                return np.full(480,.0005,dtype='float32')
            def drain(self):return [np.full(480,.002,dtype='float32')]
        def transcribe(_,audio,wake,*,cancel=None):
            decoded.append(audio);return 'quiet command'
        listen_manual(None,None,control,microphone=Mic,transcribe=transcribe,
                      emit=lambda e,**d:events.append((e,d)))
        self.assertIn(('utterance',{'text':'quiet command'}),events)
        self.assertAlmostEqual(float(decoded[-1][-1]),.002,places=5)

    def test_whisper_recovers_missed_fast_wake(self):
        try:import numpy as np
        except ImportError:self.skipTest('numpy unavailable')
        from jarvis_live_audio import listen_conversation
        cancel=threading.Event();events=[]
        class Mic:
            def __init__(self,_):self.n=0
            def __enter__(self):return self
            def __exit__(self,*a):pass
            def read(self):
                self.n+=1;time.sleep(.002)
                if self.n>250:cancel.set()
                return np.full(480,.04 if self.n<=14 else .001,dtype='float32')
        class Detector:
            def __init__(self,*a):pass
            def reset(self):pass
            def push(self,frame):return False
        with patch('jarvis_wake.WakeDetector',Detector):
            listen_conversation(None,object(),'Hey Jarvis',None,cancel,microphone=Mic,
                transcribe=lambda *a:'Hey Jarvis, build a tool',
                emit=lambda e,**d:events.append((e,d)))
        self.assertIn(('utterance',{'text':'build a tool'}),events)
        self.assertFalse(cancel.is_set())

    def test_voice_supervisor_retries_after_failure(self):
        from jarvis_ui import Hub,NativeVoice
        hub=Hub();args=SimpleNamespace(voice_required=False)
        controller=NativeVoice(hub,args);cancel=threading.Event();calls=[]
        def run(*a):
            calls.append(1)
            if len(calls)==1:return 'device lost'
            cancel.set();return None
        with patch.object(controller,'_run',run),patch.object(cancel,'wait',return_value=False):
            controller._supervise(cancel)
        self.assertEqual(len(calls),2)


if __name__=='__main__':unittest.main()
