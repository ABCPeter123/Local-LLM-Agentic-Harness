"""Regression tests for streaming speech, connections and live workspace views."""
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from jarvis_audio_core import split_wake
from jarvis_connectors import builtin_readonly, definitions, scopes_for
from jarvis_mcp import validate_config, server_env
from jarvis_source_view import SourceViews
from jarvis_tools import search_links


@unittest.skipUnless(importlib.util.find_spec('numpy'), 'numpy is optional')
class LiveAudioTests(unittest.TestCase):
    def exercise(self, mode, confirmed=True):
        import numpy as np
        from jarvis_live_audio import listen_conversation
        cancel=threading.Event()
        followup=threading.Event()
        if mode=='followup':followup.set()
        frames=[np.full(480,v,dtype='float32') for v in
                ([.04]*12+[.001]*50+([.04]*12+[.001]*50 if mode=='paused' else []))]
        class Mic:
            def __init__(self,device):self.i=0
            def __enter__(self):return self
            def __exit__(self,*args):pass
            def read(self):
                if mode=='paused' and self.i==62:time.sleep(.03)
                if self.i>=len(frames):
                    if not cancel.wait(.2):cancel.set()
                    return None
                f=frames[self.i];self.i+=1;return f
        class Detector:
            def __init__(self,*args):self.count=0
            def push(self,f):
                self.count+=1
                return mode!='followup' and self.count==5
            def reset(self):pass
        class Live:
            def __init__(self,*args):pass
            def push(self,*args):pass
            def close(self):pass
        events=[];audio=[]
        def transcribe(model,data,wake):
            audio.append((len(data),wake,float(data[0])))
            if mode=='paused' and len(audio)==1:return 'hey jarvis' if confirmed else 'hello there'
            return 'hey jarvis build a site' if mode=='inline' else 'build a site'
        with patch('jarvis_wake.WakeDetector',Detector),patch('jarvis_live_audio.LiveWhisper',Live):
            listen_conversation(None,None,'Hey Jarvis',None,cancel,microphone=Mic,
                transcribe=transcribe,emit=lambda event,**data:events.append((event,data)),followup=followup)
        return events,audio

    def test_inline_keeps_start_of_speech(self):
        events,audio=self.exercise('inline')
        self.assertIn(('utterance',{'text':'build a site'}),events)
        self.assertGreater(audio[0][0],480*12)
        self.assertAlmostEqual(audio[0][2],.04,places=4)

    def test_wake_pause_command_without_reopening_mic(self):
        events,audio=self.exercise('paused')
        self.assertIn(('utterance',{'text':'build a site'}),events)
        self.assertFalse(audio[0][1])
        self.assertFalse(audio[1][1])
        self.assertIn(('wake',{'text':'Hey Jarvis'}),events)

    def test_false_wake_cannot_submit(self):
        events,_=self.exercise('paused',False)
        self.assertTrue(any(e=='wake_rejected' for e,_ in events))
        self.assertFalse(any(e=='utterance' for e,_ in events))

    def test_followup_does_not_require_wake(self):
        events,_=self.exercise('followup')
        self.assertIn(('utterance',{'text':'build a site'}),events)
        self.assertFalse(any(e=='wake_detected' for e,_ in events))

    def test_live_partial_is_throttled(self):
        import numpy as np
        from jarvis_live_audio import LiveWhisper
        seen=[];ready=threading.Event();calls=[]
        def transcribe(model,audio,wake):
            calls.append((len(audio),wake));return 'hello'
        def display(text):seen.append(text);ready.set()
        live=LiveWhisper(None,transcribe,display)
        frames=[np.ones(480,dtype='float32')*.01]*30
        try:
            live.push(frames[:10],.03)
            live.push(frames[:25],.03)
            self.assertTrue(ready.wait(3))
            live.push(frames[:30],.03)
        finally:live.close()
        self.assertEqual(seen,['hello'])
        self.assertEqual(calls,[(480*25,False)])


