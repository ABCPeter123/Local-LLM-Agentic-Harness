"""Regression tests for shared inference, wake capture and context reuse."""
import json
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from jarvis_chat_fast import conversational
from jarvis_inference import SharedModelAPI
from jarvis_wake import WakeDetector,command_after_wake,wake_preroll


class WakeTests(unittest.TestCase):
    def test_streaming_wake_and_transcription_disagreement(self):
        class Recognizer:
            def AcceptWaveform(self,pcm):return False
            def PartialResult(self):return json.dumps({'partial':'hey jarvis'})
            def Reset(self):pass
        try:import numpy as np
        except ImportError:self.skipTest('NumPy unavailable')
        detector=WakeDetector(None,'Hey Jarvis',Recognizer())
        self.assertFalse(detector.push(np.zeros(480)))
        self.assertFalse(detector.push(np.zeros(480)))
        self.assertTrue(detector.push(np.zeros(480)))
        self.assertEqual(command_after_wake('Hey Jervis, turn on Freefall.','Hey Jarvis',True),
                         (True,'turn on Freefall.'))
        self.assertEqual(command_after_wake('Hey Jervis, open the calendar.','Hey Jarvis'),
                         (True,'open the calendar.'))
        self.assertEqual(command_after_wake('turn on Freefall','Hey Jarvis',True),
                         (True,'turn on Freefall'))
        self.assertEqual(command_after_wake('turn on Freefall','Hey Jarvis',False),(False,''))
        self.assertEqual(command_after_wake('Hey Jarvis.','Hey Jarvis',True),(True,''))

    def test_partial_wake_allows_bounded_fallback(self):
        try:import numpy as np
        except ImportError:self.skipTest('NumPy unavailable')
        class Recognizer:
            def AcceptWaveform(self,pcm):return False
            def PartialResult(self):return json.dumps({'partial':'hey'})
            def Reset(self):pass
        detector=WakeDetector(None,'Hey Jarvis',Recognizer())
        self.assertFalse(detector.push(np.zeros(480)))
        self.assertTrue(detector.possible)

    def test_preroll_keeps_onset_and_trailing_silence(self):
        try:import numpy as np
        except ImportError:self.skipTest('NumPy unavailable')
        quiet=np.zeros(480,dtype='float32');speech=np.full(480,.02,dtype='float32')
        frames=[quiet]*30+[speech]*8+[quiet]*10
        kept=wake_preroll(frames)
        self.assertLess(len(kept),len(frames))
        self.assertEqual(sum(bool(np.any(f)) for f in kept),8)

    def test_late_vad_does_not_drop_same_breath_command(self):
        try:import numpy as np
        except ImportError:self.skipTest('NumPy unavailable')
        cancel=threading.Event();events=[];decoded=[]
        class Mic:
            n=0
            def __init__(self,_):pass
            def __enter__(self):return self
            def __exit__(self,*args):pass
            def read(self):
                self.n+=1;time.sleep(.001)
                if self.n>1000:cancel.set()
                level=.02 if 9<=self.n<=16 else .04 if 17<=self.n<=24 else 0
                return np.full(480,level,dtype='float32')
        class Detector:
            def __init__(self,*args):self.n=0;self.possible=False
            def push(self,frame):self.n+=1;return self.n==17
            def reset(self):pass
        class LateActivity:
            probability=0.
            def push(self,frame):return False
        def transcribe(model,audio,wake=False,cancel=None):
            decoded.append(audio)
            return 'Hey Jarvis, turn on Freefall mode.' if audio.max()>.03 and np.any(
                np.isclose(audio,.02)) else 'turn off'
        from jarvis_live_audio import listen_conversation
        with patch('jarvis_wake.WakeDetector',Detector):
            listen_conversation(None,object(),'Hey Jarvis',None,cancel,microphone=Mic,
                transcribe=transcribe,activity=LateActivity,response_only=True,
                emit=lambda event,**data:events.append((event,data)))
        self.assertFalse(cancel.is_set())
        self.assertEqual(len(decoded),1)
        self.assertIn(('utterance',{'text':'turn on Freefall mode.'}),events)

    def test_fallback_reuses_completed_decode(self):
        try:import numpy as np
        except ImportError:self.skipTest('NumPy unavailable')
        cancel=threading.Event();events=[];decoded=[]
        class Mic:
            n=0
            def __init__(self,_):pass
            def __enter__(self):return self
            def __exit__(self,*args):pass
            def read(self):
                self.n+=1;time.sleep(.001)
                if self.n>1000:cancel.set()
                return np.full(480,.02 if 6<=self.n<=25 else 0,dtype='float32')
        class Detector:
            def __init__(self,*args):self.possible=False
            def push(self,frame):
                if frame.max()>.01:self.possible=True
                return False
            def reset(self):self.possible=False
        class Activity:
            probability=0.
            def push(self,frame):self.probability=1. if frame.max()>.01 else 0.;return bool(self.probability)
        def transcribe(model,audio,wake=False,cancel=None):
            decoded.append(audio);return 'Hey Jervis, turn on freeful mode.'
        from jarvis_live_audio import listen_conversation
        with patch('jarvis_wake.WakeDetector',Detector):
            listen_conversation(None,object(),'Hey Jarvis',None,cancel,microphone=Mic,
                transcribe=transcribe,activity=Activity,response_only=True,
                emit=lambda event,**data:events.append((event,data)))
        self.assertFalse(cancel.is_set())
        self.assertEqual(len(decoded),1)
        self.assertIn(('utterance',{'text':'turn on freeful mode.'}),events)


