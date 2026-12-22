from types import SimpleNamespace
import unittest
from unittest.mock import patch

from jarvis_response_overlay import ResponseOverlay


class OverlayTests(unittest.TestCase):
    def test_normal_mode_never_creates_an_overlay(self):
        hub=SimpleNamespace(freefall=SimpleNamespace(enabled=False),speak_replies=False,
                            mic_muted=False,voice='listening',busy=False)
        overlay=ResponseOverlay(hub)
        with patch('jarvis_response_overlay.subprocess.Popen') as spawn:
            overlay.refresh()
            overlay.publish('Ordinary JARVIS response')
            overlay.confirm({'id':'x'})
            spawn.assert_not_called()

    def test_only_freefall_responses_create_the_overlay(self):
        mode=SimpleNamespace(enabled=True)
        hub=SimpleNamespace(freefall=mode,speak_replies=False,mic_muted=False,voice='listening',busy=False)
        overlay=ResponseOverlay(hub)
        with patch.object(overlay,'_send') as send:
            overlay.refresh()
            send.assert_called_once_with({'kind':'mode_on','voice':False,'mic_muted':False,
                                          'freefall':True,'listening':True,'busy':False},create=True)
            send.reset_mock()
            overlay.publish('A response')
            self.assertEqual(send.call_args.args[0]['text'],'A response')
            self.assertTrue(send.call_args.kwargs['create'])
            send.reset_mock()
            mode.enabled=False
            overlay.refresh()
            self.assertEqual(send.call_args.args[0]['kind'],'hide')
            send.reset_mock()
            overlay.publish('Freefall is off.')
            send.assert_not_called()


if __name__=='__main__':unittest.main()
