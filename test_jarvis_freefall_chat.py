import threading
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from jarvis_freefall import FreefallMode, planner_max_edge
from jarvis_freefall_chat import answer, route
from jarvis_ui import Hub


class FreefallChatTests(unittest.TestCase):
    def test_greetings_and_arithmetic_do_not_start_model(self):
        mode=FreefallMode('.')
        hub=Hub()
        for text, expected in [('Hey Jarvis, hello','Hey.'),('What is 2 + 2?','2 + 2 = 4')]:
            job=SimpleNamespace(text=text)
            result=mode.run(SimpleNamespace(),job,hub)
            self.assertIn(expected,result['answer'])

    def test_planner_frame_sizes_and_override(self):
        import os
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop('JARVIS_FREEFALL_MAX_EDGE', None)
            self.assertEqual(planner_max_edge('Move the mouse to the square', 16384), 512)
            self.assertEqual(planner_max_edge('Click the search field', 16384), 640)
            os.environ['JARVIS_FREEFALL_MAX_EDGE'] = '1024'
            self.assertEqual(planner_max_edge('Move the mouse', 16384), 1024)

    def test_routes_conversation_screen_and_actions(self):
        for text in ('Hey Jarvis, how are you?', 'Explain quantum computing',
                     'Tell me a joke', 'What do you think about space?',
                     'How does a model read images?', 'What is a screen?',
                     'How do I open a Python file?'):
            self.assertEqual(route(text), 'chat', text)
        for text in ("What's on my screen?", 'Can you see my screen?',
                     'Read the screen', 'Describe the current window'):
            self.assertEqual(route(text), 'screen', text)
        for text in ('Click the blue button', 'Read my file', 'Open the browser',
                     'What is on my screen and click the button', 'What is the weather today?',
                     'Explain this and open my file', 'What is in my file?',
                     'direct from my home to my work'):
            self.assertEqual(route(text), 'agent', text)
        self.assertEqual(route('What color is it?', [{'request': 'What is on my screen?'}]), 'screen')
        self.assertEqual(route('What does it say?', [{'request': 'What is on my screen?'}]), 'screen')
        self.assertEqual(route('Go ahead', [{'request': 'Click the button'}]), 'agent')

    def test_chat_streams_without_capturing_or_starting_worker(self):
        hub = Hub()
        mode = FreefallMode('.')
        job = SimpleNamespace(text='Explain gravity', history=[], cancel=threading.Event())
        api = SimpleNamespace(profile={'vision': True})
        def stream(path, payload, timeout, on_delta):
            self.assertEqual(path, '/v1/chat/completions')
            self.assertIsInstance(payload['messages'][-1]['content'], str)
            on_delta(0, .2, '', {'heartbeat': True})
            on_delta(4, 1, 'Gravity pulls things together. ', {})
            return {'choices': [{'message': {'content': 'Gravity pulls things together.'}, 'finish_reason': 'stop'}]}
        api.stream_chat = Mock(side_effect=stream)
        with patch.object(mode, '_run', side_effect=AssertionError('Screen planner started')):
            result = mode.run(api, job, hub)
        self.assertEqual(result['answer'], 'Gravity pulls things together.')
        api.stream_chat.assert_called_once()

    def test_screen_question_uses_one_image(self):
        hub = Hub()
        job = SimpleNamespace(text='What is on my screen?', history=[], cancel=threading.Event())
        capture = Mock(return_value='data:image/jpeg;base64,abc')
        def stream(path, payload, timeout, on_delta):
            content = payload['messages'][-1]['content']
            self.assertEqual(content[0]['image_url']['url'], 'data:image/jpeg;base64,abc')
            return {'choices': [{'message': {'content': 'A red square.'}, 'finish_reason': 'stop'}]}
        result = answer(SimpleNamespace(stream_chat=stream), job, hub, screen=True, edge=640, capture=capture)
        self.assertEqual(result['answer'], 'A red square.')
        capture.assert_called_once_with(640)

    def test_stream_cancels_while_waiting_for_first_token(self):
        hub = Hub()
        job = SimpleNamespace(text='Hello', history=[], cancel=threading.Event())
        def stream(path, payload, timeout, on_delta):
            job.cancel.set()
            on_delta(0, 1, '', {'heartbeat': True})
        with self.assertRaises(InterruptedError):
            answer(SimpleNamespace(stream_chat=stream), job, hub)

    def test_voice_defaults_off_and_first_sentence_is_not_repeated(self):
        hub = Hub()
        hub.freefall = FreefallMode('.')
        hub.speech = SimpleNamespace(begin=Mock(return_value=1), reply=Mock())
        hub.response_overlay = SimpleNamespace(publish=Mock())
        self.assertEqual(hub.freefall_control('Freefall on'), 'Freefall mode is on.')
        self.assertFalse(hub.speak_replies)
        self.assertEqual(hub.freefall_control('Voice on'), 'Voice output is on.')
        job = hub.submit('Explain gravity', 'native')
        hub.progress('freefall_chat_delta', {'text': 'Gravity pulls things together. Objects attract.'})
        hub.speech.reply.assert_called_once_with('Gravity pulls things together.', 1)
        hub.finish(job, {'status': 'completed', 'answer': 'Gravity pulls things together. Objects attract.'})
        self.assertEqual(hub.speech.reply.call_args.args, ('Objects attract.', 1))
        hub.freefall_control('Voice off')
        hub.freefall_control('Freefall off')
        hub.freefall_control('Freefall on')
        self.assertFalse(hub.speak_replies)


if __name__ == '__main__':
    unittest.main()
