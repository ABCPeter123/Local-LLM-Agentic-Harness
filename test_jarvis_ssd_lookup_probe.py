import unittest
from pathlib import Path
from unittest.mock import patch

from jarvis_ssd_lookup_probe import sample, server_command


class LookupProbeTests(unittest.TestCase):
    def test_variants_use_separate_cache_files(self):
        base=['server','--spec-type','draft-mtp,ngram-mod','--spec-draft-n-max','2']
        with patch('jarvis_ssd_lookup_probe.engine.command',side_effect=lambda *a,**kw:base.copy()):
            baseline=server_command(Path('.'),'--lookup-cache-dynamic',{},'baseline',None,'key')
            seed=server_command(Path('.'),'--lookup-cache-dynamic',{},'seed',Path('seed.bin'),'key')
            warm=server_command(Path('.'),'--lookup-cache-dynamic',{},'warm',Path('warm.bin'),'key')
            self.assertEqual(baseline[2],'draft-mtp,ngram-mod')
            self.assertNotIn('--lookup-cache-dynamic',baseline)
            self.assertEqual(seed[2],'ngram-cache')
            self.assertEqual(warm[2],'draft-mtp,ngram-mod,ngram-cache')
            self.assertIn('warm.bin',warm)
            with self.assertRaises(RuntimeError):
                server_command(Path('.'),'',{},'warm',Path('warm.bin'),'key')

    def test_sample_keeps_metrics_without_content(self):
        class API:
            def request(self,*args,**kwargs):
                return {'choices':[{'message':{'content':'private output'},'finish_reason':'stop'}],
                        'timings':{'predicted_per_second':42}}
        result=sample(API(),'private prompt',128)
        self.assertEqual(result['timings']['predicted_per_second'],42)
        self.assertNotIn('private',str(result))

    def test_external_draft_uses_validated_local_model(self):
        base=['server','--spec-type','draft-mtp,ngram-mod','--spec-draft-n-max','2']
        helptext='--spec-draft-model --spec-draft-ngl --spec-draft-n-max'
        with patch('jarvis_ssd_lookup_probe.engine.command',return_value=base.copy()), \
             patch('jarvis_ssd_lookup_probe.engine.validate_model',return_value=Path('draft.gguf')):
            cmd=server_command(Path('.'),helptext,{},'baseline',None,'key',
                               draft={'model':'draft.gguf','depth':4,'layers':99})
        self.assertEqual(cmd[2],'draft-simple,ngram-mod')
        self.assertEqual(cmd[4],'4')
        self.assertIn('draft.gguf',cmd)
        self.assertIn('99',cmd)


if __name__=='__main__':
    unittest.main()
