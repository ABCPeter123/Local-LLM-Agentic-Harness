"""Optional offline smoke test for the installed Freefall checkout.

Run with JARVIS_TEST_FREEFALL_UPSTREAM=1 using the Freefall Python environment.
The test uses a synthetic screen and a local fake model. It never sends input.
"""
import json
from contextlib import ExitStack
from types import SimpleNamespace
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def fixture_worker():
    from PIL import Image, ImageDraw, ImageGrab
    def grab(bbox=None, all_screens=False, **kwargs):
        width,height=(bbox[2]-bbox[0],bbox[3]-bbox[1]) if bbox else (800,450)
        image=Image.new('RGB',(width,height),'white')
        ImageDraw.Draw(image).rectangle((60,60,300,300),fill='red')
        return image
    ImageGrab.grab=grab
    import jarvis_freefall_worker
    if os.environ.get('JARVIS_TEST_FREEFALL_OPEN_STUB')=='1':
        import jarvis_freefall_tools
        jarvis_freefall_tools.open_desktop_target=lambda target:('url',target)
    # The fixture has no interactive Windows desktop in headless test sessions.
    from freefall.capture import displays
    displays.cursor_position=lambda:(100.0,100.0)
    # The fixture never emits input. Keep its lock inside the test directory
    # so the test does not require write access to the user's home.
    from importlib import import_module
    acting=import_module('freefall.safety.acting')
    acting.lock_path=lambda:Path(os.environ['JARVIS_FREEFALL_STATE'])/'fixture-lock'/'acting.lock'
    return jarvis_freefall_worker.main()


