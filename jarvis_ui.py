"""Loopback browser interface and voice controller for Jarvis."""
import hmac
import json
import queue
import secrets
import threading
import time
import webbrowser
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from jarvis_voice import VoiceError, WindowsVoice
from jarvis_neural_voice import make_voice,NeuralSpeaker
from jarvis_voice_assets import installed

ASSETS=Path(__file__).resolve().parent
FILES={'/':('jarvis_ui.html','text/html; charset=utf-8'),
       '/app.js':('jarvis_ui.js','text/javascript; charset=utf-8'),
       '/app.css':('jarvis_ui.css','text/css; charset=utf-8')}


class Job:
    def __init__(self,text,source):
        self.text=text;self.source=source;self.done=threading.Event();self.result={}


class Hub:
    def __init__(self):
        self.lock=threading.RLock();self.events=deque(maxlen=500);self.seq=0
        self.jobs=queue.Queue();self.stop=threading.Event()
        self.engine='loading';self.voice='off';self.busy=False;self.speak_replies=True
        self.stage='Idle';self.level=0;self.started=None;self.wake='Hey Jarvis';self.backend=''
        self.neural=False
        self.voice_mode='wake'
        self.token=secrets.token_urlsafe(32)
    def event(self,kind,data=None):
        with self.lock:
            self.seq+=1
            self.events.append({'id':self.seq,'kind':kind,'data':data or {},'time':time.time()})
    def state(self,**changes):
        with self.lock:
            for key,value in changes.items():setattr(self,key,value)
            self.event('state',{'engine':self.engine,'voice':self.voice,'busy':self.busy})
    def snapshot(self,after):
        with self.lock:
            return {'engine':self.engine,'voice':self.voice,'busy':self.busy,'speak_replies':self.speak_replies,'last_id':self.seq,
                    'stage':self.stage,'level':self.level,'started':self.started,'wake':self.wake,'backend':self.backend,
                    'neural':self.neural,
                    'voice_mode':self.voice_mode,
                    'events':[e for e in self.events if e['id']>after]}
    def submit(self,text,source='text'):
        if not isinstance(text,str) or not text.strip() or len(text)>12000:
            raise ValueError('Enter a request of up to 12000 characters.')
        text=text.strip()
        with self.lock:
            if self.engine=='error':raise ValueError('Model unavailable. Check the terminal and restart Jarvis.')
            if self.busy:raise ValueError('Jarvis is working on another request.')
            job=Job(text,source);self.busy=True;self.started=time.time();self.stage='Request received'
            self.event('user',{'text':text,'source':source})
            self.state();self.jobs.put(job)
            return job
    def finish(self,job,result):
        with self.lock:
            job.result=result
            self.event('answer',{'text':str(result.get('answer','')),'status':result.get('status','incomplete'),
                                 'source':job.source,'checkpoint':result.get('checkpoint','')})
            self.busy=False;self.stage='Idle';self.level=0;self.state();job.done.set()

    def progress(self,kind,data):
        with self.lock:
            if kind=='phase':self.stage=data.get('name','Working')
            elif kind=='tool_start':self.stage='Running '+str(data.get('name','tool'))
            elif kind=='model_start':self.stage='Model reasoning'
            elif kind=='verify_start':self.stage='Verifying changes'
            self.event(kind,data)

    def audio_level(self,level):
        with self.lock:self.level=max(0,min(1,float(level)))


