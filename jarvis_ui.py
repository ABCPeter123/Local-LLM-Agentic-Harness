"""Loopback browser interface and voice controller for Jarvis."""
import hmac
import copy
import mimetypes
import json
import queue
import secrets
import threading
import time
import webbrowser
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit, unquote, quote
from agent import SKIP, SECRET, reserved_path
from jarvis_version import VERSION

from jarvis_voice import VoiceError, WindowsVoice
from jarvis_neural_voice import make_voice,NeuralSpeaker
from jarvis_voice_assets import installed
from jarvis_monitor import ResourceMonitor, file_view, git_detail
from jarvis_voice_v2 import enhanced, VOICE_NAMES, DEFAULT_VOICE
from jarvis_speech_output import SpeechOutput
from jarvis_workspace_picker import directories
from jarvis_snapshots import latest_changes,save_snapshot
from jarvis_style import plain_response
from jarvis_persistence import (TaskRetry,permissions,read_active,write_active,clear_active)

ASSETS=Path(__file__).resolve().parent
FILES={'/':('jarvis_ui.html','text/html; charset=utf-8'),
       '/app.js':('jarvis_react.js','text/javascript; charset=utf-8'),
       '/app.css':('jarvis_react.css','text/css; charset=utf-8')}
MILESTONES={'edit_file','write_file','verify','send_email','set_plan','delegate_research'}


class Job:
    def __init__(self,text,source):
        self.text=text;self.source=source;self.done=threading.Event();self.cancel=threading.Event()
        self.result={};self.speech_generation=None;self.checkpoint=None


