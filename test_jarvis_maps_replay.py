"""Replay route prompts through Freefall with a recording browser and synthetic Maps controls."""
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit

from jarvis_freefall import FreefallMode
from jarvis_freefall_browser import direct_maps_route, google_maps_request, verify_maps_route


class MapsReplay(unittest.TestCase):
    def setUp(self):
        self.agent = FreefallMode('.')
        self.agent.browser = Mock()
        self.agent.browser.run.return_value = {'status': 'completed_unverified'}
        self.hub = SimpleNamespace(stop=threading.Event())

    def replay(self, prompt, origin, destination):
        browser = self.agent.browser
        browser.reset_mock()
        job = SimpleNamespace(text=prompt, history=[], cancel=threading.Event())
        result = self.agent.run(None, job, self.hub)
        browser.run.assert_called_once()
        url = urlsplit(browser.run.call_args.args[0]['url'])
        self.assertEqual((url.hostname, url.path), ('www.google.com', '/maps/dir/'))
        expected = {'api': ['1'], 'origin': [origin], 'destination': [destination]}
        if prompt.startswith('drive '):
            expected['travelmode'] = ['driving']
        self.assertEqual(parse_qs(url.query), expected)
        self.assertEqual(result['status'], 'completed_unverified')

    @patch('jarvis_freefall_plan.semantic_route', return_value='chat')
    @patch('jarvis_freefall_browser.verify_maps_route', return_value={'status': 'completed_unverified'})
    def test_dispatch(self, verify, classify):
        self.replay('direct from home to 33 dunfield avenue in toronto',
                    'home', '33 dunfield avenue, toronto')
        self.replay('direct from home to 33 dunfield avenu toronto',
                    'home', '33 dunfield avenue toronto')
        self.replay('go to google maps and give me the direction from home to work', 'home', 'work')
        self.replay('route from 5 King St to my home', '5 King St', 'home')
        self.replay('navigate from work to Union Station', 'work', 'Union Station')
        addresses = ('45 Oakwood Avenue', '12 Birchwood Drive', '88 Elmwood Street',
                     '201 Maple Ridge Road', '9 Pinecrest Lane', '67 Cedar Court',
                     '150 Willowbrook Circle', '33 Kensington Avenue')
        for address in addresses:
            for lead in ('Direct from home', 'Hey Jarvis, take me from my home',
                         'show me directions from home', 'go to Google Maps and give me the direction from home',
                         'from home', 'home', 'drive from home'):
                prompt = f'{lead} to {address} in Toronto.'
                with self.subTest(prompt=prompt):
                    self.replay(prompt, 'home', address + ', Toronto')
        classify.assert_not_called()
        self.assertEqual(verify.call_count, 5 + len(addresses) * 7)

    @patch('jarvis_freefall_chat.answer', return_value={'status': 'completed', 'answer': 'Take the highway.'})
    @patch('jarvis_freefall_plan.semantic_route', return_value='chat')
    def test_how_do_i_get_respects_chat_classification(self, classify, chat_answer):
        job = SimpleNamespace(text='How do I get from home to work?', history=[], cancel=threading.Event())
        result = self.agent.run(None, job, self.hub)
        classify.assert_called_once()
        self.agent.browser.run.assert_not_called()
        chat_answer.assert_called_once()
        self.assertEqual(result['status'], 'completed')

    @patch('jarvis_freefall_browser.verify_maps_route', return_value={'status': 'completed_unverified'})
    @patch('jarvis_freefall_plan.semantic_route', return_value='research')
    def test_how_do_i_get_dispatches_maps_when_not_chat(self, classify, verify):
        self.replay('How do I get from home to work?', 'home', 'work')
        classify.assert_called_once()
        verify.assert_called_once()

    def test_standalone_directions_reject_second_action(self):
        for prompt in ('directions to Toronto and open Notepad',
                       'navigate to Toronto and launch Chrome',
                       'directions to Toronto and play music',
                       'directions to Toronto and mute audio',
                       'directions to Toronto from Ottawa then open Paint'):
            with self.subTest(prompt=prompt):
                self.assertIsNone(google_maps_request(prompt))
        self.assertIn('destination=Toronto', google_maps_request('directions to Toronto')['url'])

    def test_ambiguous_requests(self):
        for prompt in ('explain directions from home to work', 'do not direct from home to work',
                       'direct from home to home', 'route from my office to home',
                       'direct from home to', 'direct from home to 33', 'direct from home to work via school',
                       'send a package from home to 33 King Street', 'direct from here to home'):
            with self.subTest(prompt=prompt):
                self.assertIsNone(direct_maps_route(prompt))

    @patch('jarvis_desktop.semantic')
    def test_display_evidence(self, query):
        route = direct_maps_route('direct from home to 33 dunfield avenue in toronto')
        controls = [
            dict(type='Edit', name='Starting point', value='Home'),
            dict(type='ComboBox', name='Destination', value='33 Dunfield Ave, Toronto, ON'),
            dict(type='Text', name='16 min (4 km)')]
        cancel = Mock()
        cancel.wait.return_value = False
        for missing in (None, 0, 1, 2):
            query.return_value = dict(window='Google Maps', controls=[
                row for index, row in enumerate(controls) if index != missing])
            expected = 'completed' if missing is None else 'completed_unverified'
            self.assertEqual(verify_maps_route(route, cancel)['status'], expected)
