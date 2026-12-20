"""CPU-only regression tests for bounded repository indexing."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import jarvis_fast_index as candidate
from jarvis_acceleration import tuning
from jarvis_tools import JarvisWorkspace


def generate(root, count):
    root.mkdir()
    for i in range(count):
        name = 'invoice_reconcile' if i == count // 2 else f'service_{i:04d}'
        (root / f'{name}.py').write_text(
            f'def {name}_total(amount):\n    return max(0, amount + {i})\n', encoding='utf8')


def new_workspace(root, state, cache):
    ws = JarvisWorkspace(root, state, allow_write=True)
    ws.index_acceleration = (tuning('auto'), cache)
    return ws


class InlinePool:
    def __init__(self, **kwargs):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def map(self, function, inputs, **kwargs):
        return map(function, inputs)


class IndexThresholdTests(unittest.TestCase):
    def test_threshold_requires_workers_count_and_bytes(self):
        large = [(str(i), 'x' * 1311) for i in range(800)]
        self.assertFalse(candidate.should_parallelize(large, {'cpu_workers': 1}))
        self.assertFalse(candidate.should_parallelize(large[:799], {'cpu_workers': 4}))
        self.assertFalse(candidate.should_parallelize([(str(i), 'x' * 1310) for i in range(800)], {'cpu_workers': 4}))
        self.assertTrue(candidate.should_parallelize(large, {'cpu_workers': 4}))

    def test_small_batch_avoids_pool_and_preserves_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root = base / 'project'
            generate(root, 12)
            ws = new_workspace(root, base / 'state', base / 'cache')
            try:
                with patch.object(candidate, 'ProcessPoolExecutor', side_effect=AssertionError('Unexpected process pool')):
                    idx = ws.repo_index()
                    self.assertEqual((idx.cache_hits, idx.cache_misses), (0, 12))
                    ws.index_dirty = True
                    idx = ws.repo_index()
                    self.assertEqual((idx.cache_hits, idx.cache_misses), (12, 0))
                    self.assertEqual(idx.rank('invoice_reconcile')[0][1], 'invoice_reconcile.py')
                    target = root / 'invoice_reconcile.py'
                    with target.open('a', encoding='utf8') as out:
                        out.write('\ndef extra_unique_probe():\n    return 123\n')
                    ws.index_dirty = True
                    idx = ws.repo_index()
                    self.assertEqual((idx.cache_hits, idx.cache_misses), (11, 1))
                    self.assertEqual(idx.rank('extra_unique_probe')[0][1], target.name)
            finally:
                ws.db.close()

    def test_parallel_and_fallback_match_serial_documents(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root = base / 'project'
            generate(root, 12)
            snapshots = []
            for mode in ('serial', 'parallel', 'fallback'):
                ws = new_workspace(root, base / ('state-' + mode), base / ('cache-' + mode))
                try:
                    with patch.object(candidate, 'should_parallelize', return_value=mode != 'serial'), \
                         patch.object(candidate, 'ProcessPoolExecutor',
                                      side_effect=OSError('Unavailable') if mode == 'fallback' else None,
                                      return_value=InlinePool()):
                        idx = ws.repo_index()
                        snapshots.append((idx.docs, idx.rank('invoice_reconcile'), idx.graph.edge_count))
                finally:
                    ws.db.close()
            self.assertEqual(snapshots[0], snapshots[1])
            self.assertEqual(snapshots[0], snapshots[2])


if __name__ == '__main__':
    unittest.main(verbosity=2)