class Hub:
    def __init__(self):
        self.lock=threading.RLock();self.events=deque(maxlen=500);self.seq=0
        self.jobs=queue.Queue();self.stop=threading.Event()
        self.engine='loading';self.voice='off';self.busy=False;self.speak_replies=False
        self.ack_enabled=True;self.speech=None;self.prepared=None;self.switch_workspace=None
        self.current_job=None;self.recovery=None;self.capability_options=None
        self.stage='Idle';self.level=0;self.started=None;self.wake='Hey Jarvis';self.backend=''
        from jarvis_source_view import SourceViews
        self.source_views=SourceViews();self.source_view=None;self.desktop_frame=None
        self.approval_request=None;self.barge_enabled=False
        self.neural=False
        self.voice_mode='wake';self.transcript='';self.transcript_status='';self.operation_log=None
        self.token=secrets.token_urlsafe(32)
        self.preview_token=secrets.token_urlsafe(32);self.workspace=None
        self.metrics={'tokens':0,'seconds':0};self.total_tokens=0;self.draft=''
        self.last_decode=None;self.tool_actions=0;self.model_calls=0;self.subagents=set()
        self.phase_started=None
        self.preview=None;self.turn_tokens=0;self.session_tokens=0;self.session_total=0;self.speed_history=deque(maxlen=240);self.profile={};self.monitor=None
    def event(self,kind,data=None):
        with self.lock:
            self.seq+=1
            row={'id':self.seq,'kind':kind,'data':data or {},'time':time.time()}
            self.events.append(row)
            if self.operation_log and kind in ('user','answer','tool_start','tool_result','phase','notice',
                                              'subagent_start','subagent_done','subagent_model','subagent_tool'):
                try:
                    with self.operation_log.open('a',encoding='utf8') as log:
                        log.write(json.dumps(row,ensure_ascii=False)+'\n')
                except OSError:pass
    def state(self,**changes):
        with self.lock:
            for key,value in changes.items():setattr(self,key,value)
            self.event('state',{'engine':self.engine,'voice':self.voice,'busy':self.busy})
    def snapshot(self,after,compact=False):
        with self.lock:
            return {'version':VERSION,'engine':self.engine,'voice':self.voice,'busy':self.busy,'speak_replies':self.speak_replies,'last_id':self.seq,
                    'workspace':str(self.workspace or ''),'native_audio':bool(self.speech),
                    'recovery':self.recovery,
                    'ack_enabled':self.ack_enabled,'voice_style':self.speech.voice if self.speech else DEFAULT_VOICE,
                    'voice_styles':VOICE_NAMES if self.speech else {},
                    'stage':self.stage,'level':self.level,'started':self.started,'wake':self.wake,'backend':self.backend,
                    'neural':self.neural,'session_tokens':self.session_tokens,'profile':self.profile,
                    'speed_history':list(self.speed_history)[-80:],
                    'voice_mode':self.voice_mode,'metrics':self.metrics,'draft':self.draft,'preview':self.preview,
                    'last_decode':self.last_decode,'tool_actions':self.tool_actions,'model_calls':self.model_calls,
                    'active_subagents':len(self.subagents),'phase_started':self.phase_started,
                    'transcript':self.transcript,'transcript_status':self.transcript_status,'source_view':self.source_view,
                    'desktop_frame':self.desktop_frame,
                    'speaking':bool(self.speech and self.speech.play_active),'barge_enabled':self.barge_enabled,
                    'approval':self.approval_request['public'] if self.approval_request else None,
                    'draft_url':('/preview/'+self.preview_token+'/_draft' if self.busy and
                        '<body' in self.draft.lower() and '</style>' in self.draft.lower() else ''),
                    'events':[e for e in self.events if e['id']>after and (not compact or
                        e['kind'] in ('user','answer','notice','workspace') or
                        (e['kind'] in ('tool_start','tool_result') and e['data'].get('name') in MILESTONES))]}
    def submit(self,text,source='text',checkpoint=None):
        if not isinstance(text,str) or not text.strip() or len(text)>12000:
            raise ValueError('Enter a request of up to 12000 characters.')
        text=text.strip()
        with self.lock:
            if self.engine=='error':raise ValueError('Model unavailable. Check the terminal and restart Jarvis.')
            if self.busy:raise ValueError('Jarvis is working on another request.')
            if self.recovery and source!='recovery':raise ValueError('Resume or discard the saved task first.')
            job=Job(text,source);self.busy=True;self.started=time.time();self.stage='Request received'
            self.tool_actions=0;self.model_calls=0;self.subagents.clear();self.phase_started=self.started
            job.checkpoint=checkpoint;self.current_job=job
            if self.speech and source!='recovery':job.speech_generation=self.speech.begin(self.ack_enabled and source!='text')
            self.session_total+=self.turn_tokens;self.turn_tokens=0
            self.metrics={'tokens':0,'seconds':0};self.total_tokens=0
            self.draft='';self.preview=None;self.transcript='';self.transcript_status='';self.source_view=None;self.desktop_frame=None
            self.event('user',{'text':text,'source':source})
            self.state();self.jobs.put(job)
            return job
    def finish(self,job,result):
        with self.lock:
            result={**result,'answer':plain_response(result.get('answer',''))}
            job.result=result
            self.event('answer',{'text':str(result.get('answer','')),'status':result.get('status','incomplete'),
                                 'source':job.source,'checkpoint':result.get('checkpoint','')})
            if self.speech and self.speak_replies and job.source in ('native','browser'):
                answer=str(result.get('answer',''))
                if result.get('status')=='incomplete':answer='The task is incomplete. '+answer
                self.speech.reply(answer,job.speech_generation)
            self.busy=False;self.stage='Idle';self.level=0;self.state();job.done.set()
            self.subagents.clear();self.phase_started=None
            self.current_job=None

    def stop_task(self):
        with self.lock:
            if not self.current_job:raise ValueError('No task is running')
            self.current_job.cancel.set();self.stage='Stopping and saving checkpoint'
            if self.speech:self.speech.begin(False)
            self.event('phase',{'name':self.stage})

    def progress(self,kind,data):
        with self.lock:
            previous_stage=self.stage
            if kind=='model_metrics':
                tokens=max(0,int(data.get('tokens',0)))
                self.turn_tokens=tokens
                self.session_tokens=self.session_total+tokens
                if isinstance(data.get('decode_tps'),(int,float)):
                    self.last_decode={'value':data['decode_tps'],'estimated':data.get('decode_estimated',True),
                                      'time':time.time()}
                    self.speed_history.append({'time':time.time(),'decode':data['decode_tps'],
                                               'estimated':data.get('decode_estimated',True)})
                if tokens and self.stage=='Processing prompt':
                    self.stage='Generating response';self.phase_started=time.time()
                self.metrics={'tokens':self.total_tokens+self.turn_tokens,
                    **{k:data.get(k) for k in ('decode_tps','decode_estimated','prefill_tps','request_tps','seconds')}}
                return
            if kind=='speech_preview':
                job=self.current_job
                if (job and job.source in ('native','browser') and self.speech and self.speak_replies
                        and job.speech_generation is not None):
                    self.speech.prewarm(data.get('text',''),job.speech_generation)
                return
            if kind=='draft':
                self.draft=plain_response(data.get('text',''))[-16000:];return
            if kind=='phase':self.stage=data.get('name','Working')
            elif kind=='model_start':
                self.stage='Processing prompt';self.model_calls+=1
                self.total_tokens+=self.turn_tokens;self.session_total+=self.turn_tokens;self.turn_tokens=0
                self.metrics={'tokens':self.total_tokens,'seconds':0}
                self.draft=''
            elif kind=='tool_start':
                self.tool_actions+=1
                label={'read_file':'Reading','edit_file':'Editing','write_file':'Creating',
                       'search':'Searching','locate':'Locating source','list_files':'Listing files',
                       'verify':'Verifying changes','run_command':'Running command',
                       'run_powershell':'Running PowerShell','inspect_api':'Inspecting API',
                       'runtime_inventory':'Checking installed runtimes','web_search':'Searching web',
                       'web_fetch':'Reading web page'}.get(data.get('name'),'Running '+str(data.get('name','tool')))
                self.stage=(label+' '+str(data.get('target',''))).strip()
                if data.get('name')=='edit_file' and self.workspace:
                    try:
                        view=self.source_views.update(self.workspace,data.get('target',''))
                        if data.get('name')=='edit_file':self.source_view=view
                    except (OSError,ValueError):pass
            elif kind=='verify_start':self.stage='Checking changes'
            elif kind=='subagent_start':
                self.subagents.add(data.get('index'));self.stage='Research agents working'
            elif kind=='subagent_model':self.model_calls+=1
            elif kind=='subagent_tool':self.tool_actions+=1
            elif kind=='subagent_done':
                self.subagents.discard(data.get('index'))
                if not self.subagents:self.stage='Reviewing research'
            if kind=='tool_result' and data.get('name') in ('edit_file','write_file'):
                if self.workspace and not str(data.get('result','')).startswith('ERROR'):
                    try:
                        view=self.source_views.update(self.workspace,data.get('target',''))
                        if data.get('name')!='read_file':self.source_view=view
                    except (OSError,ValueError):pass
            if kind=='tool_result' and data.get('name')=='desktop_inspect':
                if not str(data.get('result','')).startswith('ERROR'):self.desktop_frame=self.seq+1
            if kind=='tool_result' and data.get('name') in ('write_file','edit_file'):
                path=str(data.get('target',''))
                if path.lower().endswith(('.html','.htm')) and not str(data.get('result','')).startswith('ERROR'):
                    self.preview={'path':path,'url':'/preview/'+self.preview_token+'/'+quote(path,safe='/')+
                                  '?v='+str(self.seq+1)}
                    self.event('preview',self.preview)
                elif (self.preview and path.lower().endswith(('.css','.js')) and
                      not str(data.get('result','')).startswith('ERROR') and
                      Path(path).parent==Path(self.preview['path']).parent):
                    entry=self.preview['path']
                    self.preview={'path':entry,'url':'/preview/'+self.preview_token+'/'+quote(entry,safe='/')+
                                  '?v='+str(self.seq+1)}
                    self.event('preview',self.preview)
            if self.stage!=previous_stage:self.phase_started=time.time()
            self.event(kind,data)

    def approve_external(self,server,tool,arguments,cancel):
        request={'public':{'id':secrets.token_urlsafe(16),'server':server,'tool':tool,
                           'arguments':arguments},'event':threading.Event(),'allowed':False}
        with self.lock:
            if self.approval_request:return False
            self.approval_request=request
        try:
            while not request['event'].wait(.1):
                if cancel.is_set() or self.stop.is_set():return False
            return request['allowed'] and not cancel.is_set()
        finally:
            with self.lock:
                if self.approval_request is request:self.approval_request=None
    def decide_external(self,id,allowed):
        with self.lock:
            request=self.approval_request
            if not request or not hmac.compare_digest(request['public']['id'],str(id)):
                raise ValueError('Approval request has expired')
            if type(allowed) is not bool:raise ValueError('Invalid approval decision')
            request['allowed']=allowed;request['event'].set()
    def live_transcript(self,text):
        with self.lock:self.transcript=str(text)[:12000]
    def audio_level(self,level):
        with self.lock:self.level=max(0,min(1,float(level)))