class SharedContextTests(unittest.TestCase):
    def test_conversational_fast_path_excludes_actions(self):
        self.assertTrue(conversational('Explain recursion.'))
        self.assertTrue(conversational('Tell me more.',[{'request':'Explain recursion'}]))
        for task in ('Explain my project','What is the latest news?','Open the calendar',
                     'Explain how to delete a file','What is my CPU usage?'):
            self.assertFalse(conversational(task),task)

    def test_index_reused_and_invalidated(self):
        from jarvis import JarvisWorkspace
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp);root=base/'repo';root.mkdir();state=base/'state'
            (root/'a.py').write_text('def first():\n    return 1\n')
            def index():
                w=JarvisWorkspace(root,state,True,None,commands=False,web=False,servers={})
                try:return w.repo_index()
                finally:w.db.close()
            first=index();second=index()
            self.assertIs(first.docs,second.docs)
            (root/'a.py').write_text('def second():\n    return 123\n')
            third=index()
            self.assertIsNot(first.docs,third.docs)
            (root/'b.py').write_text('value = 2\n')
            self.assertIn('b.py',index().docs)

    def test_named_file_avoids_repository_scan(self):
        from jarvis import JarvisWorkspace,JarvisAgent
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp);root=base/'repo';root.mkdir()
            (root/'sample.py').write_text('def value():\n    return 1\n')
            ws=JarvisWorkspace(root,base/'state',True,None,commands=False,web=False,servers={})
            try:
                with patch.object(ws,'repo_index',side_effect=AssertionError('unexpected scan')):
                    agent=JarvisAgent(SimpleNamespace(profile={}),ws,'Fix sample.py value',base/'task.json',8)
                self.assertEqual(agent.prefetched,['sample.py'])
                self.assertLess(len(agent.tools),len(agent.available_tools))
            finally:ws.db.close()

    def test_runtime_request_avoids_repository_scan(self):
        from jarvis import JarvisWorkspace,JarvisAgent
        from types import SimpleNamespace
        root=Path(__file__).resolve().parent
        with tempfile.TemporaryDirectory() as tmp:
            ws=JarvisWorkspace(root,Path(tmp),True,None,commands=False,web=False,servers={})
            try:
                with patch.object(ws,'repo_index',side_effect=AssertionError('unexpected scan')):
                    agent=JarvisAgent(SimpleNamespace(profile={}),ws,
                        'Fix JARVIS microphone wake and Freefall context speed',Path(tmp)/'task.json',8)
                self.assertIn('jarvis_live_audio.py',agent.prefetched)
                self.assertIn('jarvis_freefall.py',agent.prefetched)
                self.assertIn('repo_index.py',agent.prefetched)
            finally:ws.db.close()

    def test_chat_uses_one_short_request_with_shared_history(self):
        from jarvis_chat_fast import answer
        from types import SimpleNamespace
        calls=[];events=[]
        api=SimpleNamespace(request=lambda path,data,timeout: calls.append(data) or
            {'choices':[{'message':{'content':'A recursive function calls itself.'}}]})
        result=answer(api,'Explain recursion.',[{'request':'What is a function?','answer':'A mapping.'}],
                      lambda event,data:events.append(event))
        self.assertEqual(result['status'],'completed_unverified')
        self.assertEqual(len(calls),1)
        self.assertNotIn('tools',calls[0])
        self.assertIn('What is a function?',[m['content'] for m in calls[0]['messages']])
        self.assertEqual(events,['model_start'])

    def test_model_requests_do_not_overlap(self):
        lock=threading.Lock();active=0;maximum=0
        class API:
            def request(self,path,data=None,timeout=300):
                nonlocal active,maximum
                with lock:active+=1;maximum=max(maximum,active)
                time.sleep(.02)
                with lock:active-=1
                return {}
        api=SharedModelAPI(API())
        threads=[threading.Thread(target=api.request,args=('/v1/chat/completions',{})) for _ in range(4)]
        for thread in threads:thread.start()
        for thread in threads:thread.join()
        self.assertEqual(maximum,1)
        with api.inference(1):
            with self.assertRaises(TimeoutError):api.request('/v1/chat/completions',{},timeout=.01)

    def test_external_worker_reserves_model_and_slot(self):
        from contextlib import contextmanager
        from types import SimpleNamespace
        events=[]
        @contextmanager
        def inference():
            events.append('start')
            try:yield
            finally:events.append('end')
        slot=SimpleNamespace(inference=inference,schedule=lambda:events.append('save'))
        api=SharedModelAPI(SimpleNamespace(slot_cache=slot))
        with api.external_inference():
            with self.assertRaises(TimeoutError):
                with api.inference(.01):pass
        self.assertEqual(events,['start','end','save'])


if __name__=='__main__':unittest.main()
