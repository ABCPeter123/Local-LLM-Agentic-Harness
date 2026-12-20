"""Regressions from the live microphone endpoint investigation."""
import threading
import unittest

from jarvis_speech_gate import ForegroundCapture


class EndpointTests(unittest.TestCase):
    def test_finish_now_keeps_queued_tail(self):
        try:import numpy as np
        except ImportError:self.skipTest('numpy unavailable')
        from jarvis_audio_host import ListenControl
        from jarvis_live_audio import listen_once_live
        control=ListenControl();events=[];decoded=[]
        class Mic:
            def __init__(self,_):self.count=0
            def __enter__(self):return self
            def __exit__(self,*_):pass
            def read(self):
                self.count+=1
                if self.count==12:control.finish.set()
                if self.count>20:control.set()
                return np.full(480,.04,dtype='float32')
            def drain(self):return [np.full(480,.08,dtype='float32')]
        def transcribe(_,audio,wake,*,cancel=None):
            decoded.append(audio)
            return 'complete command'
        listen_once_live(None,None,control,microphone=Mic,transcribe=transcribe,
                         emit=lambda event,**data:events.append((event,data)))
        self.assertIn(('utterance',{'text':'complete command'}),events)
        self.assertAlmostEqual(float(decoded[-1][-1]),.08,places=5)

    def test_isolated_speech_like_noise_cannot_hold_a_command(self):
        gate=ForegroundCapture()
        for _ in range(15):gate.push('voice',.04,.95)
        events=[]
        for i in range(60):
            events.append(gate.push('noise',.04 if i%5==0 else .001,.92 if i%5==0 else .02))
        self.assertIn('end',events)
        self.assertIn('ready',events)
        self.assertNotIn('resume',events)

    def test_returning_speech_resumes_before_finalization(self):
        gate=ForegroundCapture()
        for _ in range(15):gate.push('first',.04,.95)
        for _ in range(round(gate.silence/gate.dt)+1):gate.push('pause',.001,.02)
        events=[gate.push('last',.04,.95) for _ in range(6)]
        self.assertIn('resume',events)
        self.assertIn('first',gate.frames)
        self.assertIn('last',gate.frames)

    def test_stationary_noise_without_vad_is_bounded(self):
        gate=ForegroundCapture()
        events=[gate.push('fan',.02,None) for _ in range(100)]
        self.assertTrue('ready' in events or gate.state=='idle')

    def test_final_decoder_replaces_old_work(self):
        try:import numpy as np
        except ImportError:self.skipTest('numpy unavailable')
        from jarvis_live_audio import FinalDecoder
        entered=threading.Event()
        def transcribe(_,audio,wake,*,cancel):
            if audio[0]==1:
                entered.set()
                cancel.wait(2)
                return 'old'
            return 'new'
        decoder=FinalDecoder(None,transcribe)
        try:
            first=decoder.submit([np.ones(480,dtype='float32')])
            self.assertTrue(entered.wait(2))
            second=decoder.submit([np.full(480,2,dtype='float32')])
            self.assertTrue(first.cancel.is_set())
            self.assertTrue(second.done.wait(2))
            self.assertEqual(second.text,'new')
        finally:decoder.close()


if __name__=='__main__':unittest.main()
