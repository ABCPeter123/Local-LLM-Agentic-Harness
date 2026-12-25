import io
import json
from types import SimpleNamespace
import unittest
from unittest.mock import Mock,patch

from jarvis_response_overlay import ResponseOverlay


class OverlayTests(unittest.TestCase):
    def test_text_prompt_from_floating_window_uses_native_jarvis_path(self):
        hub=SimpleNamespace(freefall=SimpleNamespace(enabled=True),speak_replies=False,
                            mic_muted=False,voice='off',busy=False,
                            submit=Mock(),response_overlay=None)
        class Process:
            stdout=io.StringIO(json.dumps({'kind':'prompt','text':'open the maps app'})+'\n')
            def poll(self):return 0
            def wait(self,timeout=None):return 0
        overlay=ResponseOverlay(hub,'.')
        process=Process();overlay.process=process
        overlay._read(process)
        hub.submit.assert_called_once_with('open the maps app',source='native')

    def test_dead_overlay_restarts_with_activation_animation(self):
        hub=SimpleNamespace(freefall=SimpleNamespace(enabled=True),speak_replies=False,
                            mic_muted=False,voice='listening',busy=False)
        overlay=ResponseOverlay(hub,'.');overlay.active=True
        overlay.process=Mock();overlay.process.poll.return_value=1
        with patch.object(overlay,'_send') as send:
            overlay.refresh()
            self.assertEqual(send.call_args.args[0]['kind'],'mode_on')
            self.assertTrue(send.call_args.kwargs['create'])

    def test_normal_mode_only_creates_overlay_for_replies_or_approvals(self):
        hub=SimpleNamespace(freefall=SimpleNamespace(enabled=False),speak_replies=False,
                            mic_muted=False,voice='listening',busy=False)
        overlay=ResponseOverlay(hub,'.')
        with patch('jarvis_response_overlay.subprocess.Popen') as spawn:
            overlay.refresh()
            spawn.assert_not_called()
        with patch.object(overlay,'_send') as send:
            overlay.publish('Ordinary JARVIS response')
            self.assertEqual(send.call_args.args[0]['text'],'Ordinary JARVIS response')
            self.assertTrue(send.call_args.kwargs['create'])
            overlay.confirm({'id':'x'})
            self.assertEqual(send.call_args.args[0]['kind'],'confirm')

    def test_mode_switch_and_responses(self):
        mode=SimpleNamespace(enabled=True)
        hub=SimpleNamespace(freefall=mode,speak_replies=False,mic_muted=False,voice='listening',busy=False)
        overlay=ResponseOverlay(hub,'.')
        overlay.process=Mock();overlay.process.poll.return_value=None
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
            self.assertEqual(send.call_args.args[0]['kind'],'mode_off')
            send.reset_mock()
            overlay.publish('Freefall is off.')
            self.assertEqual(send.call_args.args[0]['text'],'Freefall is off.')


if __name__=='__main__':unittest.main()
