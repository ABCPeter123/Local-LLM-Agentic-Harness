import json
from contextlib import nullcontext
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from jarvis_audio_core import Segmenter,split_wake,usable_segments,unfinished_command
from jarvis_audio_host import listen,transcribe
from jarvis_neural_voice import make_voice,NeuralSpeaker
from jarvis_voice import WindowsVoice,VoiceError
from jarvis_voice_assets import installed,voice_path,READY_VERSION
from jarvis import execute_task


class AudioTests(unittest.TestCase):
    def test_wake_requires_phrase_at_start(self):
        self.assertEqual(split_wake('Hey Jarvis, open the project','Hey Jarvis'),(True,'open the project'))
        self.assertEqual(split_wake('hey jarvis.','Hey Jarvis'),(True,''))
        self.assertEqual(split_wake('Hey, Jarvis, build a site.','Hey Jarvis'),(True,'build a site.'))
        self.assertEqual(split_wake('I told Jarvis about it','Hey Jarvis'),(False,''))
        self.assertEqual(split_wake('We were talking about Hey Jarvis','Hey Jarvis'),(False,''))
        self.assertEqual(split_wake('Jarvis is a name','Hey Jarvis'),(False,''))
        self.assertEqual(split_wake('Hey Jarvison','Hey Jarvis'),(False,''))
        self.assertEqual(split_wake('Okay computer, run','Okay computer'),(True,'run'))

    def test_unfinished_commands_wait_for_continuation(self):
        self.assertTrue(unfinished_command('Make a website and...'))
        self.assertTrue(unfinished_command('Build a'))
        self.assertFalse(unfinished_command('Build a website.'))

    def test_segmenter_preroll_and_silence(self):
        segment=Segmenter()
        for i in range(20):self.assertIsNone(segment.push(('quiet',i),.001))
        for i in range(12):self.assertIsNone(segment.push(('speech',i),.03))
        result=None
        for i in range(35):
            result=segment.push(('end',i),.001)
            if result is not None:break
        self.assertTrue(result)
        self.assertTrue(any(f[0]=='quiet' for f in result))
        self.assertTrue(any(f[0]=='speech' for f in result))

    def test_segmenter_rejects_brief_noise_and_bounds_duration(self):
        segment=Segmenter(maximum=.6)
        for _ in range(3):segment.push('click',.04)
        result=None
        for _ in range(35):
            result=segment.push('quiet',.001)
            if result is not None:break
        self.assertEqual(result,[])
        segment=Segmenter(maximum=.6)
        result=None
        for _ in range(30):
            result=segment.push('speech',.04)
            if result is not None:break
        self.assertTrue(result);self.assertLessEqual(len(result),21)

    def test_no_speech_filter_and_transcription(self):
        segments=[SimpleNamespace(text=' Hello ',no_speech_prob=.1,avg_logprob=-.3),
                  SimpleNamespace(text='hallucination',no_speech_prob=.9,avg_logprob=-2)]
        self.assertEqual(usable_segments(segments),'Hello')
        model=SimpleNamespace(transcribe_audio=lambda audio,cancel=None:'Hello' if audio else '')
        self.assertEqual(transcribe(model,b'audio'),'Hello')
        self.assertEqual(transcribe(model,None),'')

    def test_wake_and_command_same_utterance(self):
        events=[]
        with patch('jarvis_audio_host.Microphone',return_value=nullcontext(SimpleNamespace())), \
             patch('jarvis_audio_host.capture',return_value=b'audio'), \
             patch('jarvis_audio_host.transcribe',return_value='Hey Jarvis, check tests'), \
             patch('jarvis_audio_host.speak') as speak, \
             patch('jarvis_audio_host.emit',side_effect=lambda e,**d:events.append((e,d))):
            listen(None,None,'Hey Jarvis',None)
        self.assertEqual([e for e,_ in events],['wake','utterance'])
        self.assertEqual(events[-1][1]['text'],'check tests')
        speak.assert_not_called()

    def test_wake_retries_missing_command(self):
        events=[]
        with patch('jarvis_audio_host.Microphone',return_value=nullcontext(SimpleNamespace(
             pending_speech=lambda:False,discard_before=lambda t:None))), \
             patch('jarvis_audio_host.wake_chime') as chime, \
             patch('jarvis_audio_host.capture',return_value=b'audio'), \
             patch('jarvis_audio_host.transcribe',side_effect=['Hey Jarvis','','open the file']), \
             patch('jarvis_audio_host.speak') as speak, \
             patch('jarvis_audio_host.emit',side_effect=lambda e,**d:events.append((e,d))):
            listen(None,None,'Hey Jarvis',None)
        self.assertEqual([e for e,_ in events],['wake','command_listening','retry','command_listening','utterance'])
        self.assertEqual(events[-1][1]['text'],'open the file')
        chime.assert_called_once()
        speak.assert_not_called()

    def test_install_marker_requires_real_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/'ready.json').write_text(json.dumps({'version':READY_VERSION}))
            self.assertFalse(installed(root))
            for p in [root/'venv'/'Scripts'/'python.exe',voice_path(root),
                      voice_path(root).with_suffix('.onnx.json'),root/'whisper'/'model.bin',
                      root/'whisper'/'tokenizer.json']:
                p.parent.mkdir(parents=True,exist_ok=True);p.touch()
            self.assertTrue(installed(root))

    def test_voice_protocol_passes_level_and_once(self):
        voice=WindowsVoice()
        for event in ({'event':'level','level':.3},{'event':'utterance','text':'hello'}):
            voice.events.put(event)
        events=[]
        with patch.object(voice,'_send') as send:
            self.assertEqual(voice.listen_once(events.append),'hello')
        send.assert_called_once_with('listen_once')
        self.assertEqual(events[0]['level'],.3)

    def test_speaker_reuses_worker_and_rejects_large_text(self):
        speaker=NeuralSpeaker('/tmp/fake')
        with self.assertRaises(ValueError):speaker.synthesize('x'*701)
        worker=SimpleNamespace(_launch=lambda *a:None,_send=lambda *a,**k:None,
                               _event=lambda *a:{'event':'audio','data':'YWJj'},close=lambda:None)
        with patch('jarvis_neural_voice.WindowsVoice',return_value=worker) as factory:
            self.assertEqual(speaker.synthesize('hello'),'YWJj')
            self.assertEqual(speaker.synthesize('again'),'YWJj')
        factory.assert_called_once();speaker.close()

    def test_smalltalk_avoids_repository_tools(self):
        calls=[];events=[]
        api=SimpleNamespace(request=lambda path,data,timeout=300:
            calls.append(data) or {'choices':[{'message':{'content':'Hello.'}}]})
        with patch('jarvis.CoolingAPI',lambda raw,deadline:raw):
            result=execute_task(api,Path('.'),Path('.'),'Hello Jarvis',[],commands=False,web=False,
                servers={},read_only=False,verify=None,budget=30,steps=5,rounds=1,
                on_event=lambda kind,data:events.append(kind))
        self.assertEqual(result['answer'],'Hey. What would you like to work on?')
        self.assertEqual(calls,[]);self.assertNotIn('model_start',events)


if __name__=='__main__':unittest.main()
