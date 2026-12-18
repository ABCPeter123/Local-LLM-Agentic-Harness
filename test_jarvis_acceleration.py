import hashlib
import json
import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from agent import Workspace
from jarvis_acceleration import GIB, MIB, disk_options, flag_supported, stage_model, tuning
from jarvis_snapshots import latest_changes, save_snapshot


class AccelerationTests(unittest.TestCase):
    def test_profiles_bound_resources(self):
        low=tuning('auto',available=GIB,cpus=2)
        high=tuning('throughput',available=32*GIB,cpus=32)
        self.assertEqual(low['settings']['--threads'],'1')
        self.assertEqual(low['settings']['--cache-ram'],'64')
        self.assertEqual(high['settings']['--threads'],'12')
        self.assertEqual(high['settings']['--cache-ram'],'4096')
        self.assertEqual(tuning('baseline')['settings'],{})
        with self.assertRaises(ValueError):tuning('unknown')

    def test_disk_flags_and_space(self):
        self.assertFalse(flag_supported('--cache-disk-max-size N','--cache-disk'))
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            flags,info=disk_options('--cache-disk-max-size N',root,root/'model.gguf','auto')
            self.assertEqual(flags,[]);self.assertFalse(info['enabled'])
            with patch('jarvis_acceleration.shutil.disk_usage') as usage:
                usage.return_value.free=100*GIB
                flags,info=disk_options('--cache-disk PATH --cache-disk-max-size N',root,root/'model.gguf','auto')
            self.assertTrue(info['enabled']);self.assertEqual(info['limit_mib'],8192)
            self.assertTrue(Path(info['path']).is_dir());self.assertIn('--cache-disk',flags)
            with patch('jarvis_acceleration.shutil.disk_usage') as usage:
                usage.return_value.free=GIB
                self.assertFalse(disk_options('--cache-disk PATH --cache-disk-max-size N',root,root/'m','auto')[1]['enabled'])

    def test_model_staging_reuses_verified_copy(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);source=root/'original.gguf';source.write_bytes(b'GGUF'+b'x'*100)
            target=stage_model(source,root/'cache')
            self.assertEqual(target.read_bytes(),source.read_bytes())
            self.assertEqual(stage_model(source,root/'cache'),target)
            self.assertTrue(source.exists())
            source.write_bytes(b'GGUF'+b'y'*101)
            self.assertNotEqual(stage_model(source,root/'cache'),target)
            with self.assertRaises(OSError):stage_model(root/'missing.gguf',root/'cache')

    def test_index_cache_reuses_and_invalidates(self):
        with tempfile.TemporaryDirectory() as d:
            base=Path(d);root=base/'project';root.mkdir()
            (root/'one.py').write_text('from two import value\n',encoding='utf8')
            (root/'two.py').write_text('value=1\n',encoding='utf8')
            ws=Workspace(root,base/'state')
            ws.index_acceleration=(tuning('auto',available=8*GIB,cpus=4),base/'cache')
            try:
                index=ws.repo_index()
                self.assertEqual(index.cache_misses,2)
                self.assertEqual(index.graph.outgoing['one.py'],{'two.py'})
                ws.index_dirty=True;index=ws.repo_index()
                self.assertEqual(index.cache_hits,2)
                (root/'one.py').write_text('value=2\n',encoding='utf8')
                ws.index_dirty=True;index=ws.repo_index()
                self.assertEqual(index.cache_misses,1)
                self.assertEqual(index.graph.outgoing.get('one.py',set()),set())
                (root/'two.py').unlink();ws.index_dirty=True;index=ws.repo_index()
                self.assertNotIn('two.py',index.docs)
            finally:ws.db.close()

    def test_snapshot_only_recorded_files(self):
        with tempfile.TemporaryDirectory() as d:
            base=Path(d);root=base/'project';root.mkdir();state=base/'state'
            (state/'tasks').mkdir(parents=True)
            (root/'a.py').write_text('x=1\n',encoding='utf8')
            (root/'other.py').write_text('secret=1\n',encoding='utf8')
            h=hashlib.sha256(b'x=1\n').hexdigest()
            (state/'tasks'/'one.json').write_text(json.dumps({'root':str(root),'changes':{
                'a.py':{'before':None,'after':h},'gone.py':{'before':'old'},'../escape':{}}}),encoding='utf8')
            info=latest_changes(root,state)
            self.assertEqual([r['path'] for r in info['files']],['a.py','gone.py'])
            with self.assertRaises(ValueError):save_snapshot(root,state,info['task'],['other.py'])
            saved=save_snapshot(root,state,info['task'],['a.py','gone.py'])
            with zipfile.ZipFile(saved['path']) as z:
                self.assertEqual(z.read('a.py'),b'x=1\n')
                self.assertNotIn('other.py',z.namelist())
                self.assertTrue(json.loads(z.read('_jarvis_snapshot.json'))['files'][1]['missing'])
            (root/'a.py').write_text('x=2\n',encoding='utf8')
            self.assertEqual(latest_changes(root,state)['files'][0]['status'],'changed since Jarvis edit')


if __name__=='__main__':unittest.main()

class LargerIndexTests(unittest.TestCase):
    def test_parallel_cold_index(self):
        with tempfile.TemporaryDirectory() as d:
            base=Path(d);root=base/'project';root.mkdir()
            for i in range(82):(root/f'm{i}.py').write_text(f'def f{i}():\n    return {i}\n',encoding='utf8')
            ws=Workspace(root,base/'state')
            ws.index_acceleration=(tuning('auto',available=8*GIB,cpus=4),base/'cache')
            try:
                index=ws.repo_index()
                self.assertEqual(len(index.docs),82)
                self.assertEqual(index.cache_misses,82)
                ws.index_dirty=True
                self.assertEqual(ws.repo_index().cache_hits,82)
            finally:ws.db.close()
