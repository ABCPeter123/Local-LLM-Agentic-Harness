import contextlib
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import urllib.error
import urllib.request
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock,patch

from jarvis_freefall_browser import BrowserLauncher,browser_request,youtube_mood_request
from jarvis_freefall_conversation import DirectedSpeech,task_intent
from jarvis_freefall_tasks import DesktopAccess
from jarvis_freefall_model_proxy import shared_freefall_model
from jarvis_inference import SharedModelAPI
from jarvis_ui import Hub,run_engine


class FreefallTaskTests(unittest.TestCase):
    def test_youtube_mood_request_and_followup(self):
        from jarvis_freefall import FreefallMode
        raw='go on youtube and infd me a music that fits the mood'
        mode=FreefallMode(Path('.'))
        job=SimpleNamespace(text=raw,history=[])
        result=mode.run(None,job,Mock())
        self.assertEqual(result['status'],'incomplete')
        self.assertIn('What mood',result['answer'])
        self.assertIsNone(youtube_mood_request('do not open youtube and find music that fits the mood'))
        history=[{'request':"I'm feeling sad",'answer':'I hear you.'}]
        mood=youtube_mood_request(raw,history)
        self.assertEqual(mood['request']['url'],'https://www.youtube.com/results?search_query=sad+music')
        history=[{'request':raw,'answer':result['answer'],'status':'incomplete'}]
        self.assertIn('chill+music',youtube_mood_request('chill',history)['request']['url'])
        self.assertEqual(youtube_mood_request(raw,[{'request':"I'm not feeling sad"}])['status'],'incomplete')
        with patch.object(mode,'_run_single',return_value={'status':'completed_unverified','answer':'requested'}) as run:
            mode.run(None,SimpleNamespace(text='chill',history=history),Mock())
            self.assertEqual(run.call_args.args[1].text,'open youtube and search for chill music')

    def test_speech_filter_and_followups(self):
        now=[0]
        speech=DirectedSpeech(clock=lambda:now[0],window=10)
        for text in ('I was telling your brother to go to the store',
                     'Can you pick up the kids?', 'Open the door', 'What are we having for dinner?'):
            self.assertFalse(speech.accepts(text,busy=True),text)
        self.assertTrue(speech.accepts('Can you open YouTube?'))
        self.assertTrue(speech.accepts('What about that?',busy=True))
        self.assertTrue(speech.accepts('make it blue',busy=True))
        self.assertTrue(speech.accepts('stop the current task',busy=True))
        self.assertTrue(speech.accepts('Do you hear me?',addressed=True))
        now[0]=11
        self.assertFalse(speech.accepts('what about that'))
        self.assertTrue(speech.accepts('yes',approval=True))

    def test_intents(self):
        examples={
            'Stop your current action':('stop',''),
            "Stop what you're doing":('stop',''),
            'After that open GitHub':('queue','open GitHub'),
            'Add a new task for later: open YouTube':('queue','open YouTube'),
            'In parallel, open Google':('parallel','open Google'),
            'Open Google in the background':('parallel','Open Google'),
            'Instead open YouTube':('replace','open YouTube'),
            "Change what you're doing to open Google":('replace','open Google'),
            'Make it blue':('replace','Make it blue'),
            "What's the status?":('status',''),
            'Resume the queue':('resume',''),
        }
        for text,expected in examples.items():
            with self.subTest(text=text):self.assertEqual(task_intent(text),expected)

    def test_youtube_search_and_play(self):
        for phrase in (
            'Open youtube and search for lo-fi music and play one',
            'Go to YouTube, find lo-fi music then play the first result',
            'Search YouTube for lo-fi music and play one of them',
            'Play lo-fi music on YouTube',
        ):
            with self.subTest(phrase=phrase):
                request=browser_request(phrase)
                self.assertTrue(request['video'])
                self.assertEqual(request['url'],'https://www.youtube.com/results?search_query=lo-fi+music')
                opener=Mock(return_value=True)
                video='https://www.youtube.com/watch?v=abcdefghijk'
                lookup=Mock(return_value=video)
                result=BrowserLauncher(opener,lookup).run(request,threading.Event())
                lookup.assert_called_once_with(search_url=request['url'])
                opener.assert_called_once_with(video,new=2)
                self.assertEqual(result['status'],'incomplete')
                self.assertIn('could not verify playback',result['answer'])

    def test_youtube_selects_first_result_from_requested_search(self):
        request=browser_request('Open YouTube and search for lo-fi music and play one')
        opener=Mock(return_value=True)
        with patch('jarvis_freefall_browser.urllib.request.urlopen') as fetch:
            response=fetch.return_value.__enter__.return_value
            response.read.return_value=(
                b'{"videoRenderer":{"videoId":"abcdefghijk"}}'
                b'{"videoRenderer":{"videoId":"12345678901"}}')
            BrowserLauncher(opener).run(request,threading.Event())
        self.assertEqual(fetch.call_args.args[0].full_url,request['url'])
        opener.assert_called_once_with('https://www.youtube.com/watch?v=abcdefghijk',new=2)

    def test_youtube_search_only_and_failed_selection(self):
        request=browser_request('Open YouTube and search for lo-fi music')
        self.assertFalse(request['video'])
        opener=Mock(return_value=True)
        lookup=Mock(return_value=None)
        launcher=BrowserLauncher(opener,lookup)
        launcher.run(request,threading.Event())
        lookup.assert_not_called()
        result=launcher.run(browser_request('Open YouTube and find lo-fi music and play one'),threading.Event())
        self.assertEqual(result['status'],'incomplete')
        self.assertEqual(opener.call_args_list[0],opener.call_args_list[1])

    def test_youtube_request_opens_once(self):
        phrase=('Can you uh can you open a new tab in Google and uh go to my YouTube '
                'and just click on any video and just start watching it.')
        req=browser_request(phrase)
        self.assertEqual(req,{'url':'https://www.youtube.com/','video':True,'browser':'chrome'})
        opener=Mock(return_value=True)
        chrome=Mock(return_value=True)
        launcher=BrowserLauncher(opener,lambda:'https://www.youtube.com/watch?v=abcdefghijk',open_chrome=chrome)
        cancel=threading.Event()
        self.assertEqual(launcher.run(req,cancel)['status'],'incomplete')
        launcher.run(req,cancel)
        chrome.assert_called_once_with('https://www.youtube.com/watch?v=abcdefghijk')
        opener.assert_not_called()
        cancel.set()
        launcher.run({'url':'https://www.google.com/','video':False},cancel)
        self.assertEqual(chrome.call_count,1)
        self.assertEqual(opener.call_count,0)
        self.assertIsNone(browser_request('Do not open YouTube'))
        self.assertEqual(browser_request('Open https://example.com/AbC?q=Hi')['url'],
                         'https://example.com/AbC?q=Hi')

    def test_failed_video_lookup_does_not_repeat(self):
        opener=Mock(return_value=True)
        launcher=BrowserLauncher(opener,Mock(side_effect=OSError('offline')))
        req=browser_request('Open YouTube and play a video')
        self.assertEqual(launcher.run(req,threading.Event())['status'],'incomplete')
        launcher.run(req,threading.Event())
        opener.assert_called_once_with('https://www.youtube.com/',new=2)

    def test_queue_replace_stop_and_resume(self):
        hub=Hub();hub.freefall=SimpleNamespace(enabled=True)
        first=hub.submit('Build a game')
        queued=hub.submit('After that open GitHub')
        background=hub.submit('In parallel, open Google')
        self.assertTrue(background.background)
        self.assertEqual(queued.text,'open GitHub')
        self.assertFalse(queued.done.is_set())
        status=hub.submit('What is the status?')
        self.assertIn('background',status.result['answer'])
        replacement=hub.submit('Instead open YouTube')
        self.assertTrue(first.cancel.is_set())
        self.assertFalse(background.cancel.is_set())
        hub.finish(first,{'status':'completed','answer':'ignored'})
        self.assertIs(hub.current_job,replacement)
        hub.stop_task()
        self.assertTrue(replacement.cancel.is_set())
        self.assertFalse(background.cancel.is_set())
        hub.finish(replacement,{'status':'cancelled','answer':'Stopped'})
        self.assertTrue(hub.task_paused)
        self.assertIsNone(hub.current_job)
        hub.resume_task_queue()
        self.assertIs(hub.current_job,queued)
        hub.finish(queued,{'status':'completed','answer':'Done'})
        hub.finish_background(background,{'status':'completed','answer':'Done'})
        self.assertFalse(hub.busy)
        self.assertFalse(hub.background_jobs)

    def test_desktop_and_model_waits_cancel(self):
        desktop=DesktopAccess();cancel=threading.Event();stop=threading.Event()
        self.assertTrue(desktop.acquire(cancel,stop))
        cancel.set()
        self.assertFalse(desktop.acquire(cancel,stop))
        desktop.release()
        api=SharedModelAPI(SimpleNamespace())
        with api.inference(1):
            with self.assertRaises(InterruptedError):
                with api.inference(1,cancel):pass

    def test_cancel_only_selected_task(self):
        hub=Hub();hub.freefall=SimpleNamespace(enabled=True)
        first=hub.submit('Build a game')
        queued=hub.submit('After that open GitHub')
        bg=hub.submit('In parallel, open Google')
        hub.cancel_task(queued.id)
        self.assertTrue(queued.done.is_set())
        hub.cancel_task(bg.id)
        self.assertTrue(bg.cancel.is_set())
        self.assertFalse(first.cancel.is_set())
        with self.assertRaises(ValueError):hub.cancel_task('missing')

    def test_queued_task_keeps_its_chat(self):
        with tempfile.TemporaryDirectory() as tmp:
            hub=Hub();hub.freefall=SimpleNamespace(enabled=True);hub.attach_chats(Path(tmp))
            original=hub.chat_id
            first=hub.submit('Build a game')
            queued=hub.submit('After that open GitHub')
            hub.stop_task();hub.finish(first,{'status':'cancelled','answer':'Stopped.'})
            hub.change_chat()
            hub.resume_task_queue()
            self.assertEqual(queued.chat_id,original)
            self.assertNotEqual(hub.chat_id,original)

    def test_change_runs_while_older_queue_remains_paused(self):
        hub=Hub();hub.freefall=SimpleNamespace(enabled=True)
        first=hub.submit('Build a game')
        queued=hub.submit('After that open GitHub')
        hub.stop_task();hub.finish(first,{'status':'cancelled','answer':'Stopped.'})
        current=hub.submit('Build another game')
        change=hub.submit('Make it blue')
        hub.finish(current,{'status':'cancelled','answer':'Stopped.'})
        self.assertIs(hub.current_job,change)
        hub.finish(change,{'status':'completed','answer':'Done.'})
        self.assertFalse(queued.done.is_set())
        self.assertTrue(hub.task_paused)

    def test_model_proxy_streams_and_releases_shared_model(self):
        started=threading.Event();release=threading.Event();seen=[]
        class Model(BaseHTTPRequestHandler):
            def do_POST(self):
                seen.append((self.path,self.headers.get('Authorization')))
                self.rfile.read(int(self.headers['Content-Length']))
                self.send_response(200);self.send_header('Content-Type','text/event-stream')
                self.end_headers();self.wfile.write(b'data: first\n\n');self.wfile.flush()
                started.set();release.wait(3)
                self.wfile.write(b'data: [DONE]\n\n');self.wfile.flush()
            def log_message(self,*args):pass
        server=ThreadingHTTPServer(('127.0.0.1',0),Model)
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        api=SharedModelAPI(SimpleNamespace(port=server.server_port,key='upstream',profile={}))
        cancel=threading.Event();finished=threading.Event();result=[]
        try:
            with shared_freefall_model(api,cancel) as proxy:
                url=f'http://127.0.0.1:{proxy.port}/v1/chat/completions'
                with self.assertRaises(urllib.error.HTTPError):
                    urllib.request.urlopen(urllib.request.Request(url,data=b'{}'),timeout=2)
                def request():
                    req=urllib.request.Request(url,data=b'{}',headers={'Authorization':'Bearer '+proxy.key})
                    with urllib.request.urlopen(req,timeout=5) as response:result.append(response.read())
                    finished.set()
                client=threading.Thread(target=request,daemon=True);client.start()
                self.assertTrue(started.wait(3))
                self.assertFalse(api.inference_lock.acquire(blocking=False))
                release.set();self.assertTrue(finished.wait(3));client.join(1)
                self.assertIn(b'[DONE]',result[0])
                self.assertEqual(seen,[('/v1/chat/completions','Bearer upstream')])
                with api.inference(1):pass
        finally:
            release.set();server.shutdown();server.server_close();thread.join(2)

    def test_engine_runs_followups_while_foreground_is_live(self):
        entered=threading.Event();release=threading.Event();bg_entered=threading.Event()
        def run(api,job,view):
            if job.text=='Build a game':
                entered.set()
                while not release.wait(.01) and not job.cancel.is_set():pass
            else:bg_entered.set()
            return {'status':'completed','answer':job.text}
        hub=Hub();hub.freefall=SimpleNamespace(enabled=True,run=run)
        @contextlib.contextmanager
        def server(*args):yield SimpleNamespace(profile={})
        args=SimpleNamespace(port=8081)
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);prepared=(root,root,root,{},None)
            thread=threading.Thread(target=run_engine,args=(hub,args,prepared,Mock(),server,None),daemon=True)
            thread.start()
            try:
                first=hub.submit('Build a game')
                self.assertTrue(entered.wait(3))
                bg=hub.submit('In parallel, open Google')
                self.assertTrue(bg_entered.wait(3))
                self.assertTrue(bg.done.wait(3))
                follow=hub.submit('After that open GitHub')
                hub.stop_task()
                self.assertTrue(first.done.wait(3))
                self.assertFalse(follow.done.is_set())
                hub.resume_task_queue()
                self.assertTrue(follow.done.wait(3))
                self.assertEqual(follow.result['answer'],'open GitHub')
            finally:
                release.set();hub.shutdown();thread.join(6)

    def test_browser_query_cleanup_standalone_search_and_multistep_guards(self):
        # An unspecified vibe needs clarification, not a literal search.
        vibe=browser_request('can you open youtube and find me a music that fits the vibe')
        self.assertIsNone(vibe)

        # Standalone named-site searches and "open chrome and search for ...".
        reddit=browser_request('search reddit for mechanical keyboards')
        self.assertEqual(reddit['url'],'https://www.reddit.com/search/?q=mechanical+keyboards')
        wiki=browser_request('look up quantum computing on wikipedia')
        self.assertEqual(wiki['url'],'https://en.wikipedia.org/wiki/Special:Search?search=quantum+computing')
        chrome_s=browser_request('open chrome and search for python asyncio')
        self.assertEqual(chrome_s['url'],'https://www.google.com/search?q=python+asyncio')
        self.assertEqual(chrome_s['browser'],'chrome')

        # Do not hijack generic web research, workspace searches, or multi-step tails.
        for prompt in (
            'search the web for python 3.14',
            'search for RTX 5090 release date',
            'search my workspace for api_key',
            'open youtube and search for python and mute the audio',
            'open google drive and put the invoice in a folder',
            'open reddit and read the top post',
            'open amazon and buy wireless mouse',
            'open calendar and schedule a meeting',
            'how to search reddit for keyboards',
        ):
            with self.subTest(prompt=prompt):
                self.assertIsNone(browser_request(prompt))


if __name__=='__main__':unittest.main()
