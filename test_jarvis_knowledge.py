"""Unit tests for the JARVIS operational knowledge base, playbooks, and instant utilities."""
import json
import unittest

from jarvis_desktop_cycle import compact_view, compact_windows
from jarvis_freefall_browser import browser_request
from jarvis_freefall_tools import app_request
from jarvis_knowledge import (
    KNOWN_URLS,
    chat_knowledge_hint,
    known_site_url,
    quick_utility,
    relevant_site_hints,
    retrieve_playbooks,
    site_search_url,
)


class JarvisKnowledgeTests(unittest.TestCase):
    def test_known_urls_and_site_search(self):
        self.assertEqual(known_site_url('Google Maps'), 'https://www.google.com/maps/')
        self.assertEqual(known_site_url('www.YouTube.com'), 'https://www.youtube.com/')
        self.assertEqual(known_site_url('spotify'), 'https://open.spotify.com/')
        self.assertEqual(known_site_url('nonexistent-site-xyz'), '')
        self.assertEqual(
            site_search_url('youtube', 'lo-fi beats'),
            'https://www.youtube.com/results?search_query=lo-fi+beats',
        )
        self.assertEqual(
            site_search_url('wikipedia', 'Alan Turing'),
            'https://en.wikipedia.org/wiki/Special:Search?search=Alan+Turing',
        )
        self.assertGreaterEqual(len(KNOWN_URLS), 50)

    def test_recipe_selection_and_budget(self):
        from jarvis_recipes import RECIPES
        for phrases, guide in RECIPES:
            for phrase in phrases.split('|'):
                with self.subTest(phrase=phrase):
                    result = retrieve_playbooks(phrase, freefall=True)
                    self.assertIn(guide, result)
                    self.assertLessEqual(len(result), 900)

    def test_playbook_retrieval_is_selective_and_bounded(self):
        maps_pb = retrieve_playbooks('Get google maps directions to 33 Dunfield Ave', freefall=True, desktop=True)
        self.assertIn('Maps/directions:', maps_pb)
        self.assertIn('https://www.google.com/maps/', maps_pb)
        self.assertLessEqual(len(maps_pb), 1100)

        code_pb = retrieve_playbooks('Fix the failing Python unittest module', coding=True)
        self.assertIn('Coding:', code_pb)
        self.assertNotIn('Maps/directions:', code_pb)

        hint = chat_knowledge_hint('What is the shortcut to reopen a closed tab?')
        self.assertTrue(hint)
        self.assertLessEqual(len(hint), 360)

        self.assertEqual(retrieve_playbooks('hello'), '')
        self.assertTrue(relevant_site_hints('Open spotify and gmail'))

    def test_quick_utility_answers_everyday_queries(self):
        self.assertEqual(quick_utility('What is 20% off $100?')['answer'], '20% off $100 saves $20 (final $80).')
        self.assertEqual(quick_utility('15% tip on $40')['answer'], '15% tip on $40 is $6 (total $46).')
        self.assertEqual(quick_utility('25% of 80')['answer'], '25% of 80 = 20')
        self.assertEqual(quick_utility('convert 0 c to f')['answer'], '0 C = 32 F')
        self.assertEqual(quick_utility('100 c to f')['answer'], '100 C = 212 F')
        self.assertEqual(quick_utility('10 km to miles')['status'], 'verified')
        self.assertIn('Ctrl+Shift+T', quick_utility('What is the shortcut to reopen a closed tab?')['answer'])
        self.assertIn('Win+Shift+S', quick_utility('keyboard shortcut for screenshot')['answer'])
        self.assertIn('https://github.com/', quick_utility('What is the URL for GitHub?')['answer'])
        self.assertEqual(quick_utility('what time is it')['status'], 'verified')
        self.assertEqual(quick_utility("what is today's date")['status'], 'verified')
        self.assertIsNone(quick_utility('Open my file and explain the weather'))

    def test_browser_and_settings_shortcuts(self):
        req = browser_request('open youtube and search jazz music')
        self.assertEqual(req['url'], 'https://www.youtube.com/results?search_query=jazz+music')
        self.assertEqual(browser_request('open spotify')['url'], 'https://open.spotify.com/')
        self.assertEqual(app_request('open wifi settings'), 'wifi settings')
        self.assertEqual(app_request('open sound settings'), 'sound settings')

    def test_compact_windows_and_view_trim_tokens(self):
        raw_win = json.dumps({'foreground_handle': 123, 'windows': [{'handle': 123, 'title': 'A' * 120}]})
        compact = json.loads(compact_windows(raw_win))
        self.assertEqual(compact['fg'], 123)
        self.assertEqual(len(compact['windows'][0][1]), 90)
        view = {'window': 'Test', 'scope': 'content', 'target_handle': 1,
                'controls': [{'name': 'B' * 120, 'type': 'Button', 'x': 10, 'y': 20, 'enabled': True}]}
        cv = json.loads(compact_view(view))
        self.assertEqual(len(cv['controls'][0][0]), 80)


if __name__ == '__main__':
    unittest.main()
