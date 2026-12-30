import contextlib
import hashlib
import json
from pathlib import Path
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock,patch
from urllib.request import Request,urlopen

from jarvis_freefall import FreefallMode, control_command
from jarvis_parakeet import Parakeet
from jarvis_ui import Hub, NativeVoice,LocalServer,handler_for,run_engine
from jarvis_response_overlay import ResponseOverlay


class ConversationTests(unittest.TestCase):
    def test_semantic_routing_preserves_whole_request(self):
        mode = FreefallMode('.')
        mode.tool_runner = Mock(return_value={'status':'completed','answer':'done'})
        hub = Mock(stop=threading.Event())
        api = Mock()
        for text in ('Open Drive and put the latest invoice in a new folder',
                     'Could you get that sheet sorted by date?',
                     'Calculate 2+3 and enter the result in the open document'):
            with self.subTest(text=text):
                job = SimpleNamespace(text=text, history=[{'request':'Open the sheet'}],
                                      cancel=threading.Event())
                api.request.return_value = {'choices':[{'message':{'content':'desktop'}}]}
                mode.run(api,job,hub)
                mode.tool_runner.assert_called_with(api,job,hub)
                self.assertEqual(job.text,text)
                self.assertIn('Open the sheet',api.request.call_args.args[1]['messages'][1]['content'])

    def test_how_to_question_cannot_trigger_desktop_action(self):
        api = Mock()
        api.request.return_value = {'choices':[{'message':{'content':'desktop'}}]}
        job = SimpleNamespace(text='How do I delete a folder?',history=[],cancel=threading.Event())
        with patch('jarvis_freefall_chat.answer') as answer:
            FreefallMode('.').run(api,job,Mock())
            answer.assert_called_once()

    def test_invalid_model_label_falls_back_to_native_calculator(self):
        api = Mock()
        api.request.return_value = {'choices':[{'message':{'content':'delete everything'}}]}
        job = SimpleNamespace(text='calculate 2+3',history=[],cancel=threading.Event())
        result = FreefallMode('.').run(api,job,Mock())
        self.assertEqual(result['answer'],'2 + 3 = 5')

    def test_http_mode_switch_and_two_followups(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);hub=Hub();hub.freefall=FreefallMode(root)
            hub.workspace=root;hub.engine='ready'
            http=LocalServer(('127.0.0.1',0),handler_for(hub,None))
            server_thread=threading.Thread(target=http.serve_forever,daemon=True)
            server_thread.start()
            base='http://127.0.0.1:'+str(http.server_address[1])
            headers={'X-Jarvis-Token':hub.token,'Content-Type':'application/json'}
            def post(text):
                request=Request(base+'/api/task',json.dumps({'text':text}).encode(),headers)
                with urlopen(request,timeout=5) as response:self.assertEqual(response.status,202)
            def snapshot():
                with urlopen(Request(base+'/api/events',headers=headers),timeout=5) as response:
                    return json.load(response)
            def wait_answer(expected):
                deadline=time.monotonic()+5
                while time.monotonic()<deadline:
                    state=snapshot()
                    if any(e['kind']=='answer' and e['data'].get('text')==expected for e in state['events']):
                        return
                    time.sleep(.02)
                self.fail('No answer received for '+expected)
            args=SimpleNamespace(port=8081,allow_commands=True,allow_web=True,read_only=False,
                                 budget_min=1,steps=2,rounds=1)
            @contextlib.contextmanager
            def server(*args):yield SimpleNamespace(profile={'vision':True})
            normal=Mock()
            try:
                with (patch.object(hub.freefall,'run',side_effect=[
                        {'status':'completed','answer':'First reply'},
                        {'status':'completed','answer':'Second reply'}]) as screen,
                      patch('jarvis_ui.load_recovery')):
                    worker=threading.Thread(target=run_engine,
                        args=(hub,args,(root,root,root,{},None),normal,server,None),daemon=True)
                    worker.start()
                    try:
                        post('open freefall')
                        self.assertTrue(snapshot()['freefall'])
                        post('First question');wait_answer('First reply')
                        post('Second question');wait_answer('Second reply')
                        self.assertTrue(snapshot()['freefall'])
                        post('close freefall')
                        self.assertFalse(snapshot()['freefall'])
                        self.assertEqual(screen.call_count,2)
                        normal.assert_not_called()
                    finally:
                        hub.stop.set();worker.join(5)
            finally:
                hub.stop.set();http.shutdown();http.server_close();server_thread.join(5)

    def test_open_and_close_change_real_mode_without_a_model_turn(self):
        with tempfile.TemporaryDirectory() as tmp:
            hub=Hub();hub.freefall=FreefallMode(tmp)
            hub.workspace=Path(tmp)/'unchanged'
            hub.mode_changed=Mock()
            hub.response_overlay=ResponseOverlay(hub)
            with patch.object(hub.response_overlay,'_send') as send:
                hub.response_overlay.process=SimpleNamespace(poll=lambda:None)
                opened=hub.submit('Hey Jarvis, open freefall','text')
                self.assertTrue(opened.done.is_set())
                self.assertEqual(opened.result['answer'],'Freefall mode is on.')
                self.assertTrue(hub.snapshot(0)['freefall'])
                self.assertEqual(hub.snapshot(0)['voice_mode'],'conversation')
                self.assertEqual(hub.snapshot(0)['workspace'],str(Path(tmp)/'unchanged'))
                self.assertTrue(hub.jobs.empty())
                self.assertTrue(any(c.args[0].get('kind')=='mode_on' for c in send.call_args_list))
                closed=hub.submit('close freefall','text')
                self.assertTrue(closed.done.is_set())
                self.assertFalse(hub.snapshot(0)['freefall'])
                self.assertEqual(hub.snapshot(0)['voice_mode'],'wake')
                self.assertTrue(any(c.args[0].get('kind')=='mode_off' for c in send.call_args_list))
                self.assertEqual(hub.mode_changed.call_count,2)
        self.assertIsNone(control_command('open freefall logs'))
        self.assertIsNone(control_command('explain how to open freefall'))

    def test_open_mode_stops_existing_work_without_waiting_for_model(self):
        hub=Hub();hub.freefall=FreefallMode('.')
        running=hub.submit('Work on a file')
        opened=hub.submit('open freefall')
        self.assertTrue(opened.done.is_set())
        self.assertTrue(running.stop_requested)
        self.assertTrue(hub.freefall.enabled)

    def test_failed_model_cannot_claim_freefall_started(self):
        hub=Hub();hub.freefall=FreefallMode('.');hub.engine='error'
        result=hub.submit('open freefall')
        self.assertIn('model is unavailable',result.result['answer'])
        self.assertFalse(hub.snapshot(0)['freefall'])

    def test_unavailable_mode_never_claims_activation(self):
        hub=Hub()
        self.assertIn('unavailable',hub.freefall_control('uh can you turn on free fall mode please?'))

    def test_text_mode_switch_interrupts_active_work(self):
        hub=Hub();hub.freefall=FreefallMode('.')
        job=hub.submit('Work on a file')
        self.assertEqual(hub.interrupt_for_mode('Run Freefall'),'Freefall mode is on.')
        self.assertTrue(job.stop_requested)
        self.assertTrue(hub.freefall.enabled)
        self.assertIsNone(hub.interrupt_for_mode('Explain how to run Freefall'))

    def test_polite_activation_routes_next_turn_to_freefall(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            hub=Hub();hub.freefall=FreefallMode(root)
            hub.response_overlay=ResponseOverlay(hub)
            args=SimpleNamespace(port=8081,allow_commands=True,allow_web=True,read_only=False,
                                 budget_min=1,steps=2,rounds=1)
            prepared=(root,root,root,{},None)
            @contextlib.contextmanager
            def server(*args):yield SimpleNamespace(profile={'vision':True})
            normal=Mock(return_value={'status':'completed','answer':'Normal answer'})
            with patch.object(hub.response_overlay,'_send') as send, \
                 patch.object(hub.freefall,'run',return_value={'status':'completed','answer':'Screen answer'}) as screen, \
                 patch('jarvis_ui.load_recovery'):
                worker=threading.Thread(target=run_engine,args=(hub,args,prepared,normal,server,None),daemon=True)
                worker.start()
                try:
                    activation=hub.submit('open freefall','native')
                    self.assertTrue(activation.done.wait(5))
                    self.assertTrue(hub.freefall.enabled)
                    self.assertTrue(any(c.args[0].get('kind')=='mode_on' for c in send.call_args_list))
                    question=hub.submit('What is on my screen?','native')
                    self.assertTrue(question.done.wait(5))
                    self.assertEqual(question.result['answer'],'Screen answer')
                    screen.assert_called_once()
                    followup=hub.submit('Describe the next window','native')
                    self.assertTrue(followup.done.wait(5))
                    self.assertEqual(followup.result['answer'],'Screen answer')
                    self.assertEqual(screen.call_count,2)
                    self.assertTrue(hub.snapshot(0)['freefall'])
                    normal.assert_not_called()
                    hub.freefall_control('Could you turn off Freefall mode, please?')
                    self.assertFalse(hub.freefall.enabled)
                    regular=hub.submit('What is 2 + 2?','native')
                    self.assertTrue(regular.done.wait(5))
                    normal.assert_called_once()
                finally:
                    hub.stop.set();worker.join(5)

    def test_mode_controls_preserve_shared_chat(self):
        mode=FreefallMode('.')
        self.assertIn('already off',mode.control('turn off Freefall'))
        self.assertFalse(mode.enabled)
        self.assertEqual(control_command('Hey Jarvis, turn on free fall mode'),'freefall_on')
        self.assertEqual(control_command('Can you turn on free fall mode, please?'),'freefall_on')
        self.assertEqual(control_command('can you uh turn on free fall mode please?'),'freefall_on')
        self.assertIsNone(control_command('Can you explain how to turn on free fall mode?'))
        self.assertEqual(control_command('turn off'),'clarify')
        hub=Hub();hub.freefall=mode
        self.assertIn('Which',hub.freefall_control('turn off'))
        mode.control('Freefall on')
        mode.control('Freefall off')
        self.assertFalse(mode.enabled)

    def test_native_switches_between_wake_and_conversation(self):
        hub=Hub();hub.freefall=FreefallMode('.')
        cancel=threading.Event();calls=[]
        class Voice:
            def start(self):return {'voice':'test'}
            def listen(self,on_event):
                calls.append('wake')
                if len(calls)==1:return 'Can you turn on free fall mode, please?'
                cancel.set();return ''
            def listen_conversation(self,on_event):
                calls.append('conversation')
                return 'Freefall off'
            def close(self):pass
        args=SimpleNamespace(wake_word='Hey Jarvis',culture='',voice_name='',confidence=.55)
        controller=NativeVoice(hub,args,lambda *args:Voice())
        controller.cancel=cancel
        hub.mode_changed=controller.refresh_listening
        controller._run(cancel)
        self.assertEqual(calls,['wake','conversation','wake'])
        self.assertFalse(hub.freefall.enabled)

    def test_mic_and_voice_are_independent(self):
        hub=Hub();hub.freefall=FreefallMode('.')
        changed=threading.Event();values=[]
        def control(muted):values.append(muted);changed.set()
        hub.mic_control=control
        hub.speech=SimpleNamespace(begin=lambda _:1)
        hub.freefall_control('Freefall on')
        hub.freefall_control('voice on')
        self.assertEqual(hub.freefall_control('mute mic'),'Microphone muted.')
        self.assertTrue(changed.wait(2))
        self.assertEqual(values,[True])
        self.assertTrue(hub.speak_replies)
        self.assertTrue(hub.freefall.enabled)
        self.assertEqual(hub.freefall_control('voice off'),'Voice output is off.')
        self.assertTrue(hub.mic_muted)

    def test_conversation_accepts_speech_without_wake(self):
        try:import numpy as np
        except ImportError:self.skipTest('NumPy unavailable')
        from jarvis_live_audio import listen_conversation
        cancel=threading.Event();events=[]
        class Mic:
            def __init__(self,_):self.n=0
            def __enter__(self):return self
            def __exit__(self,*args):pass
            def read(self):
                self.n+=1;time.sleep(.002)
                if self.n>500:cancel.set()
                return np.full(480,.04 if self.n<=18 else .001,dtype='float32')
        with patch('jarvis_wake.WakeDetector',side_effect=AssertionError('Wake detector used')):
            listen_conversation(None,object(),'Hey Jarvis',None,cancel,microphone=Mic,
                transcribe=lambda *a,**kw:'Open the calendar',conversation=True,response_only=True,
                emit=lambda event,**data:events.append((event,data)))
        self.assertIn(('utterance',{'text':'Open the calendar'}),events)
        self.assertFalse(any(e=='wake' for e,_ in events))


class ParakeetTests(unittest.TestCase):
    def test_decode_normalizes_and_respects_cancellation(self):
        try:import numpy as np
        except ImportError:self.skipTest('NumPy unavailable')
        received=[]
        class Stream:
            result=SimpleNamespace(text=' Turn on Freefall ')
            def accept_waveform(self,rate,samples):received.append((rate,samples.copy()))
        model=Parakeet.__new__(Parakeet)
        model.lock=threading.Lock()
        model.recognizer=SimpleNamespace(create_stream=Stream,decode_stream=lambda stream:None)
        self.assertEqual(model.transcribe_audio(np.array([.01,-.01])),'Turn on Freefall')
        self.assertEqual(received[0][0],16000)
        self.assertAlmostEqual(float(received[0][1][0]),.08,places=5)
        cancel=threading.Event();cancel.set()
        self.assertEqual(model.transcribe_audio(np.ones(4),cancel),'')
        self.assertEqual(model.transcribe_audio(np.array([float('nan')])),'')
        self.assertEqual(len(received),1)

    def test_installer_verifies_local_model_files(self):
        from install_jarvis_parakeet import download
        payload=b'parakeet test'
        metadata={'tokens.txt':(len(payload),hashlib.sha256(payload).hexdigest())}
        with tempfile.TemporaryDirectory() as tmp, patch('install_jarvis_parakeet.FILES',metadata):
            root=Path(tmp);source=root/'source';source.mkdir()
            dest=root/'model';dest.mkdir()
            (source/'tokens.txt').write_bytes(payload)
            download('tokens.txt',dest,source)
            self.assertEqual((dest/'tokens.txt').read_bytes(),payload)
            (source/'tokens.txt').write_bytes(b'corrupt')
            (dest/'tokens.txt').unlink()
            with self.assertRaises(RuntimeError):download('tokens.txt',dest,source)
            self.assertFalse((dest/'tokens.txt').exists())

    def test_model_requires_a_current_verification_marker(self):
        import json
        from jarvis_parakeet import asset_signature,assets_ready,model_dir
        payload=b'test model'
        files={'tokens.txt':(len(payload),hashlib.sha256(payload).hexdigest())}
        with tempfile.TemporaryDirectory() as tmp,patch('jarvis_parakeet.FILES',files):
            root=Path(tmp);folder=model_dir(root);folder.mkdir()
            (folder/'tokens.txt').write_bytes(payload)
            self.assertFalse(assets_ready(root))
            (folder/'verified.json').write_text(json.dumps(asset_signature(root)),encoding='utf8')
            self.assertTrue(assets_ready(root))
            (folder/'tokens.txt').write_bytes(b'bad')
            self.assertFalse(assets_ready(root))


if __name__=='__main__':unittest.main()