class NativeVoice:
    def __init__(self,hub,args,factory=None):
        self.hub=hub;self.args=args
        self.factory=factory or (lambda *values:make_voice(args.root,*values))
        self.lock=threading.Lock();self.cancel=None;self.voice=None
    def mode(self,enabled,once=False):
        with self.lock:
            if self.cancel:self.cancel.set()
            previous=self.voice;self.voice=None
            cancel=threading.Event() if enabled else None
            self.cancel=cancel
            self.hub.voice_mode='push' if enabled and once else 'wake'
            self.hub.audio_level(0)
            self.hub.state(voice='starting' if enabled else 'off')
        if previous:
            try:previous.close()
            except (OSError,ValueError):pass
        if cancel:
            threading.Thread(target=self._run,args=(cancel,once),daemon=True).start()
    def _state(self,cancel,state):
        with self.lock:
            if self.cancel is cancel and not cancel.is_set():self.hub.state(voice=state)
    def _run(self,cancel,once=False):
        voice=None
        try:
            a=self.args
            voice=self.factory(a.wake_word,a.culture,a.voice_name,a.confidence)
            with self.lock:
                if cancel.is_set():return
                self.voice=voice
            info=voice.start()
            if cancel.is_set():return
            self.hub.state(backend=info.get('voice','Windows speech'))
            if once:
                self._state(cancel,'hearing');voice.say('Speak now.')
            else:
                self.hub.event('notice',{'text':'Voice ready. Say '+a.wake_word+'.'})
                self._state(cancel,'listening')
            def on_event(event):
                if event.get('event')=='level':self.hub.audio_level(event.get('level',0))
                if event.get('event')=='wake':
                    self.hub.event('wake',{'text':event.get('text','')})
                    self._state(cancel,'hearing')
                if event.get('event')=='retry':
                    self.hub.event('notice',{'text':event.get('message','Listening again.')})
            while not cancel.is_set() and not self.hub.stop.is_set():
                command=(voice.listen_once(on_event=on_event) if once else voice.listen(on_event=on_event))
                if cancel.is_set():break
                if not command:
                    if once:self._state(cancel,'off');break
                    self._state(cancel,'listening');continue
                if command.lower().strip(' .!?') in ('stop listening','quit','exit','goodbye'):
                    voice.say('Voice listening stopped.')
                    self._state(cancel,'off');break
                try:job=self.hub.submit(command,'native')
                except ValueError as exc:
                    voice.say(str(exc));self._state(cancel,'listening');continue
                voice.say('I heard you. Working on it.')
                self._state(cancel,'working')
                while not job.done.wait(.2):
                    if cancel.is_set() or self.hub.stop.is_set():return
                if cancel.is_set():return
                from jarvis import spoken
                if self.hub.speak_replies:
                    voice.say(spoken(job.result.get('answer',''),job.result.get('status','incomplete')))
                if once:self._state(cancel,'off');break
                self._state(cancel,'listening')
        except (VoiceError,OSError,ValueError) as exc:
            if not cancel.is_set():
                self.hub.event('notice',{'text':'Voice unavailable: '+str(exc)+
                    '. Use Talk in your browser or check the voice installation.'})
                self._state(cancel,'error')
                if self.args.voice_required:
                    print('Required voice failed:',exc,flush=True)
                    self.hub.stop.set()
        finally:
            if voice:
                try:voice.close()
                except (OSError,ValueError):pass
            with self.lock:
                if self.voice is voice:self.voice=None


class LocalServer(ThreadingHTTPServer):
    daemon_threads=True
    allow_reuse_address=True


def handler_for(hub,voice,speaker=None):
    class Handler(BaseHTTPRequestHandler):
        server_version='JarvisLocal/1'
        def log_message(self,*args):pass
        def valid_host(self):
            port=self.server.server_address[1]
            return self.headers.get('Host','') in (f'127.0.0.1:{port}',f'localhost:{port}')
        def send(self,status,body,content_type='application/json; charset=utf-8'):
            if not isinstance(body,bytes):body=json.dumps(body,ensure_ascii=False).encode('utf8')
            self.send_response(status)
            self.send_header('Content-Type',content_type)
            self.send_header('Content-Length',str(len(body)))
            self.send_header('Cache-Control','no-store')
            self.send_header('X-Content-Type-Options','nosniff')
            self.send_header('X-Frame-Options','DENY')
            self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; media-src 'self' data:; frame-ancestors 'none'; base-uri 'none'")
            self.send_header('Permissions-Policy','microphone=(self)')
            self.end_headers()
            try:self.wfile.write(body)
            except (BrokenPipeError,ConnectionResetError):pass
        def authorized(self):
            origin=self.headers.get('Origin')
            expected='http://'+self.headers.get('Host','')
            return (self.valid_host() and (not origin or origin==expected)
                    and hmac.compare_digest(self.headers.get('X-Jarvis-Token',''),hub.token))
        def do_GET(self):
            if not self.valid_host():return self.send(403,{'error':'Invalid host'})
            url=urlsplit(self.path)
            if url.path in FILES:
                filename,ctype=FILES[url.path]
                content=(ASSETS/filename).read_bytes()
                if url.path=='/':content=content.replace(b'__JARVIS_TOKEN__',hub.token.encode('ascii'))
                return self.send(200,content,ctype)
            if not self.authorized():return self.send(403,{'error':'Forbidden'})
            if url.path=='/api/events':
                try:after=max(0,int(parse_qs(url.query).get('after',['0'])[0]))
                except ValueError:return self.send(400,{'error':'Invalid cursor'})
                return self.send(200,hub.snapshot(after))
            return self.send(404,{'error':'Not found'})
        def do_POST(self):
            if not self.authorized():return self.send(403,{'error':'Forbidden'})
            try:
                length=int(self.headers.get('Content-Length','0'))
                if not 0<length<=50000:raise ValueError('Invalid request size')
                data=json.loads(self.rfile.read(length))
                if not isinstance(data,dict):raise ValueError('Invalid request')
                if self.path=='/api/task':
                    # The browser cannot claim to be the native voice controller.
                    source='browser' if data.get('source')=='browser' else 'text'
                    hub.submit(data.get('text'),source)
                    return self.send(202,{'ok':True})
                if self.path=='/api/voice':
                    if type(data.get('enabled')) is not bool:raise ValueError('Invalid voice mode')
                    voice.mode(data['enabled'])
                    return self.send(200,{'ok':True})
                if self.path=='/api/talk':
                    if not hub.neural:return self.send(503,{'error':'Neural voice is not installed'})
                    if type(data.get('enabled')) is not bool:raise ValueError('Invalid talk mode')
                    if data['enabled'] and hub.busy:raise ValueError('Jarvis is working on another request.')
                    voice.mode(data['enabled'],once=True)
                    return self.send(200,{'ok':True})
                if self.path=='/api/speech':
                    if type(data.get('enabled')) is not bool:raise ValueError('Invalid speech mode')
                    with hub.lock:hub.speak_replies=data['enabled']
                    return self.send(200,{'ok':True})
                if self.path=='/api/speech-audio':
                    if not speaker:return self.send(503,{'error':'Neural voice is not installed'})
                    return self.send(200,{'audio':speaker.synthesize(data.get('text'))})
                return self.send(404,{'error':'Not found'})
            except (ValueError,UnicodeError) as exc:return self.send(400,{'error':str(exc)})
            except (VoiceError,OSError) as exc:return self.send(503,{'error':str(exc)})
    return Handler


