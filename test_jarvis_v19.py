"""Regression tests for speech endpoints, quick replies and bounded tasks."""
import json
from pathlib import Path
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock,patch

from jarvis_audio_core import Segmenter
from jarvis_file_tools import version_inventory_request
from jarvis_persistence import supervise


class SpeechTests(unittest.TestCase):
    def test_speech_labels_override_loud_background(self):
        seg=Segmenter(silence=.57,onset=2,minimum=.09)
        for _ in range(60):self.assertIsNone(seg.push('fan',.2,False))
        self.assertFalse(seg.frames)
        for word in ('first','middle','last','last syllable'):
            self.assertIsNone(seg.push(word,.001,True))
        result=None
        for _ in range(25):
            result=seg.push('tail',.2,False)
            if result is not None:break
        self.assertIn('last syllable',result)
        self.assertLessEqual(result.count('tail'),20)

    def test_late_wake_keeps_finished_audio(self):
        try:import numpy as np
        except ImportError:self.skipTest('numpy unavailable')
        from jarvis_live_audio import listen_conversation
        cancel=threading.Event();events=[];captured=[]
        class Mic:
            def __init__(self,_):self.i=0
            def __enter__(self):return self
            def __exit__(self,*args):pass
            def read(self):
                self.i+=1
                if self.i>45:cancel.set()
                return np.full(480,.04 if self.i<=6 else 0,dtype='float32')
        class Detector:
            def __init__(self,*_):self.i=0
            def push(self,_):self.i+=1;return self.i==29
            def reset(self):pass
        class VAD:
            def push(self,frame):return bool(frame[0])
        class Live:
            def __init__(self,*_):pass
            def push(self,*_):pass
            def close(self):pass
        def transcribe(_,audio,wake):
            captured.append(audio)
            return 'Hey Jarvis, check the last words'
        with patch('jarvis_wake.WakeDetector',Detector),patch('jarvis_live_audio.LiveWhisper',Live):
            listen_conversation(None,None,'Hey Jarvis',None,cancel,microphone=Mic,
                transcribe=transcribe,emit=lambda e,**d:events.append((e,d)),activity=VAD)
        self.assertIn(('utterance',{'text':'check the last words'}),events)
        self.assertGreaterEqual(len(captured[0]),6*480)

    def test_streaming_activity_preserves_state(self):
        try:import numpy as np
        except ImportError:self.skipTest('numpy unavailable')
        from jarvis_voice_activity import SpeechActivity
        class Session:
            def __init__(self):self.calls=[]
            def get_inputs(self):return [SimpleNamespace(name=x) for x in ('input','h','c')]
            def run(self,_,values):
                self.calls.append(values)
                return np.array([.8],dtype='float32'),values['h']+1,values['c']+1
        session=Session();vad=SpeechActivity(SimpleNamespace(session=session))
        self.assertFalse(vad.push(np.zeros(480,dtype='float32')))
        self.assertTrue(vad.push(np.zeros(480,dtype='float32')))
        vad.push(np.zeros(1024,dtype='float32'))
        self.assertEqual(session.calls[0]['input'].shape,(1,576))
        self.assertEqual(float(session.calls[1]['h'][0,0,0]),1.)


class TaskTests(unittest.TestCase):
    def test_first_speech_chunk_matches_prewarm(self):
        from jarvis_speech_output import first_chunk,speech_chunks
        partial='The file inventory is ready, '
        full=partial+'and the checks passed.'
        first,_=first_chunk(partial)
        self.assertEqual(first,speech_chunks(full)[0])
        self.assertTrue(all(len(x)<=20 for x in speech_chunks(full,limit=20)))

    def test_quick_answers_never_call_model(self):
        from jarvis import execute_task
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/'project';root.mkdir()
            state=Path(tmp)/'state';state.mkdir()
            (root/'jarvis_voice_v2.py').write_text('x=1',encoding='utf8')
            (root/'test_jarvis_v13.py').write_text('x=1',encoding='utf8')
            api=SimpleNamespace(request=Mock(side_effect=AssertionError('Unexpected model call')))
            options=dict(commands=False,web=False,servers={},read_only=True,verify=None,
                         budget=5,steps=3,rounds=1)
            social=execute_task(api,root,state,"How's your day?",[],**options)
            self.assertLess(len(social['answer']),100)
            result=execute_task(api,root,state,'find files that belong to like older version of jarvis',[],**options)
            self.assertIn('jarvis_voice_v2.py',result['answer'])
            self.assertIn('test_jarvis_v13.py',result['answer'])
            api.request.assert_not_called()

    def test_inventory_only_matches_explicit_requests(self):
        self.assertEqual(version_inventory_request('list files from older versions of Jarvis'),'Jarvis')
        self.assertIsNone(version_inventory_request('fix the old version of Jarvis'))
        self.assertIsNone(version_inventory_request('find files containing an error'))

    def test_supervisor_has_fixed_round_limit(self):
        ws=SimpleNamespace(snapshot=lambda:{},plan_completed=0,allow_write=False)
        calls=[]
        def run():
            calls.append(1)
            return {'status':'incomplete','answer':'No progress'}
        agent=SimpleNamespace(ws=ws,task='inspect',receipts=[],turn=0,groups=[],
            checkpoint=Path('checkpoint.json'),run=run,save=lambda:None)
        api=SimpleNamespace()
        result=supervise(agent,api,steps=2,rounds=2,budget=10,cancel=threading.Event())
        self.assertEqual(result['status'],'incomplete')
        self.assertEqual(len(calls),2)

    def test_failed_search_stops_without_new_window(self):
        ws=SimpleNamespace(snapshot=lambda:{},plan_completed=0,allow_write=False)
        agent=SimpleNamespace(ws=ws,task='inspect',receipts=[],turn=0,groups=[],
            checkpoint=Path('checkpoint.json'),blocked_reason='Search stopped',
            run=lambda:{'status':'incomplete','answer':''},save=lambda:None)
        result=supervise(agent,SimpleNamespace(),steps=20,rounds=5,budget=10,cancel=threading.Event())
        self.assertEqual(result['answer'],'Search stopped')


if __name__=='__main__':unittest.main()
