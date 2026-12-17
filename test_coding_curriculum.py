import json
import tempfile
import unittest
from pathlib import Path
from coding_curriculum import TRAIN, EVAL, export


class Tests(unittest.TestCase):
    def test_reference_examples(self):
        for key, task, old, new, checks in TRAIN + EVAL:
            with self.subTest(key=key):
                namespace = {}
                # Execute only fixed, human-authored reference examples, not model output.
                exec(compile(new, key, 'exec'), namespace)
                exec(compile(checks, key + '-checks', 'exec'), namespace)

    def test_each_original_fails(self):
        for key, task, old, new, checks in TRAIN + EVAL:
            with self.subTest(key=key):
                namespace = {}
                exec(compile(old, key, 'exec'), namespace)
                with self.assertRaises(Exception):
                    exec(compile(checks, key + '-checks', 'exec'), namespace)

    def test_separate_exports(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'corpus'; export(path)
            train = [json.loads(s) for s in (path/'train.jsonl').read_text(encoding='utf8').splitlines()]
            evaluation = [json.loads(s) for s in (path/'evaluation_prompts.jsonl').read_text(encoding='utf8').splitlines()]
            self.assertFalse({r['id'] for r in train} & {r['id'] for r in evaluation})
            self.assertEqual(len(train), 20); self.assertEqual(len(evaluation), 12)
            self.assertTrue(all(set(r)=={'id','task','source'} for r in evaluation))
            with self.assertRaises(FileExistsError): export(path)


if __name__ == '__main__': unittest.main()
