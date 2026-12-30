import base64, io, struct, unittest, wave
import jarvis_phone as jp

def _wav(rate=24000, n=2400):
    b = io.BytesIO()
    with wave.open(b, 'wb') as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate)
        w.writeframes(struct.pack('<%dh' % n, *[int(8000 * ((i % 40) / 20 - 1)) for i in range(n)]))
    return b.getvalue()

class FakeSpeaker:
    def synthesize(self, text): return base64.b64encode(_wav()).decode()

class PhoneSpeechTests(unittest.TestCase):
    def test_tts_to_mulaw_8k(self):
        out = jp.wav_bytes_to_mulaw_8k(_wav())
        self.assertEqual(len(out), 800)
        s = jp.PhoneSpeech('x', speaker=FakeSpeaker())
        self.assertEqual(len(s.synthesize_samples('Hi there. Ok.')), 1600)

    def test_endpointing(self):
        s = jp.PhoneSpeech('x')
        got = []
        s._run_stt = lambda samples: got.append(len(samples)) or 'hello'
        loud, quiet = [0.2] * 1600, [0.0] * 1600
        res = [s.transcribe_samples(loud) for _ in range(5)]
        self.assertEqual(res, [''] * 5)
        res = [s.transcribe_samples(quiet) for _ in range(10)]
        self.assertIn('hello', res); self.assertEqual(len(got), 1)

    def test_start_services_starts_server(self):
        import os
        mgr = jp.CallManager()
        old = jp.get_phone_status_info
        jp.get_phone_status_info = lambda: {'configured': True}
        try:
            srv = jp.start_phone_services(mgr, env={'JARVIS_PHONE_WEBHOOK_PORT': '0'})
            self.assertIsNotNone(srv); self.assertGreater(srv.server_port, 0)
        finally:
            mgr.stop_webhook_server(); jp.get_phone_status_info = old

if __name__ == '__main__': unittest.main()

