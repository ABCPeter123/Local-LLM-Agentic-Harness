"""Optional offline smoke test for the installed Freefall checkout.

Run with JARVIS_TEST_FREEFALL_UPSTREAM=1 using the Freefall Python environment.
The test uses a synthetic screen and a local fake model. It never sends input.
"""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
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
    return jarvis_freefall_worker.main()


@unittest.skipUnless(os.environ.get('JARVIS_TEST_FREEFALL_UPSTREAM')=='1','Optional upstream smoke test')
class UpstreamSmokeTest(unittest.TestCase):
    def test_synthetic_screen_and_local_model(self):
        seen=[]
        class Model(BaseHTTPRequestHandler):
            def do_POST(self):
                body=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                seen.append(body)
                text='answer "The rectangle is red."\ndone "Answered."\n'
                event=json.dumps({'choices':[{'delta':{'content':text},'finish_reason':None}]})
                data=('data: '+event+'\n\ndata: [DONE]\n\n').encode()
                self.send_response(200);self.send_header('Content-Type','text/event-stream')
                self.send_header('Content-Length',str(len(data)));self.end_headers();self.wfile.write(data)
            def log_message(self,*args):pass
        server=ThreadingHTTPServer(('127.0.0.1',0),Model)
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        try:
            with tempfile.TemporaryDirectory() as tmp:
                env=os.environ.copy()
                env['JARVIS_FREEFALL_STATE']=tmp
                request={'port':server.server_port,'api_key':'test','live':False,
                         'text':'What color is the rectangle?','history':[]}
                proc=subprocess.Popen([sys.executable,'-B','-u',str(Path(__file__).resolve()),'--worker'],
                    stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,
                    text=True,encoding='utf8',env=env)
                events=[]
                def collect():
                    for line in proc.stdout:
                        if line.startswith('{'):events.append(json.loads(line))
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
                self.assertTrue(seen)
                self.assertEqual(seen[0]['model'],'local-agent')
                self.assertIn('image_url',json.dumps(seen[0]['messages']))
        finally:
            server.shutdown();server.server_close();thread.join(timeout=2)


if __name__=='__main__':
    if '--worker' in sys.argv:raise SystemExit(fixture_worker())
    unittest.main()
