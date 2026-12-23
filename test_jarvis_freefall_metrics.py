import unittest
from types import SimpleNamespace

from jarvis_freefall_metrics import StreamSpeed


class StreamSpeedTests(unittest.TestCase):
    def test_live_samples_are_throttled_and_final_uses_usage(self):
        speed=StreamSpeed()
        self.assertIsNone(speed.chunk(10,5))
        self.assertIsNone(speed.chunk(10.1,5))
        sample=speed.chunk(10.5,5)
        self.assertEqual(sample['decode_tps'],4)
        self.assertTrue(sample['decode_estimated'])
        self.assertIsNone(speed.chunk(10.6,5))
        final=speed.finish(SimpleNamespace(first_token_at=10,done_at=11,request_start=5,
                                           output_tokens=21,input_tokens=100))
        self.assertEqual(final['decode_tps'],20)
        self.assertTrue(final['final'])
        self.assertEqual(final['prompt_n'],100)

    def test_missing_usage_and_short_responses(self):
        speed=StreamSpeed();speed.chunk(1,0)
        timing=SimpleNamespace(first_token_at=1,done_at=2,request_start=0,output_tokens=None,input_tokens=None)
        self.assertIsNone(speed.finish(timing))
        speed.chunk(1.5,0)
        self.assertEqual(speed.finish(timing)['tokens'],2)
        timing.done_at=1
        self.assertIsNone(speed.finish(timing))
