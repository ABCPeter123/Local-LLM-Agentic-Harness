import base64
import io
import contextlib
import json
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from agent import Agent, Workspace, digest
from jarvis_monitor import git_info
from jarvis import execute_task
from jarvis_persistence import (TaskAPI,TaskCancelled,TaskRetry,clear_active,journal,
    permissions,read_active,supervise,write_active)
from jarvis_speech_output import SpeechOutput,speech_chunks
from jarvis_tools import JarvisWorkspace
from jarvis_ui import Hub,load_recovery
from jarvis_workspace_picker import directories
from jarvis_voice_v2 import ACKS,VOICE_NAMES


def until(fn,seconds=3):
    end=time.monotonic()+seconds
    while time.monotonic()<end:
        if fn():return
        time.sleep(.01)
    raise AssertionError('Timed out')


class Tests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup)
        self.base=Path(temp.name);self.root=self.base/'project';self.root.mkdir()
        self.state=self.base/'state';self.state.mkdir();(self.state/'tasks').mkdir()

    def test_pending_write_recovered_without_replay(self):
        ws=Workspace(self.root,self.state,True)
        self.addCleanup(ws.db.close)
        path=self.root/'a.py';path.write_text('x=2')
        agent=Agent(None,ws,'Update project',self.state/'tasks'/'a.json',adaptive=False)
        agent.pending={'tool':'edit_file','args':{'path':'a.py','old':'x=1','new':'x=2'}}
        agent.save()
        restored=Agent(None,ws,'Update project',agent.checkpoint,adaptive=False)
        with self.assertRaises(RuntimeError):restored.restore()
        restored.restore(recover_pending=True)
        self.assertIsNone(restored.pending)
        self.assertEqual(path.read_text(),'x=2')
        self.assertEqual(ws.changed['a.py']['after'],digest(b'x=2'))
        self.assertIn('not replayed',restored.receipts[-1])
        self.assertIn('Inspect',restored.groups[-1][0]['content'])

    def test_journal_resume_and_permissions(self):
        args=SimpleNamespace(allow_commands=True,allow_web=False,read_only=False)
        prepared=(self.root,self.base,self.state,{},None)
        sig=permissions(self.root,None,{},True,False,False)
        checkpoint=self.state/'tasks'/'a.json'
        write_active(self.state,'Fix project',checkpoint,sig)
        hub=Hub();load_recovery(hub,prepared,args,auto=True)
        job=hub.jobs.get_nowait()
        self.assertEqual(job.checkpoint,str(checkpoint));self.assertTrue(hub.busy)
        hub.stop_task();self.assertTrue(job.cancel.is_set())
        write_active(self.state,'Fix project',checkpoint,sig,'paused','Stopped')
        other=Hub();args.allow_commands=False
        load_recovery(other,prepared,args,auto=True)
        self.assertFalse(other.recovery['can_resume']);self.assertFalse(other.busy)
        clear_active(self.state,checkpoint);self.assertFalse(journal(self.state).exists())

    def test_supervisor_continues_and_stops(self):
        ws=SimpleNamespace(snapshot=lambda:{},plan_completed=0,allow_write=True)
        answers=iter([{'status':'completed_unverified','answer':'I will fix the project'},
                      {'status':'verified','answer':'Done'}])
        def run():
            result=next(answers)
            if result['status']=='verified':ws.changed={'a.py':{}}
            return result
        agent=SimpleNamespace(ws=ws,task='Fix project',receipts=[],turn=0,groups=[],
                              run=run,save=lambda:None)
        # The first response contains no requested changes, so it must continue.
        ws.changed={}
        result=supervise(agent,SimpleNamespace(),steps=3,budget=5,cancel=threading.Event())
        self.assertEqual(result['status'],'verified')
        cancel=threading.Event();cancel.set()
        agent.checkpoint=self.state/'tasks'/'a.json'
        result=supervise(agent,SimpleNamespace(),steps=3,budget=5,cancel=cancel)
        self.assertEqual(result['status'],'interrupted')

    def test_network_failure_requests_reconnect(self):
        ws=SimpleNamespace(snapshot=lambda:{},plan_completed=0,allow_write=False)
        agent=SimpleNamespace(ws=ws,task='Inspect project',receipts=[],turn=0,groups=[],
            checkpoint=self.state/'tasks'/'a.json',last_error='URLError',save=lambda:None,
            run=lambda:{'status':'interrupted','answer':'Connection refused'})
        with self.assertRaises(TaskRetry):
            supervise(agent,SimpleNamespace(),steps=3,budget=5,cancel=threading.Event())
        cancel=threading.Event();cancel.set()
        api=TaskAPI(None,time.monotonic()+5,cancel)
        with self.assertRaises(TaskCancelled):api.request('/v1/chat/completions')

    def test_interrupted_task_resumes_from_checkpoint(self):
        def completion(text='',calls=None):
            return {'choices':[{'finish_reason':'stop','message':{'content':text,'tool_calls':calls or []}}]}
        call={'id':'a','type':'function','function':{'name':'write_file',
              'arguments':json.dumps({'path':'a.py','content':'x=1\n'})}}
        class API:
            def __init__(self,rows):self.rows=iter(rows)
            def request(self,path,data=None,timeout=300):
                if path!='/v1/chat/completions':raise ValueError('No tokenizer')
                row=next(self.rows)
                if isinstance(row,Exception):raise row
                return row
        options=dict(commands=False,web=False,servers={},read_only=False,verify=None,
                     budget=30,steps=5,rounds=1)
        with patch('jarvis.CoolingAPI',lambda raw,deadline:raw),contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaises(TaskRetry) as retry:
                execute_task(API([completion(calls=[call]),ConnectionResetError('offline')]),
                             self.root,self.state,'Create project file',[],**options)
            self.assertEqual((self.root/'a.py').read_text(),'x=1\n')
            self.assertEqual(read_active(self.state)['status'],'running')
            result=execute_task(API([completion('Created a.py.')]),self.root,self.state,
                                'Create project file',[],resume_checkpoint=retry.exception.checkpoint,**options)
        self.assertEqual(result['status'],'completed_unverified')
        self.assertIsNone(read_active(self.state))

    def test_missing_file_has_recovery_hint(self):
        (self.root/'search_engine.py').write_text('def search(): pass')
        ws=JarvisWorkspace(self.root,self.state,True)
        self.addCleanup(ws.db.close)
        result=ws.call('read_file',{'path':'search.py'})
        self.assertIn('does not exist',result);self.assertIn('search or locate',result)

    def test_directory_picker_and_git_parents(self):
        (self.root/'sub').mkdir();(self.root/'a.py').write_text('x=1')
        self.assertEqual(directories(str(self.root))['children'][0]['name'],'sub')
        with self.assertRaises(ValueError):directories('relative')
        def git(*args):
            subprocess.run(['git','-C',str(self.root),*args],check=True,capture_output=True)
        git('init');git('config','user.name','Test');git('config','user.email','test@example.invalid')
        git('add','a.py');git('commit','-m','first')
        (self.root/'a.py').write_text('x=2');git('commit','-am','second')
        info=git_info(self.root)
        self.assertTrue(info['available']);self.assertEqual(len(info['commits']),2)
        self.assertEqual(info['commits'][0]['parents'],[info['commits'][1]['hash']])

    def test_cached_ack_does_not_wait_for_stale_synthesis(self):
        root=self.base/'enhanced'/'acks'
        for voice in VOICE_NAMES:
            folder=root/voice;folder.mkdir(parents=True)
            for i in range(len(ACKS)):(folder/f'{i:02}.wav').write_bytes(b'ack')
            (folder/'sample.wav').write_bytes(b'sample')
        entered=threading.Event();release=threading.Event();played=[]
        class Speaker:
            def warm(self):pass
            def synthesize(self,text,voice):
                entered.set();release.wait(3);return base64.b64encode(b'reply').decode()
        output=SpeechOutput(self.base,Speaker(),play=played.append,stop=lambda:None)
        self.addCleanup(output.close);self.addCleanup(release.set)
        gen=output.begin();until(lambda:len(played)==1)
        output.reply('A reply.',gen);self.assertTrue(entered.wait(2))
        output.begin();until(lambda:len(played)==2)
        release.set();time.sleep(.05)
        self.assertEqual(played,[b'ack',b'ack'])
        self.assertEqual(base64.b64decode(output.sample('af_heart')),b'sample')
        with self.assertRaises(ValueError):output.set_voice('unknown')

    def test_chunks_are_bounded_and_omit_code(self):
        chunks=speech_chunks('Hello. ```python\nprint(1)\n``` '+('word '*100))
        self.assertTrue(chunks);self.assertTrue(all(len(c)<=160 for c in chunks))
        self.assertNotIn('print(1)',' '.join(chunks))


if __name__=='__main__':unittest.main()
