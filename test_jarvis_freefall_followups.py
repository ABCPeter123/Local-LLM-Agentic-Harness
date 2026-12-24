"""Exercise browser-to-planner routing across consecutive Freefall requests."""
from pathlib import Path
import tempfile
import threading
from types import SimpleNamespace
import unittest

from jarvis_freefall import FreefallMode
from jarvis_freefall_browser import browser_request, CHESS_COMPUTER_URL
from jarvis_freefall_tools import retry_request


class ImmediateEvent(threading.Event):
    def wait(self,timeout=None):return self.is_set()


class FollowupTests(unittest.TestCase):
    def test_chess_requests(self):
        for text in ('open a chess game with a bot and play with it',
                     'open chess.com and play a game with a bot',
                     'play chess against the computer'):
            with self.subTest(text=text):
                request=browser_request(text)
                self.assertEqual(request['url'],CHESS_COMPUTER_URL)
                self.assertEqual(request['followup'],'chess_bot')
        self.assertEqual(browser_request('open chess.com')['url'],'https://www.chess.com/')
        self.assertIsNone(browser_request('do not open chess.com and play against a bot'))

    def test_second_request_reaches_planner_after_browser_open(self):
        with tempfile.TemporaryDirectory() as tmp:
            mode=FreefallMode(tmp)
            opened=[];planned=[]
            mode.browser=SimpleNamespace(run=lambda req,cancel:
                opened.append(req) or {'status':'completed_unverified','answer':'Opened.'})
            mode._run_routed=(lambda api,job,hub,pointer,route:
                planned.append((job.text,route)) or {'status':'completed','answer':'Game finished.'})
            hub=SimpleNamespace(stop=threading.Event(),freefall=mode,progress=lambda *args:None)
            def job(text):return SimpleNamespace(id=text,text=text,cancel=ImmediateEvent(),history=[])
            first=mode.run(SimpleNamespace(),job('open chess.com'),hub)
            second=mode.run(SimpleNamespace(),job('open a chess game with a bot and play with it'),hub)
            self.assertEqual(first['answer'],'Opened.')
            self.assertEqual(second['answer'],'Game finished.')
            self.assertEqual(len(opened),2)
            self.assertEqual(opened[1]['url'],CHESS_COMPUTER_URL)
            self.assertEqual(planned[0][1],'agent')
            self.assertIn('built-in computer',planned[0][0])
            self.assertTrue((Path(tmp)/'freefall'/'task-events.jsonl').is_file())

    def test_failed_open_does_not_start_planner(self):
        with tempfile.TemporaryDirectory() as tmp:
            mode=FreefallMode(tmp)
            mode.browser=SimpleNamespace(run=lambda *args:{'status':'incomplete','answer':'Browser failed.'})
            mode._run_routed=lambda *args:self.fail('Planner should not start')
            hub=SimpleNamespace(stop=threading.Event(),freefall=mode,progress=lambda *args:None)
            job=SimpleNamespace(id='second',text='play chess against the computer',cancel=ImmediateEvent(),history=[])
            self.assertEqual(mode.run(SimpleNamespace(),job,hub)['answer'],'Browser failed.')

    def test_retry_uses_failed_request(self):
        history=[{'request':'open a chess game with a bot and play with it',
                  'answer':'Freefall ended without a response.','status':'incomplete'}]
        self.assertEqual(retry_request('retry last prompt',history),history[0]['request'])
        self.assertEqual(retry_request('try again',history),history[0]['request'])
        history[0]['status']='completed'
        self.assertIsNone(retry_request('retry last prompt',history))


if __name__=='__main__':unittest.main()
