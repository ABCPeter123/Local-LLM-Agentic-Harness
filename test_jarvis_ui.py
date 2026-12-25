import contextlib
import json
import threading
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from types import SimpleNamespace

from jarvis_ui import Hub, LocalServer, NativeVoice, handler_for, run_engine


def wait_for(test,timeout=3):
    end=time.monotonic()+timeout
    while time.monotonic()<end:
        if test():return
        time.sleep(.01)
    raise AssertionError('Timed out')


class Tests(unittest.TestCase):
    def test_http_interface_and_auth(self):
        hub=Hub();modes=[]
        def mode(enabled,once=False):
            modes.append((enabled,once));hub.state(voice='listening' if enabled else 'off')
        voice=SimpleNamespace(mode=mode)
        speaker=SimpleNamespace(synthesize=lambda text:'YWJj' if text=='hello' else '')
        server=LocalServer(('127.0.0.1',0),handler_for(hub,voice,speaker))
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        self.addCleanup(server.server_close);self.addCleanup(server.shutdown)
        base='http://127.0.0.1:'+str(server.server_address[1])
        def req(path,data=None,headers=None):
            return urllib.request.urlopen(urllib.request.Request(base+path,
                data=json.dumps(data).encode() if data is not None else None,headers=headers or {}),timeout=3)
        with req('/') as r:
            page=r.read().decode()
            self.assertIn(hub.token,page);self.assertIn('/app.js',page)
            from jarvis_version import VERSION
            self.assertIn('J.A.R.V.I.S. V'+VERSION,page)
            self.assertIn('/favicon.svg',page)
            self.assertIn("frame-ancestors 'none'",r.headers['Content-Security-Policy'])
        with req('/favicon.svg') as r:self.assertIn(b'<svg',r.read())
        with req('/app.js') as r:
            app=r.read();self.assertIn(b'Toggle current chat',app);self.assertIn(b'Developer console',app)
        with req('/app.css') as r:
            css=r.read();self.assertIn(b'.orb-workspace',css);self.assertIn(b'.dev-panel',css)
        with self.assertRaises(urllib.error.HTTPError) as exc:req('/api/events')
        self.assertEqual(exc.exception.code,403)
        headers={'X-Jarvis-Token':hub.token,'Origin':base}
        with self.assertRaises(urllib.error.HTTPError) as exc:
            req('/api/task',{'text':'hello'},{**headers,'Origin':'https://evil.example'})
        self.assertEqual(exc.exception.code,403)
        with self.assertRaises(urllib.error.HTTPError) as exc:
            req('/',headers={'Host':'evil.example'})
        self.assertEqual(exc.exception.code,403)
        with req('/api/voice',{'enabled':True},headers) as r:self.assertTrue(json.load(r)['ok'])
        hub.neural=True
        with req('/api/talk',{'enabled':True},headers) as r:self.assertTrue(json.load(r)['ok'])
        self.assertEqual(modes[-1],(True,True))
        with req('/api/speech-audio',{'text':'hello'},headers) as r:self.assertEqual(json.load(r)['audio'],'YWJj')
        with req('/api/speech',{'enabled':False},headers) as r:self.assertTrue(json.load(r)['ok'])
        with req('/api/task',{'text':'hello','source':'browser'},headers) as r:self.assertEqual(r.status,202)
        with self.assertRaises(urllib.error.HTTPError) as exc:req('/api/task',{'text':'again'},headers)
        self.assertEqual(exc.exception.code,400)
        with req('/api/events?after=0',headers=headers) as r:state=json.load(r)
        self.assertTrue(state['busy']);self.assertEqual(state['voice'],'listening')
        self.assertFalse(state['speak_replies'])
        hub.event('tool_start',{'name':'desktop_action','target':'Browser','arguments':{'private':'hidden'}})
        with req('/api/dev/logs?after=0',headers=headers) as r:dev=json.load(r)
        self.assertEqual(dev['settings']['progress_updates'],'brief')
        row=next(e for e in dev['items'] if e['kind']=='tool_start')
        self.assertEqual(row['data']['target'],'Browser')
        self.assertNotIn('arguments',row['data'])
        with req('/api/progress-updates',{'mode':'detailed'},headers) as r:self.assertEqual(json.load(r)['mode'],'detailed')
        with self.assertRaises(urllib.error.HTTPError) as exc:req('/api/progress-updates',{'mode':'chatty'},headers)
        self.assertEqual(exc.exception.code,400)
        with req('/api/events?after=0',headers=headers) as r:self.assertEqual(json.load(r)['progress_updates'],'detailed')
        job=hub.jobs.get_nowait();self.assertEqual(job.source,'browser')
        hub.finish(job,{'status':'verified','answer':'Done'})
        self.assertTrue(job.done.is_set());self.assertFalse(hub.busy)

    def test_native_submits_without_delayed_speech(self):
        hub=Hub();spoken=[];stop=threading.Event()
        class Voice:
            def __init__(self,*args):self.count=0
            def start(self):return {}
            def listen(self,on_event=None):
                self.count+=1
                if self.count==1:
                    on_event({'event':'wake','text':'Jarvis'})
                    return 'hello'
                stop.wait(3)
                return ''
            def say(self,text):spoken.append(text)
            def close(self):stop.set()
        args=SimpleNamespace(wake_word='Jarvis',culture='',voice_name='',confidence=.55,voice_required=False)
        voice=NativeVoice(hub,args,Voice);voice.mode(True)
        self.addCleanup(voice.mode,False)
        wait_for(lambda:hub.busy)
        self.assertEqual(spoken,[])
        job=hub.jobs.get_nowait()
        self.assertEqual(job.text,'hello')
        self.assertTrue(any(e['kind']=='wake' for e in hub.snapshot(0)['events']))
        hub.finish(job,{'status':'verified','answer':'Done'})
        wait_for(lambda:hub.voice=='listening')
        self.assertEqual(spoken,[])
        self.assertFalse(hub.speak_replies)

    def test_engine_runs_queued_task_and_publishes_tools(self):
        hub=Hub()
        args=SimpleNamespace(port=8081,allow_commands=True,allow_web=True,read_only=False,
                             budget_min=1,steps=5,rounds=1)
        @contextlib.contextmanager
        def server(*args):yield object()
        def execute(api,workspace,state,task,history,**kwargs):
            kwargs['on_event']('tool_start',{'name':'read_file'})
            return {'status':'verified','answer':task.upper()}
        job=hub.submit('hello')
        thread=threading.Thread(target=run_engine,args=(hub,args,('w','r','s',{},None),execute,server,None))
        thread.start()
        self.addCleanup(thread.join,3);self.addCleanup(hub.stop.set)
        self.assertTrue(job.done.wait(3));self.assertEqual(job.result['answer'],'HELLO')
        self.assertTrue(any(e['kind']=='tool_start' for e in hub.snapshot(0)['events']))

    def test_progress_and_audio_meter(self):
        hub=Hub();job=hub.submit('work')
        hub.progress('model_start',{'turn':1})
        self.assertEqual(hub.snapshot(0)['stage'],'Processing prompt')
        hub.progress('tool_start',{'name':'read_file','target':'agent.py'})
        self.assertEqual(hub.snapshot(0)['stage'],'Reading agent.py')
        hub.audio_level(.4);self.assertEqual(hub.snapshot(0)['level'],.4)
        hub.finish(job,{'status':'verified','answer':'Done'})
        self.assertEqual(hub.snapshot(0)['stage'],'Idle')

    def test_developer_progress_settings_persist(self):
        with tempfile.TemporaryDirectory() as tmp:
            hub=Hub();hub.load_preferences(tmp);hub.set_progress_updates('detailed')
            other=Hub();other.load_preferences(tmp)
            self.assertEqual(other.snapshot(0)['progress_updates'],'detailed')
            with self.assertRaises(ValueError):hub.set_progress_updates('spam')

    def test_spoken_progress_updates_are_brief_and_rate_limited(self):
        hub=Hub();spoken=[]
        hub.speech=SimpleNamespace(begin=lambda _ack:7,reply=lambda text,generation:spoken.append((text,generation)))
        hub.speak_replies=True
        job=hub.submit('research this',source='native')
        job.progress_started=time.monotonic()-10
        hub.progress('tool_start',{'name':'web_search'})
        self.assertEqual(spoken,[('I’m checking the web sources now.',7)])
        job.last_progress_spoken-=20
        hub.progress('tool_start',{'name':'verify'})
        self.assertEqual(len(spoken),2)
        job.last_progress_spoken-=20
        hub.progress('tool_start',{'name':'web_search'})
        self.assertEqual(len(spoken),2)

    def test_browser_voice_progress_uses_the_browser_audio_fallback(self):
        hub=Hub();hub.speak_replies=True
        job=hub.submit('research this',source='browser')
        job.progress_started=time.monotonic()-10
        hub.progress('tool_start',{'name':'web_search'})
        update=next(e for e in hub.snapshot(0)['events'] if e['kind']=='progress_update')
        self.assertEqual(update['data']['text'],'I’m checking the web sources now.')

    def test_model_start_failure_is_visible(self):
        hub=Hub()
        @contextlib.contextmanager
        def broken(*args):
            raise RuntimeError('missing model')
            yield
        args=SimpleNamespace(port=8081)
        job=hub.submit('hello')
        run_engine(hub,args,('w','r','s',{},None),None,broken,None)
        self.assertEqual(hub.engine,'error');self.assertTrue(job.done.is_set())
        self.assertTrue(any('missing model' in e['data'].get('text','') for e in hub.snapshot(0)['events']))


if __name__=='__main__':unittest.main()
