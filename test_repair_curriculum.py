import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from coding_curriculum import EVAL
from repair_curriculum import BAD, HOLDOUT, export


class Tests(unittest.TestCase):
    def test_checked_in_corpus_hashes_and_groups(self):
        root=Path(__file__).parent/'training'/'repair_v1'
        manifest=json.loads((root/'manifest.json').read_text(encoding='utf8'))
        self.assertFalse(set(manifest['train_groups']) & set(manifest['validation_groups']))
        for split in ('train','validation'):
            raw=(root/(split+'.jsonl')).read_bytes()
            self.assertEqual(hashlib.sha256(raw).hexdigest(),manifest['sha256'][split])
            rows=[json.loads(line) for line in raw.decode('utf8').splitlines()]
            self.assertEqual(len(rows),manifest[split+'_records'])
            self.assertEqual({r['group'] for r in rows},set(manifest[split+'_groups']))

    def test_export_validates_targets_and_separates_groups(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'corpus'
            manifest=export(path)
            self.assertEqual(manifest['train_records'],2*len(BAD))
            self.assertEqual(manifest['validation_records'],2*len(HOLDOUT))
            self.assertFalse(set(manifest['train_groups']) & set(manifest['validation_groups']))
            self.assertFalse({t[0] for t in EVAL} & set(manifest['train_groups']+manifest['validation_groups']))
            for split in ('train','validation'):
                raw=(path/(split+'.jsonl')).read_bytes()
                self.assertEqual(hashlib.sha256(raw).hexdigest(),manifest['sha256'][split])
                rows=[json.loads(line) for line in raw.decode().splitlines()]
                self.assertTrue(all([m['role'] for m in r['messages']]==['system','user','assistant'] for r in rows))
                for row in rows:
                    text=row['messages'][1]['content']
                    self.assertIn('Diagnostic rerun:',text)
                    self.assertEqual('Previous candidate (data)' in text,row['mode']=='repair')
            with self.assertRaises(FileExistsError):export(path)


if __name__=='__main__':unittest.main()
