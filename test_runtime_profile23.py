import json
from pathlib import Path
import tempfile
import unittest

from engine import EXE, MODEL
from jarvis_benchmark import candidates
from jarvis_runtime_profile import launch_settings, load_profile, save_profile, validate_configuration


class RuntimeProfileTests(unittest.TestCase):
    def test_round_trip_and_changed_model(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            for rel in (EXE,MODEL):
                p=root/rel;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(b'test')
            cfg=candidates(['auto'],depths=[4],threads=[4])[-1]
            profile=root/'profile.json'
            save_profile(profile,cfg,root)
            self.assertEqual(load_profile(profile,root),cfg)
            self.assertEqual(launch_settings(cfg)['--cache-type-k'],'q8_0')
            (root/MODEL).write_bytes(b'changed model')
            with self.assertRaisesRegex(ValueError,'changed'):load_profile(profile,root)

    def test_reject_unrecognized_flags_and_bad_values(self):
        cfg=candidates(['auto'])[0]
        for invalid in (dict(cfg,extra='--arbitrary'),dict(cfg,depth=True),dict(cfg,kv_type='bad'),
                        dict(cfg,layers=-1),dict(cfg,batch_size=0)):
            with self.assertRaises(ValueError):validate_configuration(invalid)


if __name__=='__main__':unittest.main()
