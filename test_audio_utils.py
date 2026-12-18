import unittest
from unittest.mock import patch

from jarvis_audio_utils import listen_once,listen_once_wake,quick_transcribe


class AudioUtilityTests(unittest.TestCase):
    @patch('jarvis_audio_utils.capture',return_value=None)
    def test_silence_does_not_load_model(self,capture):
        with patch('jarvis_audio_utils.get_model') as load:
            self.assertEqual(listen_once(),'')
            load.assert_not_called()

    @patch('jarvis_audio_utils.capture',return_value='audio')
    @patch('jarvis_audio_utils.transcribe',return_value='Jarvis open project')
    def test_wake_transcribes_before_parsing(self,transcribe,capture):
        model=object()
        self.assertEqual(listen_once_wake(model), (True,'open project'))
        transcribe.assert_called_once_with(model,'audio',wake=True)

    @patch('jarvis_audio_utils.transcribe',return_value='hello')
    def test_transcribe_uses_supplied_model(self,transcribe):
        model=object()
        self.assertEqual(quick_transcribe('sample.wav',model),'hello')
        transcribe.assert_called_once_with(model,'sample.wav')


if __name__=='__main__':unittest.main()
