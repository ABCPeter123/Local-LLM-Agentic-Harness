import json
import tempfile
import unittest
from pathlib import Path
from inspect_repair import inspect, offline_diagnose


class Tests(unittest.TestCase):
    def test_offline_diagnosis_requires_authorization(self):
        with self.assertRaises(ValueError):offline_diagnose('missing.json')

    def test_recheck_saved_candidate(self):
        from coding_assessment import suite_id
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);(root/'responses').mkdir()
            (root/'responses'/'interval-1.txt').write_text('def merge(ranges): return sorted(ranges)',encoding='utf8')
            report=root/'result.json'
            report.write_text(json.dumps({'suite_sha256':suite_id(),'rows':[
                {'id':'interval','status':'failed','attempts':[{'attempt':1,'status':'failed'}]}]}))
            result=offline_diagnose(report,authorized=True)
            self.assertEqual(result[0]['status'],'failed')
            self.assertIn('failures',result[0]['feedback'])

    def test_reads_existing_report_and_responses(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);(root/'responses').mkdir()
            (root/'responses'/'one-1.txt').write_text('def f(): return 1',encoding='utf8')
            report=root/'result.json'
            report.write_text(json.dumps({'rows':[
                {'id':'one','status':'failed','attempts':[{'attempt':1,'status':'failed','diagnostic':'bad'}]},
                {'id':'two','status':'unattempted','attempts':[]}]}),encoding='utf8')
            rows=inspect(report,['one'])
            self.assertEqual(len(rows),1)
            self.assertEqual(rows[0]['attempts'][0]['response'],'def f(): return 1')
            self.assertEqual(rows[0]['attempts'][0]['diagnostic'],'bad')
            with self.assertRaises(ValueError):inspect(report,['missing'])
            report.write_text(json.dumps({'rows':[{'id':'../outside','attempts':[]}]}))
            with self.assertRaises(ValueError):inspect(report)


if __name__=='__main__':unittest.main()
