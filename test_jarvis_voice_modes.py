import threading
import unittest
from unittest.mock import Mock, patch

from jarvis_audio_host import listen_voice_mode, transcribe
from jarvis_neural_voice import NeuralVoice, make_voice
from jarvis_voice import VoiceError


class VoiceModesTests(unittest.TestCase):
    def test_wake_and_conversation_use_same_transcriber(self):
        model=Mock();wake_model=object();cancel=threading.Event()
        args=(model,wake_model,'Jarvis',None,cancel)
        options=dict(microphone=Mock(),emit=Mock(),followup=threading.Event(),activity=None)
        with patch('jarvis_live_audio.listen_conversation') as listen:
            listen_voice_mode('listen',*args,**options)
            listen_voice_mode('listen_conversation',*args,**options)
        first,second=listen.call_args_list
        self.assertIs(first.args[0],model);self.assertIs(second.args[0],model)
        self.assertIs(first.kwargs['transcribe'],transcribe)
        self.assertIs(second.kwargs['transcribe'],transcribe)
        self.assertFalse(first.kwargs['conversation']);self.assertTrue(second.kwargs['conversation'])
        audio=object();transcribe(model,audio,True,cancel=cancel);transcribe(model,audio,False,cancel=cancel)
        self.assertEqual(model.transcribe_audio.call_count,2)
        model.transcribe_audio.assert_called_with(audio,cancel=cancel)

    def test_missing_neural_voice_does_not_silently_switch_transcribers(self):
        with patch('jarvis_neural_voice.installed',return_value=True):
            self.assertIsInstance(make_voice('.'),NeuralVoice)
        with patch('jarvis_neural_voice.installed',return_value=False):
            with self.assertRaisesRegex(VoiceError,'Parakeet'):make_voice('.')