def run_engine(hub,args,prepared,execute,server_factory,spoken):
    workspace,root,state,servers,verify=prepared
    history=[]
    try:
        with server_factory(root,args.port) as api:
            hub.state(engine='ready')
            while not hub.stop.is_set():
                try:job=hub.jobs.get(timeout=.25)
                except queue.Empty:continue
                try:
                    result=execute(api,workspace,state,job.text,history,commands=args.allow_commands,
                        web=args.allow_web,servers=servers,read_only=args.read_only,verify=verify,
                        budget=args.budget_min*60,steps=args.steps,rounds=args.rounds,on_event=hub.progress)
                except Exception as exc:
                    result={'status':'incomplete','answer':'Task failed: '+str(exc)}
                hub.finish(job,result)
                history.append({'request':job.text[:600],'status':result.get('status'),
                                'answer':str(result.get('answer',''))[:900]})
                history=history[-3:]
    except Exception as exc:
        hub.event('notice',{'text':'Model failed to start or stopped: '+str(exc)})
        hub.state(engine='error')
        while not hub.jobs.empty():
            try:hub.finish(hub.jobs.get_nowait(),{'status':'incomplete','answer':'Model unavailable.'})
            except queue.Empty:break


def serve(args,prepare,execute,server_factory,spoken):
    prepared=prepare(args)
    hub=Hub();hub.wake=args.wake_word;voice=NativeVoice(hub,args)
    assets=Path(args.root).resolve()/'jarvis-voice'
    hub.neural=installed(assets);speaker=NeuralSpeaker(assets) if hub.neural else None
    http=LocalServer(('127.0.0.1',args.ui_port),handler_for(hub,voice,speaker))
    thread=threading.Thread(target=http.serve_forever,daemon=True);thread.start()
    url='http://127.0.0.1:'+str(http.server_address[1])+'/'
    print('Jarvis browser UI:',url,flush=True)
    print('Workspace:',prepared[0],flush=True)
    print('Press Ctrl+C to stop.',flush=True)
    try:
        if not args.no_open:
            try:webbrowser.open(url)
            except Exception:pass
        if not args.no_voice:voice.mode(True)
        run_engine(hub,args,prepared,execute,server_factory,spoken)
        # Keep the error visible until the user stops the process.
        while not hub.stop.wait(1):pass
    finally:
        hub.stop.set();voice.mode(False)
        if speaker:speaker.close()
        http.shutdown();http.server_close();thread.join(timeout=2)
    return 2 if args.voice_required and hub.voice=='error' else 0