class NativeVoice:
    def __init__(self,hub,args,factory=None):
        self.hub=hub;self.args=args
        self.factory=factory or (lambda *values:make_voice(args.root,*values))
        self.lock=threading.Lock();self.cancel=None;self.voice=None;self.info=None;self.worker=None
    def mode(self,enabled,once=False):
        with self.lock:
            if self.cancel:self.cancel.set()
            previous=self.voice;old_worker=self.worker
            reuse=bool(enabled and previous and self.info and old_worker and
                       old_worker.is_alive() and callable(getattr(previous,'interrupt',None)))
            self.voice=previous if reuse else None
            if not reuse:self.info=None
            cancel=threading.Event() if enabled else None
            self.cancel=cancel
            self.hub.voice_mode='push' if enabled and once else 'wake'
            self.hub.audio_level(0)
            self.hub.state(voice='starting' if enabled else 'off')
        if reuse:
            try:previous.interrupt()
            except (VoiceError,OSError,ValueError):
                reuse=False
                with self.lock:self.voice=None;self.info=None
        if previous and not reuse:
            try:previous.close()
            except (OSError,ValueError):pass
        if cancel:
            worker=threading.Thread(target=self._run,args=(cancel,once,previous if reuse else None,
                                    old_worker if reuse else None),daemon=True)
            with self.lock:self.worker=worker
            worker.start()
    def arm_barge(self):
        with self.lock:voice=self.voice;cancel=self.cancel
        if voice and cancel and not cancel.is_set() and callable(getattr(voice,'arm_followup',None)):
            try:voice.arm_followup()
            except (VoiceError,OSError,ValueError):pass
    def _state(self,cancel,state):
        with self.lock:
            if self.cancel is cancel and not cancel.is_set():self.hub.state(voice=state)
    def _run(self,cancel,once=False,reuse=None,previous_worker=None):
        voice=reuse
        try:
            if previous_worker:previous_worker.join()
            if cancel.is_set():return
            a=self.args
            if not voice:voice=self.factory(a.wake_word,a.culture,a.voice_name,a.confidence)
            with self.lock:
                if cancel.is_set():return
                self.voice=voice
            info=self.info if reuse else voice.start()
            if cancel.is_set():return
            with self.lock:self.info=info
            self.hub.state(backend=info.get('voice','Windows speech'))
            self._state(cancel,'hearing' if once else 'listening')
            def on_event(event):
                kind=event.get('event')
                if kind=='level':self.hub.audio_level(event.get('level',0))
                elif kind=='transcript':self.hub.live_transcript(event.get('text',''))
                elif kind=='transcript_status':
                    with self.hub.lock:self.hub.transcript_status=event.get('status','')
                elif kind=='wake_detected':
                    # Interrupt speech as soon as the wake candidate is stable.
                    if self.hub.speech:self.hub.speech.begin(False)
                    self.hub.live_transcript('');self._state(cancel,'hearing')
                elif kind=='command_listening':
                    if event.get('followup') and self.hub.barge_enabled and self.hub.speech and self.hub.speech.play_active:
                        self.hub.speech.begin(False)
                    self._state(cancel,'hearing')
                elif kind=='wake':
                    self.hub.event('wake',{'text':event.get('text','')})
                    self._state(cancel,'hearing')
                elif kind=='wake_rejected':
                    self.hub.live_transcript('');self._state(cancel,'listening')
            def arm_after_reply(job):
                while not job.done.wait(.1):
                    if cancel.is_set() or self.hub.stop.is_set():return
                speech=self.hub.speech
                if (speech and self.hub.speak_replies and job.speech_generation is not None
                        and speech.wait_idle(job.speech_generation,cancel)
                        and not cancel.is_set()):
                    try:voice.arm_followup()
                    except (VoiceError,OSError,ValueError):pass
            while not cancel.is_set() and not self.hub.stop.is_set():
                command=(voice.listen_once(on_event=on_event) if once else voice.listen(on_event=on_event))
                if cancel.is_set():break
                if not command:
                    self.hub.live_transcript('')
                    if once:self._state(cancel,'off');break
                    self._state(cancel,'listening');continue
                if command.lower().strip(' .!?') in ('stop listening','quit','exit','goodbye'):
                    self.hub.live_transcript('');self._state(cancel,'off');break
                # Keep listening during work. A new request waits for the current task.
                while self.hub.busy and not cancel.is_set() and not self.hub.stop.is_set():
                    cancel.wait(.1)
                if cancel.is_set() or self.hub.stop.is_set():break
                try:job=self.hub.submit(command,'native')
                except ValueError:
                    self.hub.live_transcript('');self._state(cancel,'listening');continue
                if once:
                    while not job.done.wait(.2):
                        if cancel.is_set() or self.hub.stop.is_set():return
                    self._state(cancel,'off');break
                if callable(getattr(voice,'arm_followup',None)):
                    threading.Thread(target=arm_after_reply,args=(job,),daemon=True).start()
                    self._state(cancel,'listening')
                else:
                    self._state(cancel,'working')
                    while not job.done.wait(.2):
                        if cancel.is_set() or self.hub.stop.is_set():return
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
            with self.lock:
                handoff=bool(voice and self.voice is voice and self.cancel is not cancel)
                if self.voice is voice and not handoff:self.voice=None;self.info=None
            self.hub.live_transcript('')
            if voice and not handoff:
                try:voice.close()
                except (OSError,ValueError):pass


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
        def send(self,status,body,content_type='application/json; charset=utf-8',preview=False):
            if not isinstance(body,bytes):body=json.dumps(body,ensure_ascii=False).encode('utf8')
            self.send_response(status)
            self.send_header('Content-Type',content_type)
            self.send_header('Content-Length',str(len(body)))
            self.send_header('Cache-Control','no-store')
            self.send_header('X-Content-Type-Options','nosniff')
            if not preview:self.send_header('X-Frame-Options','DENY')
            if preview:
                self.send_header('Content-Security-Policy',"default-src 'none'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; font-src 'self' data:; connect-src 'none'; frame-src 'none'; object-src 'none'; base-uri 'none'; form-action 'none'; sandbox allow-scripts")
                self.send_header('Access-Control-Allow-Origin','null')
            else:
                self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'self'; style-src 'self'; font-src 'self' data:; img-src 'self' data: blob:; connect-src 'self'; media-src 'self' data:; frame-src 'self'; frame-ancestors 'none'; base-uri 'none'")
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
            if url.path.startswith('/preview/'):
                parts=url.path.split('/',3)
                if len(parts)!=4 or not hmac.compare_digest(parts[2],hub.preview_token) or not hub.workspace:
                    return self.send(403,{'error':'Forbidden'})
                if parts[3]=='_draft':
                    with hub.lock:draft=hub.draft if hub.busy else ''
                    start=draft.lower().find('<html')
                    if start<0:return self.send(404,{'error':'Draft unavailable'})
                    return self.send(200,draft[start:].encode('utf8'),'text/html; charset=utf-8',preview=True)
                try:
                    name=unquote(parts[3])
                    if '\\' in name or ':' in name:raise ValueError('Invalid path')
                    rel=Path(name)
                    if rel.is_absolute() or any(x=='..' or x.lower() in SKIP or SECRET.search(x) or
                            reserved_path(x) for x in rel.parts):raise ValueError('Invalid path')
                    root=Path(hub.workspace).resolve();raw=root/rel
                    if any(p.is_symlink() for p in (raw,*raw.parents) if p!=root and p.is_relative_to(root)):
                        raise ValueError('Links are not supported')
                    path=raw.resolve(strict=True)
                    if not path.is_relative_to(root) or path.suffix.lower() not in (
                        '.html','.htm','.css','.js','.svg','.png','.jpg','.jpeg','.webp','.gif','.ico','.woff2'):
                        raise ValueError('Invalid asset')
                    if path.stat().st_size>3_000_000:raise ValueError('Asset too large')
                    body=path.read_bytes()
                    content_type=mimetypes.guess_type(str(path))[0] or 'application/octet-stream'
                    if content_type.startswith('text/') or content_type in ('application/javascript','image/svg+xml'):
                        content_type+='; charset=utf-8'
                    return self.send(200,body,content_type,preview=True)
                except (ValueError,OSError):return self.send(404,{'error':'Preview asset unavailable'})
            if url.path in FILES:
                filename,ctype=FILES[url.path]
                content=(ASSETS/filename).read_bytes()
                if url.path=='/':content=content.replace(b'__JARVIS_TOKEN__',hub.token.encode('ascii'))
                return self.send(200,content,ctype)
            if not self.authorized():return self.send(403,{'error':'Forbidden'})
            if url.path=='/api/events':
                try:after=max(0,int(parse_qs(url.query).get('after',['0'])[0]))
                except ValueError:return self.send(400,{'error':'Invalid cursor'})
                return self.send(200,hub.snapshot(after,compact=True))
            if url.path=='/api/desktop-frame':
                with hub.lock:prepared=hub.prepared
                if not prepared or not hub.desktop_frame:return self.send(404,{'error':'No desktop frame'})
                try:return self.send(200,(Path(prepared[2])/'desktop.png').read_bytes(),'image/png')
                except OSError:return self.send(404,{'error':'Desktop frame unavailable'})
            if url.path=='/api/monitor':
                with hub.lock:monitor=hub.monitor
                if not monitor:return self.send(503,{'error':'Monitor unavailable'})
                result=monitor.snapshot(details=True,force=parse_qs(url.query).get('refresh')==['1'])
                with hub.lock:result['speed_history']=list(hub.speed_history)
                return self.send(200,result)
            if url.path=='/api/capabilities':
                from jarvis_capabilities import capability_report
                with hub.lock:prepared=hub.prepared;options=hub.capability_options
                if not prepared or not options:return self.send(503,{'error':'Inventory unavailable'})
                return self.send(200,capability_report(not options.read_only,bool(prepared[4]),
                    options.allow_commands,options.allow_web,prepared[3],getattr(options,'allow_desktop',False)))
            if url.path=='/api/changes':
                with hub.lock:prepared=hub.prepared
                if not prepared:return self.send(503,{'error':'Workspace unavailable'})
                try:return self.send(200,latest_changes(prepared[0],prepared[2]))
                except (OSError,ValueError) as exc:return self.send(400,{'error':str(exc)})
            if url.path=='/api/directories':
                try:
                    path=parse_qs(url.query).get('path',[''])[0]
                    return self.send(200,directories(path))
                except (ValueError,OSError) as exc:return self.send(400,{'error':str(exc)})
            if url.path in ('/api/file','/api/git-detail'):
                if not hub.workspace:return self.send(503,{'error':'Workspace unavailable'})
                query=parse_qs(url.query)
                try:
                    result=(file_view(hub.workspace,query.get('path',[''])[0]) if url.path=='/api/file'
                            else {'text':git_detail(hub.workspace,query.get('hash',[''])[0])})
                    return self.send(200,result)
                except (ValueError,OSError):return self.send(404,{'error':'Resource unavailable'})
            return self.send(404,{'error':'Not found'})
        def do_POST(self):
            if not self.authorized():return self.send(403,{'error':'Forbidden'})
            try:
                length=int(self.headers.get('Content-Length','0'))
                if not 0<length<=50000:raise ValueError('Invalid request size')
                data=json.loads(self.rfile.read(length))
                if not isinstance(data,dict):raise ValueError('Invalid request')
                if self.path=='/api/capabilities/mcp':
                    from jarvis_capabilities import discover_mcp
                    with hub.lock:
                        if hub.busy or not hub.prepared:raise ValueError('Wait for the current task to finish')
                        workspace,_,_,servers,_=hub.prepared
                    return self.send(200,{'servers':discover_mcp(servers,workspace)})
                if self.path=='/api/approval':
                    hub.decide_external(data.get('id'),data.get('allowed'))
                    return self.send(200,{'ok':True})
                if self.path=='/api/snapshot':
                    with hub.lock:
                        if hub.busy or not hub.prepared:raise ValueError('Wait for the current task to finish')
                        workspace,_,state,_,_=hub.prepared
                        result=save_snapshot(workspace,state,data.get('task'),data.get('files'))
                    return self.send(200,result)
                if self.path=='/api/task':
                    # The browser cannot claim to be the native voice controller.
                    source='browser' if data.get('source')=='browser' else 'text'
                    hub.submit(data.get('text'),source)
                    return self.send(202,{'ok':True})
                if self.path=='/api/stop':
                    hub.stop_task()
                    return self.send(200,{'ok':True})
                if self.path=='/api/resume':
                    with hub.lock:
                        saved=hub.recovery
                        if not saved or not saved['can_resume']:raise ValueError('Resume requires the original permissions')
                        hub.submit(saved['task'],'recovery',saved['checkpoint'])
                    return self.send(202,{'ok':True})
                if self.path=='/api/discard':
                    with hub.lock:
                        if hub.busy:raise ValueError('Stop the current task first')
                        if hub.recovery and hub.prepared:clear_active(hub.prepared[2],hub.recovery['checkpoint'])
                        hub.recovery=None
                    return self.send(200,{'ok':True})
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
                    with hub.lock:
                        hub.speak_replies=data['enabled']
                        if not hub.speak_replies and hub.speech:hub.speech.begin(False)
                    return self.send(200,{'ok':True})
                if self.path=='/api/barge':
                    if type(data.get('enabled')) is not bool:raise ValueError('Invalid interruption mode')
                    with hub.lock:hub.barge_enabled=data['enabled']
                    return self.send(200,{'ok':True})
                if self.path=='/api/ack':
                    if type(data.get('enabled')) is not bool:raise ValueError('Invalid acknowledgement mode')
                    with hub.lock:hub.ack_enabled=data['enabled']
                    return self.send(200,{'ok':True})
                if self.path=='/api/voice-style':
                    if not hub.speech:return self.send(503,{'error':'Enhanced voice is not installed'})
                    hub.speech.set_voice(data.get('voice'))
                    return self.send(200,{'ok':True})
                if self.path=='/api/voice-sample':
                    if not hub.speech:return self.send(503,{'error':'Enhanced voice is not installed'})
                    return self.send(200,{'audio':hub.speech.sample(data.get('voice'))})
                if self.path=='/api/workspace':
                    if not hub.switch_workspace:return self.send(503,{'error':'Workspace selector unavailable'})
                    hub.switch_workspace(data.get('path'))
                    return self.send(200,{'ok':True})
                if self.path=='/api/speech-audio':
                    if not speaker:return self.send(503,{'error':'Neural voice is not installed'})
                    return self.send(200,{'audio':speaker.synthesize(data.get('text'))})
                return self.send(404,{'error':'Not found'})
            except (ValueError,UnicodeError) as exc:return self.send(400,{'error':str(exc)})
            except (VoiceError,OSError) as exc:return self.send(503,{'error':str(exc)})
    return Handler


