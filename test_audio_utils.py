import unittest
from unittest.mock import patch

from jarvis_audio_utils import listen_once, listen_once_wake, quick_transcribe


class AudioUtilityTests(unittest.TestCase):
    def test_wake_is_parsed_from_transcription(self):
        with patch('jarvis_audio_utils.capture',return_value=b'audio'), \
             patch('jarvis_audio_utils.transcribe',return_value='Hey Jarvis, open the file'):
            self.assertEqual(listen_once_wake(model=object()),(True,'open the file'))

    def test_empty_capture_never_transcribes(self):
        with patch('jarvis_audio_utils.capture',return_value=None), \
             patch('jarvis_audio_utils.transcribe') as transcribe:
            self.assertEqual(listen_once(model=object()),'')
            transcribe.assert_not_called()

    def test_quick_transcribe_uses_supplied_audio(self):
        model=object()
        with patch('jarvis_audio_utils.transcribe',return_value='hello') as transcribe:
            self.assertEqual(quick_transcribe(b'audio',model),'hello')
            transcribe.assert_called_once_with(model,b'audio')


if __name__=='__main__':unittest.main()
