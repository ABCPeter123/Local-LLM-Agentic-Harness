"""Opt-in desktop smoke test. Set JARVIS_TEST_OVERLAY_WINDOW=1 on Windows."""
import json
import os
from pathlib import Path
import queue
import subprocess
import sys
import tempfile
import threading
import unittest


@unittest.skipUnless(os.name=='nt' and os.environ.get('JARVIS_TEST_OVERLAY_WINDOW')=='1',
                     'Desktop overlay smoke test is opt-in')
class OverlayWindowTest(unittest.TestCase):
    def test_normal_and_freefall_replies_are_mapped(self):
        with tempfile.TemporaryDirectory() as tmp:
            script=Path(__file__).with_name('jarvis_response_overlay.py')
            proc=subprocess.Popen([sys.executable,'-B','-u',str(script),'--window',str(Path(tmp)/'position.json')],
                stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,encoding='utf8',
                creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            rows=queue.Queue()
            def read():
                for line in proc.stdout:
                    try:rows.put(json.loads(line))
                    except ValueError:pass
            threading.Thread(target=read,daemon=True).start()
            def send(row):
                proc.stdin.write(json.dumps(row)+'\n');proc.stdin.flush()
            def receive(kind):
                while True:
                    row=rows.get(timeout=5)
                    if row['kind']==kind:return row
            try:
                receive('ready')
                send({'kind':'response','freefall':False,'text':'Normal reply'})
                send({'kind':'probe','expected':'Normal reply'})
                normal=receive('probe')
                self.assertTrue(normal['mapped'] and normal['matches'] and normal['items']>0,normal)
                self.assertTrue(normal['prompt_ready'],normal)
                self.assertFalse(normal['freefall'])
                send({'kind':'begin_reply'})
                send({'kind':'activity','stage':'Generating response','decode_tps':33.2,'estimated':True})
                send({'kind':'response','text':'Streamed reply'})
                send({'kind':'probe','expected':'Streamed reply'})
                streamed=receive('probe')
                self.assertTrue(streamed['mapped'] and streamed['matches'],streamed)
                self.assertEqual(streamed['speed'],33.2)
                send({'kind':'mode_on','freefall':True,'mic_muted':False})
                send({'kind':'response','freefall':True,'text':'Freefall reply'})
                receive('animation_finished')
                send({'kind':'probe','expected':'Freefall reply'})
                active=receive('probe')
                self.assertTrue(active['mapped'] and active['matches'] and active['freefall'],active)
            finally:
                if proc.poll() is None:
                    try:send({'kind':'close'});proc.wait(timeout=5)
                    except (OSError,subprocess.TimeoutExpired):proc.kill();proc.wait()
                error=proc.stderr.read()
                proc.stdin.close();proc.stdout.close();proc.stderr.close()
                self.assertEqual(proc.returncode,0,error)


if __name__=='__main__':unittest.main()