def load_recovery(hub,prepared,args,auto=False):
    workspace,_,state,servers,verify=prepared
    active=read_active(state)
    with hub.lock:
        hub.recovery=None
        if not active:return
        signature=permissions(workspace,verify,servers,args.allow_commands,args.allow_web,args.read_only,getattr(args,'allow_desktop',False))
        can_resume=active.get('permissions')==signature
        hub.recovery={**active,'can_resume':can_resume}
        if auto and active['status']=='running' and can_resume:
            hub.submit(active['task'],'recovery',active['checkpoint'])
            hub.event('notice',{'text':'Resuming the saved task.'})
        elif not can_resume:
            hub.event('notice',{'text':'Saved task requires its original permissions to resume.'})


def run_engine(hub,args,prepared,execute,server_factory,spoken):
    workspace,root,state,servers,verify=prepared
    history=[];job=None;delay=1;started=False
    while not hub.stop.is_set():
        try:
            with server_factory(root,args.port) as api:
                started=True;hub.state(engine='ready',profile=getattr(api,'profile',{}))
                while not hub.stop.is_set():
                    if job is None:
                        try:job=hub.jobs.get(timeout=.25)
                        except queue.Empty:continue
                    with hub.lock:current=hub.prepared or prepared
                    if current[0]!=workspace:history=[]
                    workspace,root,state,servers,verify=current
                    try:
                        result=execute(api,workspace,state,job.text,history,commands=args.allow_commands,
                            web=args.allow_web,servers=servers,read_only=args.read_only,verify=verify,
                            budget=args.budget_min*60,steps=args.steps,rounds=args.rounds,on_event=hub.progress,
                            cancel=job.cancel,resume_checkpoint=job.checkpoint,
                            desktop=getattr(args,'allow_desktop',False),
                            external_approval=lambda server,tool,arguments:hub.approve_external(server,tool,arguments,job.cancel))
                    except TaskRetry as exc:
                        job.checkpoint=exc.checkpoint
                        raise
                    except Exception as exc:
                        active=read_active(state)
                        if active and active['task']==job.text:
                            write_active(state,job.text,active['checkpoint'],active['permissions'],'paused',str(exc))
                            load_recovery(hub,current,args)
                        result={'status':'incomplete','answer':'Task stopped: '+str(exc)}
                    else:
                        load_recovery(hub,current,args)
                    hub.finish(job,result)
                    if result.get('shutdown'):raise KeyboardInterrupt
                    history.append({'request':job.text[:600],'status':result.get('status'),
                                    'answer':str(result.get('answer',''))[:900]})
                    history=history[-3:];job=None;delay=1
        except Exception as exc:
            if hub.stop.is_set():break
            transient=isinstance(exc,(OSError,TimeoutError)) or any(
                s in str(exc).lower() for s in ('telemetry','other model servers','temperature','cooldown','occupied','timed out'))
            if not started and not transient:
                hub.event('notice',{'text':'Model failed to start: '+str(exc)})
                hub.state(engine='error')
                while not hub.jobs.empty():
                    try:hub.finish(hub.jobs.get_nowait(),{'status':'incomplete','answer':'Model unavailable.'})
                    except queue.Empty:break
                return
            hub.state(engine='reconnecting',stage='Reconnecting inference')
            hub.event('notice',{'text':f'Inference interrupted. Reconnecting in {delay}s. '+str(exc)})
            if job:
                job.cancel.wait(delay)
                if job.cancel.is_set():
                    active=read_active(state)
                    if active:
                        write_active(state,job.text,active['checkpoint'],active['permissions'],'paused','Stopped by user.')
                    load_recovery(hub,(workspace,root,state,servers,verify),args)
                    hub.finish(job,{'status':'interrupted','answer':'Stopped. Checkpoint saved for resume.'})
                    job=None
            elif hub.stop.wait(delay):break
            delay=min(60,delay*2)
    if job and not job.done.is_set():
        hub.finish(job,{'status':'interrupted','answer':'Service stopped. The task checkpoint was preserved.'})