class IntegrationTests(unittest.TestCase):
    def test_streamable_http_session_and_pagination(self):
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        from jarvis_mcp import request
        seen=[]
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*args):pass
            def do_POST(self):
                message=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                seen.append((message,self.headers.get('Mcp-Session-Id'),self.headers.get('Authorization')))
                if 'id' not in message:
                    self.send_response(202);self.end_headers();return
                if message['method']=='initialize':result={'protocolVersion':'2025-11-25'}
                elif message['params'].get('cursor'):result={'tools':[{'name':'two'}]}
                else:result={'tools':[{'name':'one'}],'nextCursor':'next'}
                data=json.dumps({'jsonrpc':'2.0','id':message['id'],'result':result})
                self.send_response(200);self.send_header('Mcp-Session-Id','session')
                self.send_header('Content-Type','text/event-stream');self.end_headers()
                self.wfile.write(('data: '+data+'\n\n').encode())
        server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        try:
            config={'remote':{'url':'http://127.0.0.1:'+str(server.server_port)+'/mcp','bearer_env':'TEST_TOKEN'}}
            with patch.dict(os.environ,{'TEST_TOKEN':'abc'}):
                result=request(config,'remote','tools/list',{},'.',paginate=True)
            self.assertEqual([t['name'] for t in result['tools']],['one','two'])
            self.assertIsNone(seen[0][1])
            self.assertTrue(all(s[1]=='session' for s in seen[1:]))
            self.assertTrue(all(s[2]=='Bearer abc' for s in seen))
        finally:server.shutdown();server.server_close();thread.join(3)

    def test_mcp_list_schema_and_offset(self):
        from jarvis_tools import JarvisWorkspace
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/'project';root.mkdir()
            ws=JarvisWorkspace(root,Path(tmp)/'state',True,None,servers={'example':{}})
            try:
                tools=[{'name':'tool'+str(i),'description':'sample','inputSchema':{'type':'object'}}
                       for i in range(15)]
                with patch('jarvis_tools.mcp_request',return_value={'tools':tools}):
                    page=json.loads(ws.call('mcp_list',{'server':'example'}))
                    self.assertEqual(page['next_offset'],12)
                    schema=json.loads(ws.call('mcp_list',{'server':'example','tool':'tool14'}))
                    self.assertEqual(schema['inputSchema']['type'],'object')
            finally:ws.db.close()

    def test_source_view_shows_changes_and_blocks_traversal(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);p=root/'main.py';p.write_text('x=1\ny=2\n',encoding='utf8')
            view=SourceViews();view.update(root,'main.py')
            p.write_text('x=3\ny=2\n',encoding='utf8')
            result=view.update(root,'main.py')
            self.assertEqual([l['changed'] for l in result['lines']],[True,False])
            with self.assertRaises(ValueError):view.update(root,'../secret.py')

    def test_connectors_only_autoapprove_read_tools(self):
        cfg={'jarvis_builtin':True}
        self.assertTrue(builtin_readonly(cfg,'gmail_search'))
        self.assertFalse(builtin_readonly(cfg,'gmail_send'))
        self.assertFalse(builtin_readonly({},'gmail_search'))
        with patch.dict(os.environ,{},clear=True),patch('jarvis_connectors.settings',return_value={}):
            self.assertNotIn('gmail_send',[x['name'] for x in definitions('gmail')])
        self.assertGreater(len(scopes_for('gmail',True)),len(scopes_for('gmail')))

    def test_external_config_cannot_spoof_builtin(self):
        with self.assertRaises(ValueError):
            validate_config({'servers':{'x':{'command':'python','jarvis_builtin':True}}})
        with patch.dict(os.environ,{'PRIVATE_TOKEN':'secret'},clear=True):
            self.assertNotIn('PRIVATE_TOKEN',server_env({}))
            self.assertEqual(server_env({'env':{'TOKEN':'PRIVATE_TOKEN'}})['TOKEN'],'secret')

    def test_search_falls_back_to_rss(self):
        rss='<rss><channel><item><title>Example</title><link>https://example.org/</link></item></channel></rss>'
        def fetch(url):
            if 'duckduckgo' in url:raise OSError('blocked')
            return rss
        with patch('jarvis_tools.fetch',side_effect=fetch):
            results=search_links('example')
        self.assertEqual(len(results),1)
        self.assertEqual((results[0]['title'],results[0]['url'],results[0]['provider']),
                         ('Example','https://example.org/','bing'))

    def test_speech_prewarm_reuses_audio(self):
        from jarvis_speech_output import SpeechOutput
        class Speaker:
            def __init__(self):self.calls=[]
            def warm(self):pass
            def synthesize(self,text,voice):
                import base64
                self.calls.append(text)
                return base64.b64encode(b'wave').decode()
        speaker=Speaker();played=threading.Event()
        output=SpeechOutput(Path('.'),speaker,play=lambda data:played.set(),stop=lambda:None)
        self.addCleanup(output.close)
        generation=output.begin(False)
        output.prewarm('Hello world.',generation)
        deadline=time.monotonic()+3
        while time.monotonic()<deadline:
            with output.lock:
                if output.cache:break
            time.sleep(.01)
        output.reply('Hello world.',generation)
        self.assertTrue(played.wait(3))
        self.assertEqual(speaker.calls,['Hello world.'])

    def test_external_approval_cancel_and_decision(self):
        from jarvis_ui import Hub
        hub=Hub();cancel=threading.Event();result=[]
        thread=threading.Thread(target=lambda:result.append(hub.approve_external('gmail','gmail_send',{},cancel)))
        thread.start()
        deadline=time.monotonic()+3
        while not hub.approval_request and time.monotonic()<deadline:time.sleep(.01)
        self.assertIsNotNone(hub.approval_request)
        hub.decide_external(hub.approval_request['public']['id'],False)
        thread.join(3)
        self.assertEqual(result,[False])
        self.assertIsNone(hub.approval_request)


if __name__=='__main__':unittest.main()