@unittest.skipUnless(os.environ.get('JARVIS_TEST_FREEFALL_UPSTREAM')=='1','Optional upstream smoke test')
class UpstreamSmokeTest(unittest.TestCase):
    def test_consecutive_planner_requests_share_model_without_stale_state(self):
        from jarvis_freefall import FreefallMode
        from jarvis_inference import SharedModelAPI
        seen=[]
        class Model(BaseHTTPRequestHandler):
            def do_POST(self):
                seen.append(json.loads(self.rfile.read(int(self.headers['Content-Length']))))
                answer='First response.' if len(seen)==1 else 'Second response.'
                command='answer "'+answer+'"\ndone "'+answer+'"\n'
                event=json.dumps({'choices':[{'delta':{'content':command},'finish_reason':None}]})
                data=('data: '+event+'\n\ndata: [DONE]\n\n').encode()
                self.send_response(200);self.send_header('Content-Type','text/event-stream')
                self.send_header('Content-Length',str(len(data)));self.end_headers();self.wfile.write(data)
            def log_message(self,*args):pass
        server=ThreadingHTTPServer(('127.0.0.1',0),Model)
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        try:
            with tempfile.TemporaryDirectory() as tmp:
                def synthetic_worker(args,**kwargs):
                    return subprocess.Popen([args[0],'-B','-u',str(Path(__file__).resolve()),'--worker'],**kwargs)
                mode=FreefallMode(tmp,popen=synthetic_worker)
                mode.browser=SimpleNamespace(run=lambda *args:{'status':'completed_unverified','answer':'Opened.'})
                hub=SimpleNamespace(stop=threading.Event(),freefall=mode,progress=lambda *args:None)
                api=SharedModelAPI(SimpleNamespace(port=server.server_port,key='test',profile={'vision':True}))
                def job(ident,text,history=()):
                    return SimpleNamespace(id=ident,text=text,cancel=threading.Event(),history=history)
                self.assertEqual(mode.run(api,job('one','open chess.com'),hub)['answer'],'Opened.')
                first=mode.run(api,job('two','Play a practice game'),hub)
                second=mode.run(api,job('three','Play another practice game',
                    [{'request':'Play a practice game','answer':first['answer']}]),hub)
                self.assertEqual(first['answer'],'First response.')
                self.assertEqual(second['answer'],'Second response.')
                self.assertEqual(second['status'],'completed')
                self.assertEqual(len(seen),2)
                self.assertIn('First response.',json.dumps(seen[1]['messages']))
                with api.inference(1):pass
        finally:
            server.shutdown();server.server_close();thread.join(timeout=2)

    def test_planner_continues_past_five_turns(self):
        self.check_unlimited_planner('wait 0\n')

    def test_planner_stops_repeated_unchanged_actions(self):
        # Dry-run mode never posts the synthetic key press.
        self.check_unlimited_planner('press a\n',expect_stuck=True)

    def check_unlimited_planner(self, repeated_command,expect_stuck=False):
        seen=[]
        class Model(BaseHTTPRequestHandler):
            def do_POST(self):
                body=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                seen.append(body)
                command=repeated_command if len(seen)<=7 else 'answer "Finished."\ndone "Finished."\n'
                event=json.dumps({'choices':[{'delta':{'content':command},'finish_reason':None}]})
                data=('data: '+event+'\n\ndata: [DONE]\n\n').encode()
                self.send_response(200);self.send_header('Content-Type','text/event-stream')
                self.send_header('Content-Length',str(len(data)));self.end_headers();self.wfile.write(data)
            def log_message(self,*args):pass
        server=ThreadingHTTPServer(('127.0.0.1',0),Model)
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        try:
            with tempfile.TemporaryDirectory() as tmp:
                env={**os.environ,'JARVIS_FREEFALL_STATE':tmp}
                proc=subprocess.Popen([sys.executable,'-B','-u',str(Path(__file__).resolve()),'--worker'],
                    stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,encoding='utf8',env=env)
                events=[]
                def collect():
                    for line in proc.stdout:
                        if line.startswith('{'):events.append(json.loads(line))
                reader=threading.Thread(target=collect,daemon=True);reader.start()
                try:
                    proc.stdin.write(json.dumps({'port':server.server_port,'api_key':'test','live':False,
                        'text':'Check the synthetic screen.','history':[]})+'\n');proc.stdin.flush()
                    proc.wait(timeout=90);reader.join(timeout=3)
                finally:
                    if proc.poll() is None:proc.kill();proc.wait()
                    proc.stdin.close();proc.stdout.close()
                stderr=proc.stderr.read();proc.stderr.close()
                if expect_stuck:
                    self.assertTrue(any(e.get('kind')=='outcome' and e.get('status')=='stuck' for e in events),events)
                    self.assertLess(len(seen),8,events)
                else:
                    self.assertEqual(proc.returncode,0,(events,stderr))
                    self.assertGreaterEqual(len(seen),8,events)
                    self.assertTrue(any(e.get('kind')=='outcome' and e.get('status')=='done' for e in events),events)
                self.assertTrue(all(r['max_tokens']==-1 for r in seen))
                self.assertNotIn('of inf',json.dumps(seen[0]['messages']))
        finally:
            server.shutdown();server.server_close();thread.join(timeout=2)

    def test_synthetic_screen_and_local_model(self):
        self.check_synthetic_screen(live=False)

    def test_live_monitor_with_synthetic_screen_and_no_actions(self):
        self.check_synthetic_screen(live=True)

    def test_shared_model_proxy_with_synthetic_screen(self):
        self.check_synthetic_screen(live=False,proxy=True)

    def test_open_is_assessed_in_dry_run(self):
        self.check_synthetic_screen(live=False,blocked_open=True)

    def test_live_open_reaches_windows_adapter_without_opening_a_browser(self):
        self.check_synthetic_screen(live=True,live_open=True)

    def check_synthetic_screen(self,live,proxy=False,blocked_open=False,live_open=False):
        seen=[]
        class Model(BaseHTTPRequestHandler):
            def do_POST(self):
                body=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                seen.append(body)
                def delta(text):
                    event=json.dumps({'choices':[{'delta':{'content':text},'finish_reason':None}]})
                    return ('data: '+event+'\n\n').encode()
                if live_open and len(seen)==1:
                    first=delta('open "https://www.youtube.com"\n');rest=b'data: [DONE]\n\n'
                else:
                    first=delta('open "https://www.youtube.com"\n' if blocked_open else 'answer "The rectangle ')
                    rest=delta(('answer "The rectangle ' if blocked_open else '')+'is red."\ndone "Answered."\n')+b'data: {"choices": [], "usage": {"prompt_tokens": 20, "completion_tokens": 12}}\n\ndata: [DONE]\n\n'
                self.send_response(200);self.send_header('Content-Type','text/event-stream')
                self.send_header('Content-Length',str(len(first)+len(rest)));self.end_headers()
                self.wfile.write(first);self.wfile.flush();time.sleep(.4);self.wfile.write(rest)
            def log_message(self,*args):pass
        server=ThreadingHTTPServer(('127.0.0.1',0),Model)
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        try:
            with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
                target=SimpleNamespace(port=server.server_port,key='test')
                if proxy:
                    from jarvis_inference import SharedModelAPI
                    from jarvis_freefall_model_proxy import shared_freefall_model
                    target=stack.enter_context(shared_freefall_model(
                        SharedModelAPI(SimpleNamespace(**vars(target),profile={})),threading.Event()))
                env=os.environ.copy()
                env['JARVIS_FREEFALL_STATE']=tmp
                if live_open:env['JARVIS_TEST_FREEFALL_OPEN_STUB']='1'
                request={'port':target.port,'api_key':target.key,'live':live,
                         'text':'What color is the rectangle?','history':[]}
                proc=subprocess.Popen([sys.executable,'-B','-u',str(Path(__file__).resolve()),'--worker'],
                    stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,
                    text=True,encoding='utf8',env=env)
                events=[]
                def collect():
                    for line in proc.stdout:
                        if line.startswith('{'):
                            event=json.loads(line);events.append(event)
                            if live_open and event['kind']=='confirm':
                                proc.stdin.write(json.dumps({'kind':'confirm','id':event['id'],'approved':True})+'\n')
                                proc.stdin.flush()
                reader=threading.Thread(target=collect,daemon=True);reader.start()
                try:
                    proc.stdin.write(json.dumps(request)+'\n');proc.stdin.flush()
                    proc.wait(timeout=45);reader.join(timeout=3)
                finally:
                    if proc.poll() is None:proc.kill();proc.wait()
                    proc.stdin.close();proc.stdout.close()
                stderr=proc.stderr.read();proc.stderr.close()
                self.assertEqual(proc.returncode,0,(events,stderr))
                self.assertTrue(any(e['kind']=='reply' and 'red' in e['text'] for e in events),events)
                if blocked_open:
                    self.assertFalse(any(e['kind']=='executed' for e in events),events)
                if live_open:
                    self.assertTrue(any(e['kind']=='executed' and e['action']=='open' for e in events),events)
                self.assertTrue(any(e['kind']=='metrics' and not e['data'].get('final') for e in events),events)
                self.assertTrue(any(e['kind']=='metrics' and e['data'].get('final') and
                                    e['data']['tokens']==12 for e in events),events)
                self.assertTrue(seen)
                self.assertEqual(seen[0]['model'],'local-agent')
                self.assertIn('image_url',json.dumps(seen[0]['messages']))
        finally:
            server.shutdown();server.server_close();thread.join(timeout=2)


if __name__=='__main__':
    if '--worker' in sys.argv:raise SystemExit(fixture_worker())
    unittest.main()