def serve(args,prepare,execute,server_factory,spoken):
    prepared=prepare(args)
    hub=Hub();hub.wake=args.wake_word;hub.workspace=prepared[0];voice=NativeVoice(hub,args)
    hub.prepared=prepared;hub.capability_options=args;hub.operation_log=prepared[2]/'operations.jsonl'
    load_recovery(hub,prepared,args,auto=True)
    hub.monitor=ResourceMonitor(hub.workspace);hub.monitor.start()
    assets=Path(args.root).resolve()/'jarvis-voice'
    hub.neural=installed(assets);speaker=NeuralSpeaker(assets) if hub.neural else None
    if hub.neural and enhanced(assets):
        hub.speech=SpeechOutput(assets,speaker)
        hub.barge_enabled=bool(getattr(args,'hands_free_barge_in',False))
        hub.speech.on_play=lambda:voice.arm_barge() if hub.barge_enabled else None
        hub.speak_replies=True
    def switch_workspace(value):
        if not isinstance(value,str) or not value.strip():raise ValueError('Enter an absolute directory path')
        path=Path(value).expanduser()
        if not path.is_absolute():raise ValueError('Enter an absolute directory path')
        path=path.resolve(strict=True)
        if not path.is_dir():raise ValueError('Select an existing directory')
        if path==Path(path.anchor):raise ValueError('Select a project directory, not an entire drive')
        with hub.lock:
            if hub.busy:raise ValueError('Wait for the current request to finish')
            if path==hub.workspace:return
            updated=copy.copy(args);updated.workspace=path
            result=prepare(updated)
            monitor=ResourceMonitor(result[0]);monitor.start()
            previous=hub.monitor
            hub.prepared=result;hub.workspace=result[0];hub.monitor=monitor;hub.preview=None;hub.draft=''
            hub.operation_log=result[2]/'operations.jsonl'
            hub.source_view=None;hub.desktop_frame=None
            load_recovery(hub,result,updated,auto=True)
            hub.event('workspace',{'path':str(hub.workspace)})
        threading.Thread(target=previous.close,daemon=True).start()
    hub.switch_workspace=switch_workspace
    http=LocalServer(('127.0.0.1',args.ui_port),handler_for(hub,voice,speaker))
    thread=threading.Thread(target=http.serve_forever,daemon=True);thread.start()
    url='http://127.0.0.1:'+str(http.server_address[1])+'/'
    print('JARVIS V'+VERSION, 'from', ASSETS, flush=True)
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
        hub.stop.set();voice.mode(False);hub.monitor.close()
        if hub.speech:hub.speech.close()
        if speaker:speaker.close()
        http.shutdown();http.server_close();thread.join(timeout=2)
    return 2 if args.voice_required and hub.voice=='error' else 0
