import json
from pathlib import Path
import tempfile
import unittest

from jarvis_tuning_lab import (JSON_SCHEMAS, check_answer, configuration,
                               sample, summarize, task_prompt)


class TuningLabTests(unittest.TestCase):
    def test_exact_checks_and_configuration(self):
        expected = [{'id':'a', 'score':8}]
        self.assertTrue(check_answer('structured', json.dumps(expected), expected, 'stop')['passed'])
        self.assertFalse(check_answer('structured', '[{"id":"a","score":true}]', expected, 'stop')['passed'])
        self.assertFalse(check_answer('structured', json.dumps(expected), expected, 'length')['passed'])
        self.assertEqual(configuration(Path('.'), 'batch256', {'--threads':'8'})['config']['--batch-size'], '256')
        self.assertIsNotNone(configuration(Path('.'), 'q3', {})['model'])
        prompt, _, expected = task_prompt('context', 0, Path(__file__).parent)
        self.assertIn('MAX_CONFIGS', prompt)
        self.assertEqual(expected['json_checker'], 'json_smoke')

    def test_grammar_payload_and_local_output(self):
        class API:
            def request(self, path, payload, timeout):
                self.payload = payload
                return {'choices':[{'finish_reason':'stop','message':{'content':'[]'}}],
                        'timings':{'predicted_per_second':40}}
        api = API()
        with tempfile.TemporaryDirectory() as d:
            sample(api, 'structured', 0, Path(__file__).parent, Path(d), grammar=True)
            self.assertTrue((Path(d)/'structured.txt').is_file())
        self.assertEqual(api.payload['response_format']['json_schema']['schema'], JSON_SCHEMAS['structured'])

    def test_summary_rejects_quality_regression(self):
        rows = [{'candidate':c,'task':'merge','seconds':s,'check_seconds':0,
                 'quality':{'passed':p},'timings':{'predicted_per_second':40}}
                for c,s,p in [('base',4,True),('fast',2,False)]]
        result = summarize(rows, ['base','fast'], ['merge'], 1)
        self.assertEqual(result['fast']['geometric_request_speedup'], 2)
        self.assertFalse(result['fast']['quality_nonregression'])


if __name__ == '__main__':unittest.main()
