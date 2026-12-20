"""Offline tests for task-local research limits and tool integration."""

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from jarvis_research_guard import ResearchGuard, canonical_url, query_tokens, similar_query


def evidence(query='q', url='https://example.com/article'):
    return json.dumps({'query': query, 'results': [{'url': url, 'title': 'Source'}],
                       'failed_providers': []})


class ResearchGuardTests(unittest.TestCase):
    def test_normalizes_without_collapsing_distinct_topics(self):
        def same(a, b):
            return similar_query(query_tokens(a), query_tokens(b))
        self.assertTrue(same('LLM model optimization techniques faster inference quantization KV-cache 2026',
                             '"LLM inference optimization" 2026 quantization KV-cache'))
        self.assertFalse(same('LLM inference optimization quantization KV cache 2026',
                              'LLM inference optimization pruning KV cache 2026'))
        self.assertFalse(same('LLM inference optimization quantization KV cache 2026',
                              'LLM inference optimization quantization KV cache 2027'))
        self.assertFalse(same('LLM inference optimization with quantization',
                              'LLM inference optimization without quantization'))
        self.assertFalse(same('convert model alpha to beta using python',
                              'convert model beta to alpha using python'))

    def test_search_reuses_evidence_then_requests_synthesis(self):
        guard = ResearchGuard()
        calls = []
        q = 'LLM inference optimization quantization KV cache 2026'
        first = guard.execute('web_search', q, lambda: calls.append(1) or evidence(q))
        self.assertEqual(json.loads(first)['query'], q)
        for _ in range(3):
            reused = guard.execute('web_search', q.upper(), lambda: self.fail('network repeated'))
            self.assertEqual(json.loads(reused)['reused_from'], q)
        stopped = guard.execute('web_search', q, lambda: self.fail('network repeated'))
        self.assertIn('Use the evidence', stopped)
        self.assertTrue(guard.exhausted)
        self.assertEqual(guard.blocked, 1)
        self.assertEqual(calls, [1])

    def test_fetch_cache_preserves_semantic_query_parameters(self):
        guard = ResearchGuard()
        first = 'https://EXAMPLE.com:443/News?id=2&utm_source=x#section'
        same = 'https://example.com/News?id=2'
        other = 'https://example.com/News?id=3'
        self.assertEqual(canonical_url(first), same)
        self.assertEqual(guard.execute('web_fetch', first, lambda: 'page two'), 'page two')
        self.assertIn('page two', guard.execute('web_fetch', same, lambda: self.fail('refetched')))
        self.assertEqual(guard.execute('web_fetch', other, lambda: 'page three'), 'page three')
        with self.assertRaises(ValueError):
            canonical_url('https://user@example.com/')

    def test_failure_retries_without_caching_error(self):
        guard = ResearchGuard()
        def fail():
            raise TimeoutError('network')
        with self.assertRaises(TimeoutError):
            guard.execute('web_fetch', 'https://example.com/', fail)
        self.assertEqual(guard.execute('web_fetch', 'https://example.com/', lambda: 'success'), 'success')
        def no_results():
            return json.dumps({'results': [], 'failed_providers': ['provider']})
        guard.execute('web_search', 'first topic', no_results)
        guard.execute('web_search', 'first topic', lambda: evidence())
        self.assertEqual(guard.counts, {'web_search': 2, 'web_fetch': 2})

    def test_limits_survive_non_web_work(self):
        guard = ResearchGuard(searches=2, fetches=2, total=3, consecutive=2)
        guard.execute('web_search', 'topic alpha', lambda: evidence(url='https://example.com/a'))
        guard.execute('web_search', 'topic beta', lambda: evidence(url='https://example.com/b'))
        self.assertIn('consecutive', guard.execute('web_fetch', 'https://example.com/c', lambda: self.fail()))
        guard.non_web()
        guard.execute('web_fetch', 'https://example.com/c', lambda: 'page')
        guard.non_web()
        self.assertIn('budget', guard.execute('web_fetch', 'https://example.com/d', lambda: self.fail()))
        self.assertEqual(sum(guard.counts.values()), 3)

    def test_different_queries_with_same_results_stop(self):
        guard = ResearchGuard(stale_limit=2)
        for q in ('topic alpha', 'topic beta', 'topic gamma'):
            guard.execute('web_search', q, lambda: evidence())
        stopped = guard.execute('web_search', 'topic delta', lambda: self.fail())
        self.assertIn('no new evidence', stopped)
        self.assertEqual(guard.execute('web_fetch', 'https://example.com/article',
                                       lambda: 'New source content'), 'New source content')
        self.assertEqual(guard.stale, 0)

    def test_tool_wrapper_uses_guard_and_resets_on_non_web_work(self):
        from jarvis_tools import JarvisWorkspace
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'project'
            root.mkdir()
            ws = JarvisWorkspace(root, Path(tmp) / 'state', web=True)
            try:
                with patch('jarvis_web_search.search', return_value=json.loads(evidence())) as search:
                    ws._call('web_search', {'query': 'topic alpha'})
                    ws._call('web_search', {'query': 'TOPIC ALPHA'})
                    self.assertEqual(search.call_count, 1)
                ws._call('calculate', {'expression': '1+1'})
                self.assertEqual(ws.research_guard.consecutive, 0)
                with patch('jarvis_tools.fetch', return_value='<p>Source page</p>') as fetch:
                    self.assertIn('Source page', ws._call('web_fetch', {'url': 'https://example.com/'}))
                    ws._call('web_fetch', {'url': 'https://example.com/#fragment'})
                    self.assertEqual(fetch.call_count, 1)
            finally:
                ws.db.close()


if __name__ == '__main__':
    unittest.main()
