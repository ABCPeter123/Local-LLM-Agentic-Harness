import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from jarvis import JarvisAgent, detect_verifier, main, session_loop, spoken
from jarvis_mcp import request, validate_config
from jarvis_tools import JarvisWorkspace, Page, public_url, tools_for
from jarvis_voice import VoiceError, WindowsVoice


class FakeAPI:
    def __init__(self, responses):
        self.responses=iter(responses);self.payloads=[]
    def request(self,path,data=None,timeout=300):
        if path!='/v1/chat/completions':raise ValueError('no template')
        self.payloads.append(data)
        return next(self.responses)


def completion(content='',calls=None):
    return {'choices':[{'finish_reason':'stop','message':{'content':content,'tool_calls':calls or []}}]}


def tool(name,args):
    return {'id':'call_1','type':'function','function':{'name':name,'arguments':json.dumps(args)}}


class Tests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.base=Path(tmp.name);self.root=self.base/'project';self.root.mkdir()
        self.state=self.base/'state';self.state.mkdir()

    def workspace(self,**kwargs):
        ws=JarvisWorkspace(self.root,self.state,True,None,**kwargs)
        self.addCleanup(ws.db.close)
        return ws

    def test_tool_gates_and_command(self):
        disabled=self.workspace()
        self.assertTrue(disabled.call('run_command',{'argv':[sys.executable,'-c','print(1)']}).startswith('ERROR'))
        ws=self.workspace(commands=True)
        out=ws.call('run_command',{'argv':[sys.executable,'-c','print(42)'],'timeout':5})
        self.assertIn('exit=0',out);self.assertIn('42',out)
        self.assertTrue(ws.call('run_command',{'argv':['x'],'cwd':'..'}).startswith('ERROR'))
        self.assertEqual(ws.epoch,1)
        self.assertNotIn('run_command',[t['function']['name'] for t in tools_for()])
        self.assertIn('run_command',[t['function']['name'] for t in tools_for(True)])

    def test_native_tool_loop_creates_file_and_finishes(self):
        ws=self.workspace(commands=True)
        api=FakeAPI([completion(calls=[tool('write_file',{'path':'hello.py','content':'print(42)\n'})]),
                     completion('Created hello.py.')])
        agent=JarvisAgent(api,ws,'Create hello.py',self.state/'task.json',10)
        with contextlib.redirect_stdout(io.StringIO()):
            result=agent.run()
        self.assertEqual(result['status'],'completed_unverified')
        self.assertEqual((self.root/'hello.py').read_text(),'print(42)\n')
        self.assertIn('run_command',[t['function']['name'] for t in agent.available_tools])
        self.assertNotIn('run_command',[t['function']['name'] for t in api.payloads[0]['tools']])
        self.assertTrue((self.state/'task.json').exists())

    def test_detection_and_read_only(self):
        self.assertIn('jarvis_verify.py',detect_verifier(self.root)[1])
        (self.root/'test_example.py').write_text('import unittest\n')
        self.assertNotIn('discover',detect_verifier(self.root))
        ws=JarvisWorkspace(self.root,self.state,False)
        self.addCleanup(ws.db.close)
        self.assertTrue(ws.call('write_file',{'path':'x.py','content':'x=1'}).startswith('ERROR'))

    def test_verifier_only_runs_for_changes(self):
        verify=[sys.executable,'-c','from pathlib import Path; assert Path("hello.py").is_file()']
        ws=JarvisWorkspace(self.root,self.state,True,verify)
        self.addCleanup(ws.db.close)
        api=FakeAPI([completion('42')])
        agent=JarvisAgent(api,ws,'What is six times seven?',self.state/'read.json',5)
        with contextlib.redirect_stdout(io.StringIO()):
            result=agent.run()
        self.assertEqual(result['status'],'completed_unverified')
        self.assertIsNone(ws.verified)
        api=FakeAPI([completion(calls=[tool('write_file',{'path':'hello.py','content':'x=1\n'})]),
                     completion('Created hello.py.')])
        agent=JarvisAgent(api,ws,'Create hello.py',self.state/'write.json',5)
        with contextlib.redirect_stdout(io.StringIO()):
            result=agent.run()
        self.assertEqual(result['status'],'verified')
        self.assertEqual(ws.verified['exit'],0)

    def test_public_web_parser_and_private_address(self):
        page=Page()
        page.feed('<script>secret</script><p>Hello</p><a class="result__a" href="/x">Title</a>')
        self.assertNotIn('secret',''.join(page.text));self.assertEqual(page.links[0]['title'],'Title')
        with patch('jarvis_tools.socket.getaddrinfo',return_value=[(None,None,None,None,('127.0.0.1',80))]):
            with self.assertRaises(ValueError):public_url('http://example.test/')
        with self.assertRaises(ValueError):public_url('file:///etc/passwd')

    def test_mcp_stdio_handshake_and_call(self):
        script=self.base/'mcp.py'
        script.write_text('''import json,sys
for line in sys.stdin:
    m=json.loads(line)
    if 'id' not in m: continue
    if m['method']=='initialize': result={'protocolVersion':'2024-11-05','capabilities':{}}
    elif m['method']=='tools/list': result={'tools':[{'name':'echo'}]}
    else: result={'content':[{'type':'text','text':m['params']['arguments']['text']}]}
    print(json.dumps({'jsonrpc':'2.0','id':m['id'],'result':result}),flush=True)
''')
        config=validate_config({'servers':{'test':{'command':sys.executable,'args':[str(script)]}}})
        self.assertEqual(request(config,'test','tools/list',{},self.root,5)['tools'][0]['name'],'echo')
        result=request(config,'test','tools/call',{'name':'echo','arguments':{'text':'hello'}},self.root,5)
        self.assertEqual(result['content'][0]['text'],'hello')
        with self.assertRaises(ValueError):validate_config({'servers':{'x':{}}})
        with self.assertRaises(ValueError):request(config,'unknown','tools/list',{},self.root,5)

    def test_voice_session_and_fallback(self):
        class Voice:
            def __init__(self):self.commands=iter(['do work','stop listening']);self.spoken=[];self.closed=False
            def listen(self):return next(self.commands)
            def say(self,text):self.spoken.append(text)
            def close(self):self.closed=True
        voice=Voice();tasks=[]
        with contextlib.redirect_stdout(io.StringIO()):
            code=session_loop(lambda t,h:tasks.append(t) or {'status':'completed_unverified','answer':'Done'},voice)
        self.assertEqual(code,0);self.assertEqual(tasks,['do work']);self.assertIn('Done',voice.spoken)
        class Broken(Voice):
            def listen(self):raise VoiceError('microphone disconnected')
        broken=Broken()
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(session_loop(lambda t,h:None,broken,read=lambda _: '/quit'),0)
        self.assertTrue(broken.closed)

    def test_single_task_exit_and_spoken(self):
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(session_loop(lambda t,h:{'status':'incomplete','answer':'Stopped'},task='work'),2)
        self.assertIn('incomplete',spoken('Stopped','incomplete'))
        fence=chr(96)*3
        self.assertNotIn('print(1)',spoken(fence+'python\nprint(1)\n'+fence,'completed_unverified'))
        self.assertEqual(spoken('anything','interrupted'),'The task was interrupted.')

    def test_cli_one_task_uses_one_server(self):
        api=FakeAPI([completion(calls=[tool('system_info',{})]),completion('Ready.')])
        starts=[]
        @contextlib.contextmanager
        def server(*args,**kwargs):
            starts.append(args)
            yield api
        with patch('jarvis.server',server),patch('jarvis.CoolingAPI',lambda raw,deadline:raw), \
                contextlib.redirect_stdout(io.StringIO()):
            code=main(['--root',str(self.base),'--workspace',str(self.root),
                       '--task','Report system information','--allow-commands','--allow-web'])
        self.assertEqual(code,0)
        self.assertEqual(len(starts),1)
        self.assertEqual(len(api.payloads),2)

    def test_voice_protocol(self):
        voice=WindowsVoice()
        voice.events.put({'event':'wake','text':'Jarvis'})
        voice.events.put({'event':'utterance','text':'hello'})
        with patch.object(voice,'_send'),contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(voice.listen(),'hello')
        voice.events.put({'event':'error','message':'no microphone'})
        with self.assertRaisesRegex(VoiceError,'no microphone'):voice._event(1)
        with self.assertRaises(ValueError):WindowsVoice(confidence=2)


if __name__=='__main__':unittest.main()
