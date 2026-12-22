import io
import contextlib
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import socket
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import engine
from jarvis_freefall import FreefallMode, control_command
from jarvis_speech_gate import FastForegroundCapture
from jarvis_ui import Hub
from jarvis_instance import InstanceLock


class Overlay:
    def __init__(self):self.responses=[];self.confirmations=[];self.cleared=[]
    def publish(self,text):self.responses.append(text)
    def confirm(self,request):self.confirmations.append(request)
    def clear_confirm(self,ident):self.cleared.append(ident)


class FreefallTests(unittest.TestCase):
    def test_instance_lock_and_port_selection(self):
        with tempfile.TemporaryDirectory() as tmp:
            with InstanceLock(tmp) as first:
                self.assertTrue(first)
                with InstanceLock(tmp) as second:self.assertFalse(second)
            with InstanceLock(tmp) as again:self.assertTrue(again)
        with socket.socket() as occupied:
            occupied.bind(('127.0.0.1',0))
            port=occupied.getsockname()[1]
            self.assertNotEqual(engine.available_port(port),port)

    def test_vision_retries_with_fewer_layers(self):
        attempts=[]
        @contextlib.contextmanager
        def factory(root,port,**options):
            attempts.append(options['layers'])
            if options['layers']:raise engine.ContextMemoryError('allocation failed')
            yield 'ready'
        with patch.object(engine,'vision_gpu_layers',return_value=4):
            with engine.context_server(Path('.'),context_size='8192',factory=factory,
                                       vision=True,layers=22) as api:
                self.assertEqual(api,'ready')
        self.assertEqual(attempts,[4,2,0])

    def test_shared_server_uses_local_vision_assets(self):
        class Process:
            def __init__(self):self.stopped=False
            def poll(self):return 0 if self.stopped else None
            def terminate(self):self.stopped=True
            def wait(self,timeout=None):return 0
        class Guard:
            reason=''
            def __init__(self,*args):pass
            def __enter__(self):return self
            def __exit__(self,*args):pass
        class Api:
            def __init__(self,port,key):self.port=port;self.key=key
            def ready(self,proc):pass
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            for name in (engine.EXE,engine.VISION_MODEL,engine.VISION_PROJECTOR):
                path=root/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(b'GGUF')
            helptext=' '.join([*engine.BASE,'--api-key','--mmproj','--no-mmproj-offload',
                               '--reasoning-budget','--spec-type'])
            with patch.dict(os.environ,{'JARVIS_DATA_DIR':tmp}), \
                 patch.object(engine.u,'inspect',return_value=helptext), \
                 patch.object(engine.u,'device_for',return_value='CUDA0'), \
                 patch.object(engine.u,'gpu',return_value={'vram_mib':500}), \
                 patch.object(engine.u,'ThermalGuard',Guard),patch.object(engine.u,'API',Api), \
                 patch.object(engine.subprocess,'Popen',return_value=Process()) as spawn, \
                 patch.object(engine,'ensure_port'):
                with engine.server(root,vision=True,depth=0,layers=22,thermal='manual') as api:
                    self.assertTrue(api.profile['vision'])
                command=spawn.call_args.args[0]
                self.assertEqual(Path(command[command.index('-m')+1]),root/engine.VISION_MODEL)
                self.assertEqual(Path(command[command.index('--mmproj')+1]),root/engine.VISION_PROJECTOR)
                self.assertEqual(command[command.index('--reasoning-budget')+1],'0')

    def test_controls_are_exact_and_mode_persists(self):
        mode=FreefallMode('.')
        self.assertEqual(control_command('Hey Jarvis, turn on Freefall mode!'),'freefall_on')
        self.assertEqual(control_command('Turn on free fall mode'),'freefall_on')
        self.assertEqual(control_command('Turn on freeful mode'),'freefall_on')
        self.assertIsNone(control_command('Explain freeful mode'))
        self.assertIsNone(control_command('Explain how to turn on Freefall'))
        self.assertEqual(mode.control('Freefall on'),'Freefall mode is on.')
        self.assertTrue(mode.enabled)
        self.assertEqual(mode.control('Freefall off'),'Freefall mode is off.')
        self.assertFalse(mode.enabled)

    def test_voice_toggle_and_response_only(self):
        hub=Hub();hub.freefall=FreefallMode('.')
        hub.response_overlay=Overlay()
        speech=SimpleNamespace(begin=lambda ack:1,reply=lambda *args:None)
        hub.speech=speech
        self.assertEqual(hub.freefall_control('Turn your voice on'),'Voice output is on.')
        self.assertTrue(hub.speak_replies)
        self.assertEqual(hub.freefall_control('Voice off'),'Voice output is off.')
        hub.live_transcript('private spoken words')
        self.assertEqual(hub.transcript,'')
        job=hub.submit('private spoken words','native')
        self.assertFalse(any(e['kind']=='user' for e in hub.events))
        hub.finish(job,{'status':'completed','answer':'The answer.'})
        self.assertEqual(hub.response_overlay.responses,['The answer.'])

    def test_fast_endpoint_retains_tail_and_resumes(self):
        gate=FastForegroundCapture()
        self.assertIsNone(gate.push('quiet',0,0))
        gate.push('voice1',.01,.8)
        self.assertEqual(gate.push('voice2',.01,.8),'start')
        gate.push('voice3',.01,.8)
        gate.push('voice4',.01,.8)
        self.assertIn('quiet',gate.frames)
        transitions=[gate.push('silence',0,0) for _ in range(17)]
        self.assertIn('end',transitions)
        gate.push('tail',.01,.8)
        self.assertEqual(gate.push('tail',.01,.8),'resume')
        transitions=[gate.push('silence',0,0) for _ in range(25)]
        self.assertIn('ready',transitions)

    def test_worker_protocol_and_conversation_history(self):
        class Proc:
            def __init__(self):
                rows=[{'kind':'reply','text':'First answer'}, {'kind':'confirm','id':'x','text':'Click'},
                      {'kind':'outcome','status':'asked'},{'kind':'finished','code':0}]
                self.stdout=io.StringIO(''.join(json.dumps(r)+'\n' for r in rows))
                self.stdin=io.StringIO();self.sent='';self.done=False
            def poll(self):return 0 if self.done else None
            def wait(self,timeout=None):self.sent=self.stdin.getvalue();self.done=True;return 0
        with tempfile.TemporaryDirectory() as tmp:
            checkout=Path(tmp)/'checkout';(checkout/'src'/'freefall').mkdir(parents=True)
            env={'JARVIS_FREEFALL_PYTHON':sys.executable,'JARVIS_FREEFALL_CHECKOUT':str(checkout)}
            processes=[]
            def spawn(*args,**kwargs):
                proc=Proc();processes.append(proc);return proc
            mode=FreefallMode(tmp,popen=spawn);mode.control('freefall on')
            overlay=Overlay();approvals=[]
            hub=SimpleNamespace(stop=threading.Event(),response_overlay=overlay,
                approve_external=lambda *a,**kw:approvals.append(a) or True)
            api=SimpleNamespace(port=8081,key='local-key')
            job=SimpleNamespace(text='First question',chat_id='chat',cancel=threading.Event(),
                                history=[{'request':'Earlier JARVIS question','answer':'Earlier answer'}])
            with patch.dict(os.environ,env):
                result=mode.run(api,job,hub)
                job.text='Follow up'
                job.history.append({'request':'First question','answer':'First answer'})
                mode.run(api,job,hub)
            self.assertEqual(result,{'status':'completed','answer':'First answer'})
            first=[json.loads(s) for s in processes[0].sent.splitlines()]
            second=[json.loads(s) for s in processes[1].sent.splitlines()]
            self.assertTrue(first[0]['live'])
            self.assertEqual(first[0]['history'][0]['content'],'Earlier JARVIS question')
            self.assertEqual(first[1],{'kind':'confirm','id':'x','approved':True})
            self.assertEqual(second[0]['history'][-2]['content'],'First question')
            self.assertEqual(len(approvals),2)
            self.assertEqual(overlay.responses,['First answer','First answer'])


if __name__=='__main__':unittest.main()
