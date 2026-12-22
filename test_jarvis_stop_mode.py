import contextlib
import socket
import socketserver
import sys
import tempfile
import threading
import time
from pathlib import Path
from types import SimpleNamespace
import unittest

from jarvis_cancel import run_cancellable
from jarvis_freefall import FreefallMode, control_command, jarvis_system_prompt
from jarvis_persistence import read_active, write_active
from jarvis_stream import stream_chat
from jarvis_ui import Hub, run_engine


def args():
    return SimpleNamespace(port=8081,allow_commands=True,allow_web=False,read_only=False,
                           budget_min=1,steps=2,rounds=1)


class StopModeTests(unittest.TestCase):
    def test_stop_allows_next_prompt_without_recovery(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);state=root/'state';state.mkdir()
            hub=Hub();prepared=(root,root,state,{},None);hub.prepared=prepared
            started=threading.Event();release=threading.Event();seen=[]
            @contextlib.contextmanager
            def server(*a):yield object()
            def execute(api,workspace,state,task,history,**kw):
                seen.append(task)
                if task=='old':
                    write_active(state,task,state/'tasks'/'old.json','signature')
                    started.set();kw['cancel'].wait(3);release.wait(3)
                    return {'status':'interrupted','answer':'Checkpoint saved'}
                self.assertIsNone(read_active(state));hub.stop.set()
                return {'status':'completed','answer':'New answer'}
            old=hub.submit('old')
            worker=threading.Thread(target=run_engine,args=(hub,args(),prepared,execute,server,None))
            worker.start()
            try:
                self.assertTrue(started.wait(3));hub.stop_task()
                self.assertTrue(old.cancel.is_set())
                new=hub.submit('new')
                self.assertEqual(hub.snapshot(0)['pending_prompt'],'new')
                release.set();self.assertTrue(new.done.wait(4))
                self.assertEqual(seen,['old','new'])
                self.assertEqual(old.result['status'],'cancelled')
                self.assertEqual(new.result['answer'],'New answer')
                self.assertIsNone(hub.recovery)
            finally:
                release.set();hub.stop.set();worker.join(4)

    def test_mode_routes_exclusively_to_same_model(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);prepared=(root,root,root,{},None)
            hub=Hub();hub.prepared=prepared;model=object();seen=[]
            class Mode(FreefallMode):
                def run(self,api,job,hub):
                    seen.append(('freefall',api));return {'status':'completed','answer':'screen'}
            hub.freefall=Mode(root)
            @contextlib.contextmanager
            def server(*a):yield model
            def execute(api,*a,**kw):
                seen.append(('jarvis',api));return {'status':'completed','answer':'normal'}
            worker=threading.Thread(target=run_engine,args=(hub,args(),prepared,execute,server,None))
            worker.start()
            try:
                for text in ('normal question','Jarvis, turn on free fall mode','look at screen',
                             'Hey Jarvis, freefall off','another question'):
                    job=hub.submit(text);self.assertTrue(job.done.wait(3),text)
                self.assertEqual(seen,[('jarvis',model),('freefall',model),('jarvis',model)])
                self.assertFalse(hub.freefall.enabled)
            finally:hub.stop.set();worker.join(4)

    def test_activating_mode_cancels_normal_work(self):
        hub=Hub();hub.freefall=FreefallMode('.')
        job=hub.submit('edit a file')
        self.assertEqual(hub.freefall_control('Jarvis, turn on Freefall'),'Freefall mode is on.')
        self.assertTrue(job.cancel.is_set());self.assertTrue(hub.freefall.enabled)
        self.assertEqual(hub.voice_mode,'conversation')
        self.assertEqual(control_command('Jarvis, Freefall off'),'freefall_off')
        prompt=jarvis_system_prompt('You are Freefall, an agent.')
        self.assertIn('Your name is Jarvis',prompt)
        self.assertIn('Jarvis in Freefall mode',prompt)

    def test_new_prompt_discards_old_recovery(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);checkpoint=root/'tasks'/'old.json'
            write_active(root,'old',checkpoint,'signature','paused')
            hub=Hub();hub.prepared=(root,root,root,{},None)
            hub.recovery={**read_active(root),'can_resume':True}
            job=hub.submit('new')
            self.assertEqual(job.text,'new')
            self.assertIsNone(hub.recovery);self.assertIsNone(read_active(root))

    def test_command_process_stops(self):
        cancel=threading.Event();timer=threading.Timer(.2,cancel.set);timer.start()
        start=time.monotonic()
        try:
            with self.assertRaises(InterruptedError):
                run_cancellable([sys.executable,'-c','import time; time.sleep(15)'],cancel=cancel,
                                stdout=-3,stderr=-3,timeout=20)
            self.assertLess(time.monotonic()-start,4)
        finally:timer.cancel()

    def test_stream_cancel_disconnects_during_prefill(self):
        received=threading.Event();disconnected=threading.Event()
        class Handler(socketserver.StreamRequestHandler):
            def handle(self):
                self.rfile.readline();length=0
                while True:
                    line=self.rfile.readline()
                    if not line or line==b'\r\n':break
                    if line.lower().startswith(b'content-length:'):length=int(line.split(b':')[1])
                self.rfile.read(length);received.set()
                self.request.settimeout(3)
                try:
                    if not self.request.recv(1):disconnected.set()
                except OSError:disconnected.set()
        try:server=socketserver.TCPServer(('127.0.0.1',0),Handler)
        except OSError as exc:self.skipTest(str(exc))
        worker=threading.Thread(target=server.handle_request,daemon=True);worker.start()
        def cancel(count,elapsed,text,metrics):
            if received.is_set() and metrics.get('heartbeat'):raise RuntimeError('cancelled')
        try:
            with self.assertRaisesRegex(RuntimeError,'cancelled'):
                stream_chat(server.server_address[1],'key','/v1/chat/completions',{},on_delta=cancel)
            self.assertTrue(disconnected.wait(3))
        finally:server.server_close();worker.join(4)


if __name__=='__main__':unittest.main()
