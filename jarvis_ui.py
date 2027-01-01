"""Loopback browser interface and voice controller for Jarvis."""
import hmac
import copy
import mimetypes
import json
import os
import queue
import secrets
import sqlite3
import threading
import time
import webbrowser
from collections import deque
from datetime import datetime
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
       '/favicon.svg':('jarvis_favicon.svg','image/svg+xml'),
       '/phone-audio-worklet.js':('jarvis-web/phone_audio_worklet.js','text/javascript; charset=utf-8'),
       '/app.js':('jarvis_react.js','text/javascript; charset=utf-8'),
       '/app.css':('jarvis_react.css','text/css; charset=utf-8')}
MILESTONES={'edit_file','write_file','write_files','verify','send_email','reply_email','set_plan','delegate_research','show_visual'}


class Job:
    def __init__(self,text,source):
        self.text=text;self.source=source;self.done=threading.Event();self.cancel=threading.Event()
        self.result={};self.speech_generation=None;self.checkpoint=None
        self.chat_id=None;self.turn_id=None;self.history=[];self.request_id=None
        self.last_document=None
        self.stop_requested=False
        self.id=secrets.token_hex(8);self.background=False;self.is_freefall=False
        self.stage='Waiting';self.previous_goal=''
        self.acknowledged=False;self.priority=False


class Hub:
    def __init__(self):
        self.lock=threading.RLock();self.events=deque(maxlen=500);self.seq=0
        self.jobs=queue.Queue();self.stop=threading.Event()
        self.engine='loading';self.voice='off';self.busy=False;self.speak_replies=False
        self.voice_preference=None
        self.freefall=None;self.response_overlay=None
        self.mic_muted=False;self.mic_control=None;self.mode_changed=None
        self.mic_lock=threading.Lock()
        self.last_overlay_level=0.
        self.ack_enabled=True;self.speech=None;self.prepared=None;self.switch_workspace=None
        self.current_job=None;self.pending_job=None;self.recovery=None;self.capability_options=None
        self.task_queue=deque();self.background_jobs={};self.task_paused=False
        self.task_threads=set()
        from jarvis_freefall_conversation import DirectedSpeech
        self.phone_speech_filter=DirectedSpeech()
        self.stage='Idle';self.level=0;self.audio_health='';self.started=None;self.wake='Hey Jarvis';self.backend=''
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
        self.progress_updates='brief'
        self.preferences_path=None
        from jarvis_live_dashboard import LiveDashboard
        self.live_dashboard=LiveDashboard()
        self.milestones=None
        self.preview=None;self.turn_tokens=0;self.session_tokens=0;self.session_total=0;self.speed_history=deque(maxlen=240);self.profile={};self.monitor=None
        self.visuals=deque(maxlen=12)
        self.chats=None;self.chat_id=None;self.chat_revision=0
        self._tool_starts={}
        self._task_started_mono=None

    def audio_diagnostic(self,kind,data):
        with self.lock:
            if not self.operation_log:return
            from jarvis_audio_diagnostics import record
            record(self.operation_log.with_name('audio-diagnostics.jsonl'),kind,data)

    def attach_chats(self,state):
        from jarvis_chats import ChatStore
        with self.lock:
            self.chats=ChatStore(state)
            self.chats.recover_stale()
            self.chat_id=self.chats.active()
            self.chat_revision+=1
    def load_preferences(self,state):
        self.preferences_path=Path(state)/'ui-preferences.json'
        try:preferences=json.loads(self.preferences_path.read_text(encoding='utf8'))
        except (OSError,ValueError,TypeError):return
        mode=preferences.get('progress_updates') if isinstance(preferences,dict) else None
        if mode in ('off','brief','detailed'):self.progress_updates=mode
    def set_progress_updates(self,mode):
        if mode not in ('off','brief','detailed'):raise ValueError('Choose off, brief, or detailed updates.')
        with self.lock:
            if self.preferences_path:
                self.preferences_path.parent.mkdir(parents=True,exist_ok=True)
                temporary=self.preferences_path.with_name(
                    self.preferences_path.name+'.'+str(threading.get_ident())+'.tmp')
                temporary.write_text(json.dumps({'progress_updates':mode}),encoding='utf8')
                temporary.replace(self.preferences_path)
            self.progress_updates=mode
            self.event('notice',{'text':'Spoken progress updates set to '+mode+'.'})

    def change_chat(self,ident=None):
        with self.lock:
            if self.busy or self.recovery:raise ValueError('Finish or discard the current task first')
            if not self.chats:raise ValueError('Chat storage unavailable')
            selected=self.chats.select(ident) if ident else self.chats.new()
            self.chat_id=selected
            self.chat_revision+=1
            self.event('chat',{'id':selected})
            return selected
    def event(self,kind,data=None):
        with self.lock:
            self.seq+=1
            now=time.time()
            mono=time.monotonic()
            payload=dict(data) if isinstance(data,dict) else {}
            if kind=='user':
                self._task_started_mono=mono
                self._tool_starts.clear()
            elif kind=='tool_start':
                name=str(payload.get('name',''))
                if name:self._tool_starts.setdefault(name,[]).append(mono)
            elif kind=='tool_result':
                name=str(payload.get('name',''))
                stack=self._tool_starts.get(name)
                if stack:
                    payload.setdefault('duration_ms',round(max(0.0,mono-stack.pop())*1000,1))
            if (self._task_started_mono is not None and
                    kind in ('tool_start','tool_result','phase','answer','model_start','model_metrics')):
                payload.setdefault('elapsed_ms',round(max(0.0,mono-self._task_started_mono)*1000,1))
            ts=datetime.fromtimestamp(now).astimezone().isoformat(timespec='milliseconds')
            row={'id':self.seq,'kind':kind,'data':payload,'time':now,'timestamp':ts}
            self.events.append(row)
            if self.operation_log and kind in ('user','answer','tool_start','tool_result','phase','notice',
                                              'subagent_start','subagent_done','subagent_model','subagent_tool'):
                try:
                    with self.operation_log.open('a',encoding='utf8') as log:
                        log.write(json.dumps(row,ensure_ascii=False)+'\n')
                except OSError:pass
    def state(self,**changes):
        with self.lock:
            previous_voice,previous_busy=self.voice,self.busy
            for key,value in changes.items():setattr(self,key,value)
            self.event('state',{'engine':self.engine,'voice':self.voice,'busy':self.busy})
            if previous_voice!=self.voice or previous_busy!=self.busy:self.refresh_overlay()
    def snapshot(self,after,compact=False):
        with self.lock:
            return {'mobile_access':bool(getattr(self,'mobile_access',False)),'version':VERSION,'engine':self.engine,'voice':self.voice,'busy':self.busy,'speak_replies':self.speak_replies,'last_id':self.seq,
                    'freefall':bool(self.freefall and self.freefall.enabled),'freefall_available':bool(self.freefall),
                    'mic_muted':self.mic_muted,
                    'freefall_autonomous':bool(self.freefall and getattr(self.freefall,'autonomous',False)),
                    'freefall_control_available':bool(self.freefall and getattr(self.freefall,'allow_control',False)),
                    'chat_id':self.chat_id,'chat_revision':self.chat_revision,
                    'workspace':str(self.workspace or ''),'native_audio':bool(self.speech),
                    'recovery':self.recovery,
                    'stopping':bool(self.current_job and self.current_job.stop_requested),
                    'pending_prompt':self.pending_job.text if self.pending_job else '',
                    'task_paused':self.task_paused,
                    'queued_tasks':[{'id':j.id,'text':j.text} for j in self.task_queue],
                    'background_tasks':[{'id':j.id,'text':j.text,'stage':j.stage} for j in self.background_jobs.values()],
                    'ack_enabled':self.ack_enabled,'voice_style':self.speech.voice if self.speech else DEFAULT_VOICE,
                    'progress_updates':self.progress_updates,
                    'voice_styles':VOICE_NAMES if self.speech else {},
                    'stage':self.stage,'level':self.level,'audio_health':self.audio_health,'started':self.started,'wake':self.wake,'backend':self.backend,
                    'neural':self.neural,'session_tokens':self.session_tokens,'profile':self.profile,
                    'speed_history':list(self.speed_history)[-80:],
                    'voice_mode':self.voice_mode,'metrics':self.metrics,'draft':self.draft,'preview':self.preview,
                    'last_decode':self.last_decode,'tool_actions':self.tool_actions,'model_calls':self.model_calls,
                    'major_count':self.milestones.count if self.milestones else 0,
                    'active_subagents':len(self.subagents),'phase_started':self.phase_started,
                    'live_dashboard':self.live_dashboard.snapshot(),
                    'transcript':self.transcript,'transcript_status':self.transcript_status,'source_view':self.source_view,
                    'desktop_frame':self.desktop_frame,'visuals':list(self.visuals),
                    'speaking':bool(self.speech and self.speech.play_active),'barge_enabled':self.barge_enabled,
                    'approval':self.approval_request['public'] if self.approval_request else None,
                    'draft_url':('/preview/'+self.preview_token+'/_draft' if self.busy and
                        '<body' in self.draft.lower() and '</style>' in self.draft.lower() else ''),
                    'events':[e for e in self.events if e['id']>after and (not compact or
                        e['kind'] in ('user','answer','notice','workspace') or
                        (e['kind'] in ('tool_start','tool_result') and e['data'].get('name') in MILESTONES))]}
    def submit(self,text,source='text',checkpoint=None,request_id=None):
        if not isinstance(text,str) or not text.strip() or len(text)>12000:
            raise ValueError('Enter a request of up to 12000 characters.')
        text=text.strip()
        # Handle controls immediately, even while a model task is running.
        # The voice refresh callback may need the hub lock.
        if not checkpoint:
            from jarvis_freefall import control_command
            if control_command(text):
                answer=self.freefall_control(text)
                if answer is not None:
                    with self.lock:
                        job=self._task_control_result(text,source,request_id,answer)
                    if self.response_overlay and source!='phone':
                        self.response_overlay.publish(answer)
                    return job
        with self.lock:
            if self.engine=='error':raise ValueError('Model unavailable. Check the terminal and restart Jarvis.')
            if self.freefall and self.freefall.enabled and not checkpoint:
                handled=self._freefall_submission(text,source,request_id)
                if handled is not None:return handled
            if self.busy:
                if not self.current_job or not self.current_job.stop_requested:
                    raise ValueError('Jarvis is working on another request.')
                if self.pending_job:raise ValueError('A new prompt is already waiting.')
                job=Job(text,source);job.request_id=request_id;job.checkpoint=checkpoint
                self.pending_job=job
                self.event('notice',{'text':'New prompt queued while the previous task stops.'})
                return job
            if self.recovery and source!='recovery':
                if self.prepared:clear_active(self.prepared[2],self.recovery['checkpoint'])
                self.recovery=None
            job=Job(text,source)
            job.request_id=request_id
            job.checkpoint=checkpoint
            self._start_job(job)
            return job

    def _freefall_submission(self,text,source,request_id):
        from jarvis_freefall import control_command
        from jarvis_freefall_conversation import clean_lead,task_intent
        if control_command(text):return None
        intent,body=task_intent(text)
        if clean_lead(text).strip(' .!?').lower() in ('continue','keep going','go ahead'):
            if self.busy:return self._task_control_result(text,source,request_id,'Continuing the current task.')
            if self.task_paused and self.task_queue:intent='resume'
        if intent=='status':
            if self.current_job:
                answer='Current task: '+self.current_job.text+'. '+self.stage+'.'
            else:answer='No foreground task is running.'
            if self.background_jobs:answer+=f' {len(self.background_jobs)} background task(s) running.'
            if self.task_queue:answer+=f' {len(self.task_queue)} task(s) queued.'
            if self.task_paused:answer+=' The queue is paused.'
            return self._task_control_result(text,source,request_id,answer)
        if intent=='stop':
            if self.busy or self.background_jobs:self.stop_task()
            return self._task_control_result(text,source,request_id,
                'Stopping the current task. Queue paused.' if self.busy or self.background_jobs else 'No task is running.')
        if intent=='resume':
            self.resume_task_queue()
            return self._task_control_result(text,source,request_id,'Queue resumed.')
        if not self.busy:
            if intent in ('queue','parallel','replace'):
                job=Job(body,source);job.request_id=request_id
                self._start_job(job);return job
            return None
        if len(self.task_queue)>=16 and intent!='replace' and not (
                intent=='parallel' and len(self.background_jobs)<2):
            raise ValueError('The Freefall task queue is full.')
        job=Job(body if intent!='default' else text,source);job.request_id=request_id
        if self.chats:job.chat_id=self.chats.active()
        self._acknowledge_task(job)
        if intent=='parallel' and len(self.background_jobs)<2:
            self._start_background(job)
        else:
            if intent=='replace' and self.current_job:
                job.previous_goal=self.current_job.text
                job.priority=True
                self.current_job.stop_requested=True
                self.current_job.suppress_overlay=True
                self.current_job.cancel.set()
                if self.speech:self.speech.begin(False)
                self.task_queue.appendleft(job)
                self.event('notice',{'text':'Changing the current task.'})
            else:
                self.task_queue.append(job)
                self.event('notice',{'text':'Task queued.'})
        if source in ('native','browser') and self.speech and self.speak_replies:
            generation=self.speech.begin(True)
            if self.current_job:self.current_job.speech_generation=generation
        return job

    def _acknowledge_task(self,job):
        if job.acknowledged:return
        job.acknowledged=True
        from jarvis_freefall_tasks import trace_event
        trace_event(self,job,'received');trace_event(self,job,'acknowledged')

    def _task_control_result(self,text,source,request_id,answer):
        job=Job(text,source);job.request_id=request_id
        job.result={'status':'completed','answer':answer}
        if self.chats:
            job.chat_id=self.chats.active()
            job.turn_id=self.chats.begin(job.chat_id,text,source)
            self.chats.finish(job.turn_id,job.result);self.chat_revision+=1
        self.event('answer',{'text':answer,'status':'completed','source':source,'chat_id':job.chat_id,
                             'turn_id':job.turn_id,'request_id':request_id})
        if source=='native' and self.speech and self.speak_replies:
            generation=self.speech.begin(False);self.speech.reply(answer,generation)
            if self.current_job:self.current_job.speech_generation=generation
        job.done.set()
        return job

    def _start_background(self,job):
        job.background=True;job.is_freefall=True;job.stage='Starting'
        if self.chats:
            job.chat_id=self.chats.active()
            job.turn_id=self.chats.begin(job.chat_id,job.text,job.source)
            job.history=self.chats.context(job.chat_id,exclude=job.turn_id,query=job.text)
            self.chat_revision+=1
        self.background_jobs[job.id]=job
        self.event('notice',{'text':'Background task started.'})
        self.jobs.put(job)
        self.refresh_overlay()

    def finish_background(self,job,result):
        with self.lock:
            if job.stop_requested:result={'status':'cancelled','answer':'Stopped.'}
            job.result=result
            if self.chats and job.turn_id is not None:
                self.chats.finish(job.turn_id,result);self.chat_revision+=1
            self.event('answer',{'text':str(result.get('answer','')),'status':result.get('status','incomplete'),
                'source':job.source,'chat_id':job.chat_id,'turn_id':job.turn_id,'request_id':job.request_id,
                'background':True})
            self.background_jobs.pop(job.id,None);job.done.set()
            if not self.busy:
                self.stage='Idle'
                if job.source!='phone':
                    if self.response_overlay:self.response_overlay.publish(result.get('answer',''))
                    if self.speech and self.speak_replies and job.source in ('native','browser'):
                        generation=self.speech.begin(False)
                        self.speech.reply(result.get('answer',''),generation)
            self._next_freefall_task()
            self.state()
            self.refresh_overlay()

    def _next_freefall_task(self):
        if (not self.busy and self.task_queue and
                (not self.task_paused or (self.task_queue[0].priority and self.freefall and self.freefall.enabled))):
            self._start_job(self.task_queue.popleft())

    def resume_task_queue(self):
        with self.lock:
            self.task_paused=False
            self._next_freefall_task()
            self.event('notice',{'text':'Freefall queue resumed.'})

    def launch_freefall(self,api,job):
        from jarvis_freefall_tasks import run_job
        def work():
            try:run_job(self,api,job)
            finally:
                with self.lock:self.task_threads.discard(threading.current_thread())
        thread=threading.Thread(target=work,name='jarvis-freefall-task',daemon=True)
        with self.lock:self.task_threads.add(thread)
        thread.start()

    def wait_freefall(self):
        with self.lock:threads=list(self.task_threads)
        for thread in threads:thread.join(timeout=5)

    def _start_job(self,job):
        with self.lock:
            text,source,checkpoint=job.text,job.source,job.checkpoint
            if self.chats:
                resumed=self.chats.resume_turn(text,checkpoint) if source=='recovery' and checkpoint else None
                if resumed:
                    job.chat_id,job.turn_id=resumed
                    self.chats.select(job.chat_id);self.chats.mark_running(job.turn_id)
                    self.chat_id=job.chat_id
                else:
                    job.chat_id=job.chat_id or self.chats.active()
                    job.turn_id=self.chats.begin(job.chat_id,text,source)
                job.history=self.chats.context(job.chat_id,exclude=job.turn_id,query=text)
                self.chat_revision+=1
            self.busy=True;self.started=time.time();self.stage='Request received'
            self.live_dashboard.start()
            self.tool_actions=0;self.model_calls=0;self.subagents.clear();self.phase_started=self.started
            job.checkpoint=checkpoint;self.current_job=job
            job.progress_started=time.monotonic();job.last_progress_spoken=0.;job.progress_updates_spoken=set()
            from jarvis_freefall import control_command
            job.is_freefall=bool(self.freefall and self.freefall.enabled and not checkpoint and not control_command(text))
            if job.is_freefall:self._acknowledge_task(job)
            if self.speech and source not in ('recovery','phone'):
                job.speech_generation=self.speech.begin(self.speak_replies and source!='text' and
                    (self.ack_enabled or job.is_freefall))
            self.session_total+=self.turn_tokens;self.turn_tokens=0
            self.metrics={'tokens':0,'seconds':0};self.total_tokens=0
            self.draft='';self.preview=None;self.transcript='';self.transcript_status='';self.source_view=None;self.desktop_frame=None
            if not (self.freefall and source=='native'):
                self.event('user',{'text':text,'source':source,'chat_id':job.chat_id,'turn_id':job.turn_id})
            if self.response_overlay and source!='phone':
                begin=getattr(self.response_overlay,'begin_reply',None)
                if begin:begin()
            self.state();self.jobs.put(job)
            self.refresh_overlay()
    def finish(self,job,result):
        with self.lock:
            if job.stop_requested:result={'status':'cancelled','answer':'Stopped.'}
            result={**result,'answer':plain_response(result.get('answer',''))}
            job.result=result
            status=result.get('status','incomplete')
            self.live_dashboard.finish('completed' if status in ('verified','completed','completed_unverified') else status)
            if self.chats and job.turn_id is not None:
                self.chats.finish(job.turn_id,result);self.chat_revision+=1
            if self.milestones and self.tool_actions:
                self.milestones.finish(job.text,result.get('status','incomplete'))
            document=job.last_document
            path=result.get('preview_path') or result.get('dashboard_path')
            preview_url=(document['url'] if document and document['path']==path
                         and status in ('verified','completed','completed_unverified') else None)
            self.event('answer',{'text':str(result.get('answer','')),'status':result.get('status','incomplete'),
                                 'source':job.source,'checkpoint':result.get('checkpoint',''),
                                 'chat_id':job.chat_id,'turn_id':job.turn_id,'request_id':job.request_id,
                                 'preview_url':preview_url,
                                 'dashboard_url':preview_url if result.get('dashboard_path') else None})
            if preview_url and job.source=='native' and getattr(self,'desktop_url',None):
                threading.Thread(target=webbrowser.open_new_tab,
                    args=(self.desktop_url.rstrip('/')+preview_url,),daemon=True).start()
            if self.response_overlay and job.source!='phone' and not getattr(job,'suppress_overlay',False):
                self.response_overlay.publish(result.get('answer',''))
                if job.source=='native' and not (self.freefall and self.freefall.enabled):
                    print('JARVIS:',result.get('answer',''),flush=True)
            if (self.speech and self.speak_replies and not job.stop_requested and not getattr(job,'suppress_overlay',False)
                    and (self.freefall or job.source in ('native','browser'))):
                answer=str(result.get('answer',''))
                prefix=getattr(job,'spoken_prefix','')
                if prefix:
                    from jarvis_speech_output import speech_text
                    normalized=speech_text(answer)
                    answer=normalized[len(prefix):].strip() if normalized.startswith(prefix) else ''
                if result.get('status')=='incomplete':answer='The response is incomplete. '+answer
                if answer:self.speech.reply(answer,job.speech_generation)
            self.busy=False;self.stage='Idle';self.level=0;self.current_job=None
            self.state();job.done.set()
            self.subagents.clear();self.phase_started=None
            if self.pending_job:
                pending,self.pending_job=self.pending_job,None
                try:self._start_job(pending)
                except (ValueError,OSError,sqlite3.Error) as exc:
                    pending.result={'status':'incomplete','answer':str(exc)};pending.done.set()
                    self.event('notice',{'text':'Could not start the new prompt: '+str(exc)})
            else:self._next_freefall_task()

    def interrupt_for_mode(self,text):
        """Allow an explicit mode switch to interrupt work from the command center."""
        if not self.freefall or not isinstance(text,str) or len(text)>12000:return None
        from jarvis_freefall import control_command
        if control_command(text) not in ('freefall_on','freefall_off','freefall_status'):return None
        with self.lock:
            if not self.busy:return None
        # Mode changes can also refresh the voice host. Do that without holding
        # the hub lock, which the voice controller may need while switching.
        return self.freefall_control(text)

    def freefall_control(self,text):
        from jarvis_freefall import control_command
        command=control_command(text)
        if not command:return None
        if not self.freefall:
            if command in ('freefall_on','freefall_off','freefall_status','freefall_clarify'):
                return 'Freefall is unavailable in this session. Start JARVIS with start_jarvis.ps1.'
            return None
        if command=='freefall_on' and self.engine=='error':
            return 'Freefall cannot start while the model is unavailable. Check the JARVIS terminal and restart.'
        if command=='clarify':
            return 'Which should I change? Say Freefall on, Freefall off, voice on, or voice off.'
        if command in ('mic_on','mic_off'):
            return self.set_mic_muted(command=='mic_off')
        changed=False
        with self.lock:
            if command in ('voice_on','voice_off'):
                if command=='voice_on' and not self.speech:return 'Voice output is unavailable.'
                self.speak_replies=command=='voice_on'
                self.voice_preference=self.speak_replies
                if not self.speak_replies and self.speech:self.speech.begin(False)
                answer='Voice output is on.' if self.speak_replies else 'Voice output is off.'
            else:
                previous=self.freefall.enabled
                answer=self.freefall.control(text)
                changed=previous!=self.freefall.enabled
                if changed:
                    self.voice_mode='conversation' if self.freefall.enabled else 'wake'
                if (command=='freefall_on' and changed and self.current_job and
                        control_command(self.current_job.text)!='freefall_on'):
                    self.current_job.suppress_overlay=True
                    self.stop_task()
                if command=='freefall_off' and self.current_job and getattr(self.current_job,'is_freefall',False):
                    self.current_job.suppress_overlay=True
                    self.stop_task(all_tasks=True)
                if command=='freefall_off' and self.background_jobs:
                    for job in self.background_jobs.values():
                        job.stop_requested=True;job.cancel.set()
                    self.task_paused=True
                if command=='freefall_off' and self.task_queue:self.task_paused=True
            self.event('state',{'engine':self.engine,'voice':self.voice,'busy':self.busy})
        self.refresh_overlay()
        if changed and self.mode_changed:self.mode_changed()
        return answer

    def refresh_overlay(self):
        refresh=getattr(self.response_overlay,'refresh',None)
        if refresh:refresh()

    def set_mic_muted(self,muted):
        if not self.mic_control:return 'Microphone control is unavailable.'
        with self.lock:
            self.mic_muted=bool(muted)
        self.refresh_overlay()
        def apply():
            with self.mic_lock:
                with self.lock:
                    if self.mic_muted!=bool(muted):return
                self.mic_control(bool(muted))
        threading.Thread(target=apply,daemon=True).start()
        return 'Microphone muted.' if muted else 'Microphone unmuted.'

    def present_control(self,text):
        generation=None
        with self.lock:
            self.event('answer',{'text':text,'status':'completed','source':'native'})
            if self.response_overlay:self.response_overlay.publish(text)
            if not (self.freefall and self.freefall.enabled):print('JARVIS:',text,flush=True)
            if self.speech and self.speak_replies:
                generation=self.speech.begin(False)
                self.speech.reply(text,generation)
        if generation is not None and self.freefall and self.freefall.enabled and self.mode_changed:
            self.mode_changed()
        return generation

    def stop_task(self,all_tasks=False):
        with self.lock:
            if not self.current_job and not self.background_jobs and not self.task_queue:
                raise ValueError('No task is running')
            if self.freefall and self.freefall.enabled:
                self.task_paused=True
                for queued in self.task_queue:queued.priority=False
            targets=([self.current_job,*self.background_jobs.values()] if all_tasks else
                     [self.current_job or next(iter(self.background_jobs.values()),None)])
            for job in targets:
                if job:
                    job.stop_requested=True;job.cancel.discard_on_stop=True;job.cancel.set()
            self.stage='Stopping'
            self.live_dashboard.transition('stopping',self.stage)
            if self.speech:self.speech.begin(False)
            self.event('phase',{'name':self.stage})
            self.refresh_overlay()

    def cancel_task(self,ident):
        with self.lock:
            for job in self.task_queue:
                if job.id==ident:
                    self.task_queue.remove(job);job.cancel.set()
                    job.result={'status':'cancelled','answer':'Queued task removed.'};job.done.set()
                    self.event('notice',{'text':'Queued task removed.'})
                    self.event('answer',{'text':job.result['answer'],'status':'cancelled',
                        'source':job.source,'chat_id':job.chat_id,'request_id':job.request_id})
                    return
            job=self.background_jobs.get(ident)
            if not job:raise ValueError('Task not found')
            job.stop_requested=True;job.cancel.set()
            self.event('notice',{'text':'Stopping background task.'})

    def shutdown(self):
        with self.lock:
            if self.current_job:self.current_job.cancel.set()
            for job in self.background_jobs.values():job.cancel.set()
            self.stop.set()

    def overlay_activity(self):
        job=self.current_job
        activity=getattr(self.response_overlay,'activity',None)
        if activity and job and job.source!='phone' and not getattr(job,'suppress_overlay',False):
            activity(self.stage,self.metrics)

    def _speak_progress(self,job,kind,data):
        if (self.progress_updates=='off' or not self.speak_replies or not job or
                job.source not in ('native','browser')):return
        now=time.monotonic()
        wait=5 if self.progress_updates=='detailed' else 8
        cooldown=7 if self.progress_updates=='detailed' else 12
        last=getattr(job,'last_progress_spoken',0)
        if now-getattr(job,'progress_started',now)<wait or (last and now-last<cooldown):return
        tools={
            'desktop_inspect':('desktop','I’m checking the app on your screen.'),
            'desktop_look':('desktop','I’m checking the app on your screen.'),
            'desktop_action':('desktop','I’m carrying out the screen actions now.'),
            'desktop_query':('desktop','I’m checking the app on your screen.'),
            'desktop_control':('desktop','I’m carrying out the screen actions now.'),
            'desktop_read_text':('desktop','I’m reading the current screen.'),
            'desktop_fill_fields':('desktop','I’m entering the requested information.'),
            'desktop_wait':('desktop','I’m waiting for the app to finish.'),
            'desktop_windows':('desktop','I’m checking the open windows.'),
            'open_url':('web','I’m opening the requested page.'),
            'web_search':('web','I’m checking the web sources now.'),
            'web_fetch':('web','I’m reading the relevant source.'),
            'run_command':('command','I’m running the requested command.'),
            'run_powershell':('command','I’m running the requested command.'),
            'write_file':('edit','I’m applying the requested changes.'),
            'write_files':('edit','I’m applying the requested changes.'),
            'edit_file':('edit','I’m applying the requested changes.'),
            'verify':('verify','I’m checking that the result works.'),
        }
        phrase=None;category=None
        if kind=='tool_start':category,phrase=tools.get(str(data.get('name','')),(None,None))
        elif kind=='phase':
            stage=str(data.get('name','')).lower()
            if 'approval' in stage:category,phrase='approval','I need your approval before I continue.'
            elif 'verif' in stage or 'checking changes' in stage:
                category,phrase='verify','I’m checking that the result works.'
        if not phrase:return
        spoken=getattr(job,'progress_updates_spoken',set())
        limit=4 if self.progress_updates=='detailed' else 2
        if category in spoken or len(spoken)>=limit:return
        spoken.add(category);job.progress_updates_spoken=spoken;job.last_progress_spoken=now
        if self.speech and job.speech_generation is not None:self.speech.reply(phrase,job.speech_generation)
        self.event('progress_update',{'text':phrase,'stage':self.stage})

    def progress(self,kind,data):
        with self.lock:
            if self.current_job and self.current_job.stop_requested:return
            if kind in ('freefall_chat_delta','assistant_delta'):
                job=self.current_job
                if not job:return
                text=str(data.get('text',''))
                if self.response_overlay and job.source!='phone':self.response_overlay.publish(text)
                if (self.speech and self.speak_replies and job.source in ('native','browser')
                        and job.speech_generation is not None and not getattr(job,'spoken_prefix','')):
                    from jarvis_speech_output import stable_first_phrase
                    phrase=stable_first_phrase(text)
                    if phrase:
                        job.spoken_prefix=phrase
                        self.speech.reply(phrase,job.speech_generation)
                return
            previous_stage=self.stage
            self.live_dashboard.event(kind,data)
            if kind=='visual':
                item=dict(data)
                if self.current_job:
                    item.update(turn_id=getattr(self.current_job,'turn_id',None),
                                chat_id=getattr(self.current_job,'chat_id',None))
                    if self.chats and item.get('turn_id') is not None:
                        try:self.chats.add_visual(item['turn_id'],item)
                        except (sqlite3.Error,OSError,ValueError):
                            self.event('notice',{'text':'Could not save this visual to chat history.'})
                item['id']=self.seq+1
                item=self.visual_link(item)
                self.visuals.append(item)
                if self.current_job and item.get('kind')=='document':
                    self.current_job.last_document=item
            if self.milestones and kind=='tool_result':
                self.milestones.record(kind,data,self.current_job.text if self.current_job else '')
            if kind=='model_metrics':
                tokens=max(0,int(data.get('tokens',0)))
                if data.get('final') and self.operation_log:
                    from jarvis_speed_log import append_completed
                    append_completed(self.operation_log.with_name('speed-metrics.jsonl'),data,self.profile)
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
                self.overlay_activity()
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
            elif kind=='model_first_token':self.stage='Generating response'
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
                from jarvis_intent import app_preview_request,dashboard_delivery
                task=self.current_job.text if self.current_job else ''
                testing_app=app_preview_request(task) and not dashboard_delivery(task)
                path=str(data.get('target',''))
                if not testing_app and path.lower().endswith(('.html','.htm')) and not str(data.get('result','')).startswith('ERROR'):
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
            if self.stage!=previous_stage:
                self.phase_started=time.time()
                self._speak_progress(self.current_job,kind,data)
            if self.stage!=previous_stage or kind=='model_start':self.overlay_activity()
            self.event(kind,data)

    def visual_link(self,item):
        item=dict(item)
        if item.get('kind')=='document':
            item['url']='/preview/'+self.preview_token+'/'+quote(item['path'],safe='/')+'?v='+str(item['id'])
        return item

    def set_freefall_autonomous(self,enabled):
        with self.lock:
            if not self.freefall:raise ValueError('Freefall is unavailable')
            self.freefall.set_autonomous(enabled)
            if enabled and self.approval_request and self.approval_request.get('freefall'):
                self.approval_request['allowed']=True;self.approval_request['event'].set()
            self.event('notice',{'text':'Freefall control mode changed to '+
                ('autonomous.' if enabled else 'supervised.')})
            self.event('state',{'engine':self.engine,'voice':self.voice,'busy':self.busy})

    def approve_freefall(self,server,tool,arguments,cancel,timeout=None):
        return self.approve_external(server,tool,arguments,cancel,timeout=timeout,freefall=True)

    def approve_external(self,server,tool,arguments,cancel,timeout=None,*,freefall=False):
        request={'public':{'id':secrets.token_urlsafe(16),'server':server,'tool':tool,
                           'arguments':arguments},'event':threading.Event(),'allowed':False,'freefall':freefall}
        with self.lock:
            if cancel.is_set() or self.stop.is_set():return False
            if (freefall and self.freefall and self.freefall.enabled and
                    getattr(self.freefall,'autonomous',False)):
                self.event('notice',{'text':'Freefall authorized '+str(tool)+' in autonomous mode.'})
                return True
            if self.approval_request:return False
            self.approval_request=request
            self.stage='Waiting for approval: '+tool
            self.live_dashboard.transition('approval',self.stage)
            self.phase_started=time.time()
            self.event('phase',{'name':self.stage})
            self.event('notice',{'text':'Approval required for '+tool+'. Review the approval window.'})
            if self.response_overlay:self.response_overlay.confirm(request['public'])
        try:
            deadline=time.monotonic()+timeout if timeout else None
            while not request['event'].wait(.1):
                if cancel.is_set() or self.stop.is_set() or (deadline and time.monotonic()>=deadline):return False
            return request['allowed'] and not cancel.is_set()
        finally:
            with self.lock:
                if self.approval_request is request:self.approval_request=None
                if self.response_overlay:self.response_overlay.clear_confirm(request['public']['id'])
                self.stage='Approved action' if request['allowed'] else 'Approval closed'
                self.phase_started=time.time()
    def decide_external(self,id,allowed):
        with self.lock:
            request=self.approval_request
            if not request or not hmac.compare_digest(request['public']['id'],str(id)):
                raise ValueError('Approval request has expired')
            if type(allowed) is not bool:raise ValueError('Invalid approval decision')
            request['allowed']=allowed;request['event'].set()
    def live_transcript(self,text):
        with self.lock:self.transcript='' if self.freefall else str(text)[:12000]
    def audio_level(self,level):
        with self.lock:
            self.level=max(0,min(1,float(level)))
            now=time.monotonic()
            if (self.response_overlay and self.freefall and self.freefall.enabled
                    and now-self.last_overlay_level>.2):
                self.last_overlay_level=now
                self.response_overlay.level(self.level)


class NativeVoice:
    def __init__(self,hub,args,factory=None):
        self.hub=hub;self.args=args
        self.factory=factory or (lambda *values:make_voice(args.root,*values))
        self.lock=threading.Lock();self.cancel=None;self.voice=None;self.info=None;self.worker=None
    def mode(self,enabled,once=False,manual=False):
        once=once or manual
        with self.lock:
            self.hub.mic_muted=not enabled
            if self.cancel:self.cancel.set()
            previous=self.voice;old_worker=self.worker
            reuse=bool(enabled and previous and self.info and old_worker and
                       old_worker.is_alive() and callable(getattr(previous,'interrupt',None)))
            self.voice=previous if reuse else None
            if not reuse:self.info=None
            cancel=threading.Event() if enabled else None
            self.cancel=cancel
            self.hub.voice_mode='manual' if enabled and manual else 'push' if enabled and once else 'wake'
            with self.hub.lock:self.hub.audio_health=''
            self.hub.audio_level(0)
            self.hub.state(voice='starting' if enabled else 'off')
            self.hub.refresh_overlay()
        if reuse:
            try:previous.interrupt()
            except (VoiceError,OSError,ValueError):
                reuse=False
                with self.lock:self.voice=None;self.info=None
        if previous and not reuse:
            try:previous.close()
            except (OSError,ValueError):pass
        if cancel:
            worker=threading.Thread(target=self._supervise,args=(cancel,once,previous if reuse else None,
                                    old_worker if reuse else None,manual),daemon=True)
            with self.lock:self.worker=worker
            worker.start()
    def arm_barge(self):
        with self.lock:voice=self.voice;cancel=self.cancel
        if voice and cancel and not cancel.is_set() and callable(getattr(voice,'arm_followup',None)):
            try:voice.arm_followup()
            except (VoiceError,OSError,ValueError):pass
    def refresh_listening(self):
        with self.lock:voice=self.voice;cancel=self.cancel
        if (not cancel or cancel.is_set()) and not self.hub.mic_muted:
            self.mode(True)
            return
        if voice and cancel and not cancel.is_set() and callable(getattr(voice,'interrupt',None)):
            try:voice.interrupt()
            except (VoiceError,OSError,ValueError):pass
    def finish_listening(self):
        with self.lock:
            voice=self.voice
            if self.hub.voice!='hearing' or not callable(getattr(voice,'finish_listening',None)):
                raise ValueError('No active speech capture')
            voice.finish_listening()
    def _state(self,cancel,state):
        with self.lock:
            if self.cancel is cancel and not cancel.is_set():
                if state=='off':self.hub.mic_muted=True
                self.hub.state(voice=state)
    def _supervise(self,cancel,once=False,reuse=None,previous_worker=None,manual=False):
        delay=1;notified=False
        while not cancel.is_set() and not self.hub.stop.is_set():
            error=self._run(cancel,once,reuse,previous_worker,manual)
            reuse=previous_worker=None
            if not error or cancel.is_set():return
            if not notified:
                self.hub.event('notice',{'text':'Voice interrupted: '+error})
                if self.hub.response_overlay:
                    self.hub.response_overlay.publish('Microphone input could not start. Retrying. '+error)
                notified=True
            if self.args.voice_required:
                self._state(cancel,'error');self.hub.stop.set();return
            if once and self.hub.voice_mode!='wake':
                self._state(cancel,'error');return
            once=manual=False
            with self.hub.lock:self.hub.audio_health='reconnecting'
            self._state(cancel,'starting')
            if cancel.wait(delay):return
            delay=min(8,delay*2)
    def _run(self,cancel,once=False,reuse=None,previous_worker=None,manual=False):
        voice=reuse
        try:
            if previous_worker:previous_worker.join()
            if cancel.is_set():return
            a=self.args
            if not voice:voice=self.factory(a.wake_word,a.culture,a.voice_name,a.confidence)
            with self.lock:
                if cancel.is_set():return
                self.voice=voice
            if callable(getattr(voice,'set_audio_handler',None)):
                def audio_event(event):
                    if cancel.is_set():return
                    if event.get('event')=='level':self.hub.audio_level(event.get('level',0))
                    else:
                        with self.hub.lock:self.hub.audio_health=event.get('status','')
                        self.hub.audio_diagnostic('health',{'status':event.get('status','')})
                voice.set_audio_handler(audio_event)
            info=self.info if reuse else voice.start()
            if cancel.is_set():return
            with self.lock:self.info=info
            self.hub.state(backend=' / '.join(filter(None,(info.get('backend'),info.get('voice')))) or 'Windows speech')
            self._state(cancel,'hearing' if once else 'listening')
            from jarvis_freefall_conversation import DirectedSpeech
            speech_filter=DirectedSpeech();addressed=False
            def on_event(event):
                nonlocal addressed
                kind=event.get('event')
                if kind=='addressed':addressed=True
                if kind=='level':self.hub.audio_level(event.get('level',0))
                elif kind=='transcript':self.hub.live_transcript(event.get('text',''))
                elif kind=='capture_metrics':self.hub.audio_diagnostic('capture',event)
                elif kind=='transcript_status':
                    with self.hub.lock:self.hub.transcript_status=event.get('status','')
                    if event.get('status')=='unavailable':self.hub.audio_diagnostic('health',{'status':'unavailable'})
                elif kind=='listening_ready':
                    self.hub.live_transcript('');self._state(cancel,'waiting')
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
                    self.hub.audio_diagnostic('health',{'status':'wake_rejected'})
                    self.hub.live_transcript('');self._state(cancel,'listening')
            while not cancel.is_set() and not self.hub.stop.is_set():
                conversation=bool(self.hub.freefall and self.hub.freefall.enabled)
                if conversation and not once:
                    if self.hub.speak_replies and self.hub.speech and not self.hub.barge_enabled:
                        self.hub.speech.wait_idle(self.hub.speech.generation,cancel)
                        if cancel.is_set():break
                        if callable(getattr(voice,'discard_pending',None)):voice.discard_pending()
                    listen=getattr(voice,'listen_conversation',None)
                    if not listen:raise VoiceError('Freefall requires the local neural voice host.')
                    self.hub.voice_mode='conversation'
                else:
                    listen=voice.listen
                    self.hub.voice_mode='manual' if manual else 'push' if once else 'wake'
                addressed=False
                command=(voice.listen_manual(on_event=on_event) if manual
                         else voice.listen_once(on_event=on_event) if once else listen(on_event=on_event))
                if cancel.is_set():break
                if not command:
                    self.hub.live_transcript('')
                    if manual:
                        manual=once=False;self.hub.voice_mode='wake'
                        self._state(cancel,'listening');continue
                    if once:self._state(cancel,'off');break
                    self._state(cancel,'listening');continue
                if conversation and not once:
                    from jarvis_freefall import control_command
                    with self.hub.lock:
                        approval=bool(self.hub.approval_request)
                        active=self.hub.busy or bool(self.hub.background_jobs)
                    if not control_command(command) and not speech_filter.accepts(
                            command,addressed=addressed,busy=active,approval=approval):
                        self.hub.audio_diagnostic('filtered',{'status':'ambient'})
                        self._state(cancel,'listening');continue
                if self.hub.freefall:
                    with self.hub.lock:
                        approval=self.hub.approval_request
                    decision=command.lower().strip(' .!?')
                    if approval and decision in ('yes','approve','allow','no','deny','cancel'):
                        try:self.hub.decide_external(approval['public']['id'],decision in ('yes','approve','allow'))
                        except ValueError:pass
                        self._state(cancel,'listening');continue
                    answer=self.hub.freefall_control(command)
                    if answer:
                        generation=self.hub.present_control(answer)
                        if generation is not None and self.hub.speech:
                            self.hub.speech.wait_idle(generation,cancel)
                        self._state(cancel,'listening');continue
                if command.lower().strip(' .!?') in ('stop listening','quit','exit','goodbye'):
                    self.hub.live_transcript('');self._state(cancel,'off');break
                if conversation and not once:
                    try:self.hub.submit(command,'native')
                    except ValueError as exc:self.hub.present_control('Request could not start. '+str(exc))
                    self._state(cancel,'listening')
                    continue
                while self.hub.busy and not cancel.is_set() and not self.hub.stop.is_set():
                    cancel.wait(.1)
                if cancel.is_set() or self.hub.stop.is_set():break
                try:job=self.hub.submit(command,'native')
                except ValueError:
                    self.hub.live_transcript('');self._state(cancel,'listening');continue
                if once:
                    while not job.done.wait(.2):
                        if cancel.is_set() or self.hub.stop.is_set():return
                    if manual:
                        manual=once=False;self.hub.voice_mode='wake'
                        self._state(cancel,'listening');continue
                    self._state(cancel,'off');break
                if self.hub.freefall and not self.hub.speak_replies:
                    self._state(cancel,'listening')
                else:
                    self._state(cancel,'working')
                    while not job.done.wait(.2):
                        if cancel.is_set() or self.hub.stop.is_set():return
                    if conversation and self.hub.speech and self.hub.speak_replies:
                        generation=job.speech_generation
                        if generation is not None:self.hub.speech.wait_idle(generation,cancel)
                    self._state(cancel,'listening')
        except (RuntimeError,OSError,ValueError) as exc:
            if not cancel.is_set():return str(exc) or type(exc).__name__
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


class MobileService:
    """A separate, opt-in LAN listener. Pairing credentials stay on loopback."""
    def __init__(self,hub,voice,speaker,port,address=None):
        from jarvis_mobile_enrollment import EnrollmentService
        self.hub=hub;self.voice=voice;self.speaker=speaker;self.port=port;self.address=address
        self.lock=threading.RLock();self.server=None;self.thread=None;self.access=None
        self.tls=None;self.secure=False
        self.enrollment=EnrollmentService()

    def _info(self):
        info={'enabled':bool(self.server),'url':None,'https':bool(self.server and self.secure),
              'certificate_sha256':self.tls['fingerprint'] if self.tls else None,
              'enrollment_url':self.enrollment.info()}
        if not self.server:return info
        host,port=self.server.server_address[:2];token=self.access.pending()
        scheme='https' if self.secure else 'http'
        info['url']=f'{scheme}://{host}:{port}/?pair={token}' if token else None
        return info

    def info(self):
        with self.lock:return self._info()

    def start(self,new_code=False):
        from jarvis_mobile import MobileAccess,mobile_address
        from jarvis_mobile_tls import certificate_info,tls_context
        with self.lock:
            if not self.server:
                host=mobile_address(self.address)
                self.tls=certificate_info(host)
                self.secure=bool(self.tls and (self.tls['folder']/'enabled').is_file())
                context=tls_context(self.tls) if self.secure else None
                access=MobileAccess(secure=self.secure)
                server=LocalServer((host,self.port),handler_for(self.hub,self.voice,self.speaker,access))
                if context:
                    try:
                        server.socket=context.wrap_socket(server.socket,server_side=True,do_handshake_on_connect=False)
                        server.secure=True
                    except Exception:
                        server.server_close();raise
                thread=threading.Thread(target=server.serve_forever,name='jarvis-mobile',daemon=True)
                thread.start();self.server=server;self.thread=thread;self.access=access
            elif new_code:self.access.renew()
            return self._info()

    def setup_tls(self):
        from jarvis_mobile import mobile_address
        from jarvis_mobile_tls import prepare_tls
        with self.lock:
            host=self.server.server_address[0] if self.server else mobile_address(self.address)
            self.tls=prepare_tls(host)
            return self._info()

    def certificate(self):
        with self.lock:
            if not self.tls:raise ValueError('Set up phone HTTPS first')
            return (self.tls['folder']/'ca.cer').read_bytes()

    def start_enrollment(self):
        from jarvis_mobile import mobile_address
        with self.lock:
            if not self.tls:raise ValueError('Set up phone HTTPS first')
            host=self.server.server_address[0] if self.server else mobile_address(self.address)
            if self.tls['host']!=host:raise ValueError('Network address changed. Set up HTTPS again.')
            self.enrollment.start(host,self.port+1 if 0<self.port<65535 else 0,self.certificate())
            return self._info()

    def stop_enrollment(self):
        with self.lock:
            self.enrollment.stop()
            return self._info()

    def set_https(self,enabled):
        from jarvis_mobile import mobile_address
        from jarvis_mobile_tls import tls_context
        with self.lock:
            if not self.tls:raise ValueError('Set up phone HTTPS first')
            host=self.server.server_address[0] if self.server else mobile_address(self.address)
            if self.tls['host']!=host:raise ValueError('Network address changed. Set up HTTPS again.')
            marker=self.tls['folder']/'enabled'
            if enabled:tls_context(self.tls)
            if marker.exists():marker.unlink()
            if enabled:marker.touch()
            self.stop()
            return self.start()

    def stop(self):
        with self.lock:
            self.enrollment.stop()
            if self.server:
                self.access.revoke()
                self.server.shutdown();self.server.server_close();self.thread.join(timeout=2)
                self.server=None;self.thread=None;self.access=None
            return self._info()


def handler_for(hub,voice,speaker=None,mobile=None):
    class Handler(BaseHTTPRequestHandler):
        server_version='JarvisLocal/1'
        def setup(self):
            self.request.settimeout(30)
            super().setup()
        def log_message(self,*args):pass
        def valid_host(self):
            port=self.server.server_address[1]
            if mobile:return self.headers.get('Host','')==f'{self.server.server_address[0]}:{port}'
            return self.headers.get('Host','') in (f'127.0.0.1:{port}',f'localhost:{port}')
        def send(self,status,body,content_type='application/json; charset=utf-8',preview=False):
            if not isinstance(body,bytes):body=json.dumps(body,ensure_ascii=False).encode('utf8')
            self.send_response(status)
            self.send_header('Content-Type',content_type)
            self.send_header('Content-Length',str(len(body)))
            self.send_header('Cache-Control','no-store')
            self.send_header('X-Content-Type-Options','nosniff')
            self.send_header('Referrer-Policy','no-referrer')
            if not preview:self.send_header('X-Frame-Options','DENY')
            if preview and content_type=='application/pdf':
                self.send_header('Content-Security-Policy',"frame-ancestors 'self'")
                self.send_header('Content-Disposition','inline')
            elif preview:
                from jarvis_visuals import PREVIEW_CSP
                self.send_header('Content-Security-Policy',PREVIEW_CSP)
                self.send_header('Access-Control-Allow-Origin','null')
            else:
                self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; font-src 'self' data:; img-src 'self' data: blob:; connect-src 'self'; media-src 'self' data:; frame-src 'self'; frame-ancestors 'none'; base-uri 'none'")
            self.send_header('Permissions-Policy','microphone=(self)')
            self.end_headers()
            try:self.wfile.write(body)
            except (BrokenPipeError,ConnectionResetError):pass
        def authorized(self):
            origin=self.headers.get('Origin')
            expected=('https://' if getattr(self.server,'secure',False) else 'http://')+self.headers.get('Host','')
            return (self.valid_host() and (not mobile or mobile.authenticated(self.headers.get('Cookie')))
                    and (not origin or origin==expected)
                    and hmac.compare_digest(self.headers.get('X-Jarvis-Token',''),hub.token))
        def do_GET(self):
            if not self.valid_host():return self.send(403,{'error':'Invalid host'})
            url=urlsplit(self.path)
            if mobile:
                tokens=parse_qs(url.query).get('pair',[]) if url.path=='/' else []
                if tokens:
                    cookie=mobile.pair(tokens[0]) if len(tokens)==1 else None
                    if not cookie:return self.send(403,{'error':'Pairing link is invalid or already used'})
                    self.send_response(303);self.send_header('Location','/')
                    self.send_header('Set-Cookie',cookie);self.send_header('Cache-Control','no-store')
                    self.send_header('Referrer-Policy','no-referrer');self.send_header('Content-Length','0');self.end_headers();return
                if not mobile.authenticated(self.headers.get('Cookie')):return self.send(403,{'error':'Open the pairing link printed by JARVIS'})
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
                    if any(p.is_symlink() or (p.exists() and getattr(p.lstat(),'st_file_attributes',0)&0x400)
                           for p in (raw,*raw.parents) if p!=root and p.is_relative_to(root)):
                        raise ValueError('Links are not supported')
                    path=raw.resolve(strict=True)
                    if not path.is_relative_to(root) or path.suffix.lower() not in (
                        '.html','.htm','.css','.js','.mjs','.svg','.png','.jpg','.jpeg','.webp','.gif','.ico','.woff2','.pdf'):
                        raise ValueError('Invalid asset')
                    from jarvis_visuals import document_limit
                    if path.stat().st_size>document_limit(path.suffix):raise ValueError('Asset too large')
                    body=path.read_bytes()
                    content_type=('text/javascript' if path.suffix.lower()=='.mjs' else
                                  mimetypes.guess_type(str(path))[0] or 'application/octet-stream')
                    if content_type.startswith('text/') or content_type in ('application/javascript','image/svg+xml'):
                        content_type+='; charset=utf-8'
                    return self.send(200,body,content_type,preview=True)
                except (ValueError,OSError):return self.send(404,{'error':'Preview asset unavailable'})
            if url.path in FILES:
                filename,ctype=FILES[url.path]
                content=(ASSETS/filename).read_bytes()
                if url.path=='/':
                    content=content.replace(b'__JARVIS_TOKEN__',hub.token.encode('ascii'))
                    content=content.replace(b'__JARVIS_VERSION__',VERSION.encode('ascii'))
                return self.send(200,content,ctype)
            if not self.authorized():return self.send(403,{'error':'Forbidden'})
            if url.path=='/api/events':
                try:after=max(0,int(parse_qs(url.query).get('after',['0'])[0]))
                except ValueError:return self.send(400,{'error':'Invalid cursor'})
                snapshot=hub.snapshot(after,compact=True);snapshot['mobile_access']=bool(mobile)
                snapshot['mobile_mic_available']=bool(mobile and getattr(hub,'mobile_transcriber',None)
                                                      and hub.mobile_transcriber.available)
                return self.send(200,snapshot)
            if url.path=='/api/dev/logs':
                if mobile:return self.send(403,{'error':'Developer logs require desktop access'})
                query=parse_qs(url.query)
                try:
                    after=max(0,int(query.get('after',['0'])[0]))
                    limit=max(1,min(120,int(query.get('limit',['80'])[0])))
                except ValueError:return self.send(400,{'error':'Invalid log cursor or limit'})
                with hub.lock:
                    rows=[dict(item) for item in hub.events if item['id']>after]
                    rows=rows[-limit:]
                    for item in rows:
                        safe={}
                        for key,value in (item.get('data') or {}).items():
                            if not isinstance(key,str):continue
                            lowered=key.lower()
                            if any(secret in lowered for secret in
                                   ('argument','header','token','authorization','password','secret','credential')):
                                continue
                            if isinstance(value,str):safe[key]=value[:1600]
                            elif value is None or isinstance(value,(bool,int,float)):safe[key]=value
                            elif isinstance(value,(list,tuple)):
                                safe[key]=[item[:300] if isinstance(item,str) else item
                                           for item in value[:30]
                                           if item is None or isinstance(item,(str,bool,int,float))]
                        item['data']=safe
                    profile=hub.profile if isinstance(hub.profile,dict) else {}
                    settings=profile.get('settings') if isinstance(profile.get('settings'),dict) else {}
                    result={'items':rows,'last_id':hub.seq,'settings':{
                        'engine':hub.engine,'freefall':bool(hub.freefall and hub.freefall.enabled),
                        'model':Path(str(profile.get('model',''))).name or 'Not reported',
                        'acceleration':(profile.get('acceleration') or {}).get('mode','Not reported')
                            if isinstance(profile.get('acceleration'),dict) else 'Not reported',
                        'gpu_layers':profile.get('gpu_layers_requested',settings.get('--n-gpu-layers')),
                        'context':settings.get('--ctx-size'),
                        'progress_updates':hub.progress_updates,'speak_replies':hub.speak_replies,
                        'ack_enabled':hub.ack_enabled,'barge_enabled':hub.barge_enabled,
                        'voice_available':bool(hub.speech)}}
                return self.send(200,result)
            if url.path=='/api/mobile/certificate':
                if mobile or not getattr(hub,'mobile_service',None):return self.send(403,{'error':'Desktop access required'})
                return self.send(200,hub.mobile_service.certificate(),'application/x-x509-ca-cert')
            if url.path=='/api/mobile/pairing':
                if mobile or not getattr(hub,'mobile_service',None):return self.send(403,{'error':'Desktop access required'})
                return self.send(200,hub.mobile_service.info())
            if url.path in ('/api/chats','/api/chat'):
                query=parse_qs(url.query)
                try:
                    with hub.lock:
                        store=hub.chats;active=hub.chat_id
                    if not store:return self.send(503,{'error':'Chat storage unavailable'})
                    if url.path=='/api/chats':
                        result=store.list(query.get('before',[None])[0],query.get('limit',['100'])[0],query.get('q',[''])[0])
                        return self.send(200,{**result,'active':active,'current':store.get(active) if active else None})
                    before=int(query['before'][0]) if 'before' in query else None
                    page=store.page(query.get('id',[active])[0],before,query.get('limit',['100'])[0])
                    for turn in page['items']:
                        turn['visuals']=[hub.visual_link(item) for item in turn.get('visuals',[])]
                    return self.send(200,page)
                except (ValueError,TypeError):return self.send(400,{'error':'Invalid chat or cursor'})
            if url.path=='/api/milestones':
                query=parse_qs(url.query)
                try:
                    before=int(query['before'][0]) if 'before' in query else None
                    limit=int(query.get('limit',['50'])[0])
                    with hub.lock:store=hub.milestones
                    if not store:return self.send(503,{'error':'Milestones unavailable'})
                    return self.send(200,store.page(before,limit))
                except (ValueError,TypeError):return self.send(400,{'error':'Invalid cursor'})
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
                limit=5_400_000 if self.path=='/api/phone/transcribe' else 50000
                if not 0<length<=limit:raise ValueError('Invalid request size')
                data=json.loads(self.rfile.read(length))
                if not isinstance(data,dict):raise ValueError('Invalid request')
                if self.path.startswith('/api/mobile/'):
                    service=getattr(hub,'mobile_service',None)
                    if mobile or not service:return self.send(403,{'error':'Desktop access required'})
                    if self.path=='/api/mobile/pairing':return self.send(200,service.start())
                    if self.path=='/api/mobile/new-code':return self.send(200,service.start(new_code=True))
                    if self.path=='/api/mobile/stop':return self.send(200,service.stop())
                    if self.path=='/api/mobile/tls-setup':return self.send(200,service.setup_tls())
                    if self.path=='/api/mobile/enrollment':return self.send(200,service.start_enrollment())
                    if self.path=='/api/mobile/enrollment/stop':return self.send(200,service.stop_enrollment())
                    if self.path=='/api/mobile/https':return self.send(200,service.set_https(True))
                    if self.path=='/api/mobile/http':return self.send(200,service.set_https(False))
                    return self.send(404,{'error':'Not found'})
                if self.path=='/api/phone/transcribe':
                    transcriber=getattr(hub,'mobile_transcriber',None)
                    if not mobile or not transcriber:return self.send(403,{'error':'Phone transcription unavailable'})
                    return self.send(200,{'text':transcriber.transcribe(data.get('audio'))})
                if self.path=='/api/phone/warmup':
                    warmup=getattr(hub,'mobile_voice_warmup',None)
                    if not mobile or not warmup:return self.send(403,{'error':'Phone voice unavailable'})
                    warmup.start()
                    return self.send(202,{'ok':True})
                if mobile and self.path in ('/api/voice','/api/talk','/api/record','/api/finish-listening','/api/speech'):
                    return self.send(403,{'error':'PC audio controls are unavailable in mobile mode'})
                if self.path in ('/api/chats/new','/api/chats/select'):
                    ident=data.get('id') if self.path.endswith('/select') else None
                    if self.path.endswith('/select') and (not isinstance(ident,str) or not ident):
                        raise ValueError('Select a chat')
                    return self.send(200,{'id':hub.change_chat(ident)})
                if self.path=='/api/capabilities/mcp':
                    from jarvis_capabilities import discover_mcp
                    with hub.lock:
                        if hub.busy or not hub.prepared:raise ValueError('Wait for the current task to finish')
                        workspace,_,_,servers,_=hub.prepared
                    return self.send(200,{'servers':discover_mcp(servers,workspace)})
                if self.path=='/api/approval':
                    hub.decide_external(data.get('id'),data.get('allowed'))
                    return self.send(200,{'ok':True})
                if self.path=='/api/critterhq/callback':
                    if mobile:return self.send(403,{'error':'Desktop access required'})
                    received_at=time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime())
                    payload={
                        'run_id':str(data.get('run_id') or ''),
                        'office_id':str(data.get('office_id') or ''),
                        'status':str(data.get('status') or 'completed'),
                        'objective':str(data.get('objective') or ''),
                        'completed_at':str(data.get('completed_at') or received_at),
                        'duration_s':data.get('duration_s'),
                        'final_report':str(data.get('final_report') or '')[:8000],
                        'received_at':received_at,
                    }
                    with hub.lock:
                        hub.critterhq_last_callback=payload
                    hub.emit('critterhq_callback',payload)
                    return self.send(200,{'ok':True,'received_at':received_at,'run_id':payload['run_id']})
                if self.path=='/api/freefall/control-mode':
                    mode=data.get('mode')
                    if mode not in ('supervised','autonomous'):raise ValueError('Invalid control mode')
                    hub.set_freefall_autonomous(mode=='autonomous')
                    return self.send(200,{'ok':True})
                if self.path=='/api/snapshot':
                    with hub.lock:
                        if hub.busy or not hub.prepared:raise ValueError('Wait for the current task to finish')
                        workspace,_,state,_,_=hub.prepared
                        result=save_snapshot(workspace,state,data.get('task'),data.get('files'))
                    return self.send(200,result)
                if self.path=='/api/task':
                    # The browser cannot claim to be the native voice controller.
                    ident=data.get('request_id')
                    if ident is not None and (not isinstance(ident,str) or len(ident)!=32 or
                                               any(c not in '0123456789abcdef' for c in ident)):
                        raise ValueError('Invalid request ID')
                    if not mobile:
                        answer=hub.interrupt_for_mode(data.get('text'))
                        if answer is not None:
                            hub.present_control(answer)
                            return self.send(200,{'ok':True})
                    if mobile and data.get('source')=='phone':
                        if ident is None:raise ValueError('Invalid voice request ID')
                        if hub.freefall and hub.freefall.enabled:
                            with hub.lock:
                                active=hub.busy or bool(hub.background_jobs)
                                accepted=hub.phone_speech_filter.accepts(data.get('text'),busy=active,
                                    approval=bool(hub.approval_request))
                            if not accepted:return self.send(200,{'ok':True,'ignored':True})
                        answer=hub.interrupt_for_mode(data.get('text'))
                        if answer is not None:
                            with hub.lock:hub._task_control_result(data['text'],'phone',ident,answer)
                            return self.send(202,{'ok':True})
                        hub.submit(data.get('text'),'phone',request_id=ident)
                        return self.send(202,{'ok':True})
                    source='browser' if not mobile and data.get('source')=='browser' else 'text'
                    hub.submit(data.get('text'),source,request_id=ident)
                    return self.send(202,{'ok':True})
                if self.path=='/api/stop':
                    hub.stop_task()
                    return self.send(200,{'ok':True})
                if self.path=='/api/tasks/resume':
                    if not hub.freefall or not hub.freefall.enabled:raise ValueError('Freefall is off')
                    hub.resume_task_queue()
                    return self.send(200,{'ok':True})
                if self.path=='/api/tasks/cancel':
                    hub.cancel_task(data.get('id'))
                    return self.send(200,{'ok':True})
                if self.path=='/api/shutdown':
                    if mobile:return self.send(403,{'error':'Desktop access required'})
                    self.send(200,{'ok':True});hub.shutdown();return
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
                if self.path=='/api/record':
                    if not hub.neural:return self.send(503,{'error':'Neural voice is not installed'})
                    if hub.busy:raise ValueError('Jarvis is working on another request.')
                    voice.mode(True,manual=True)
                    return self.send(200,{'ok':True})
                if self.path=='/api/finish-listening':
                    voice.finish_listening()
                    return self.send(200,{'ok':True})
                if self.path=='/api/speech':
                    if type(data.get('enabled')) is not bool:raise ValueError('Invalid speech mode')
                    with hub.lock:
                        hub.speak_replies=data['enabled']
                        hub.voice_preference=data['enabled']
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
                if self.path=='/api/progress-updates':
                    if mobile:return self.send(403,{'error':'Developer settings require desktop access'})
                    hub.set_progress_updates(data.get('mode'))
                    return self.send(200,{'ok':True,'mode':hub.progress_updates})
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
        signature=permissions(workspace,verify,servers,args.allow_commands,args.allow_web,args.read_only,getattr(args,'allow_desktop',False),getattr(args,'allow_system_read',False))
        can_resume=active.get('permissions')==signature
        hub.recovery={**active,'can_resume':can_resume}
        if auto and active['status']=='running' and can_resume:
            hub.submit(active['task'],'recovery',active['checkpoint'])
            hub.event('notice',{'text':'Resuming the saved task.'})
        elif not can_resume:
            hub.event('notice',{'text':'Saved task requires its original permissions to resume.'})


def run_engine(hub,args,prepared,execute,server_factory,spoken):
    workspace,root,state,servers,verify=prepared
    if hub.freefall and hasattr(hub.freefall,'workspace_lock'):
        mode=hub.freefall
        mode.tool_options={'web':bool(args.allow_web),'commands':bool(args.allow_commands),
                           'write':not args.read_only}
        def freefall_workspace(api,job,view):
            from jarvis_freefall_tools import workspace_result,workspace_task,script_request,run_script,list_directory_request
            with hub.lock:current=hub.prepared or prepared
            workspace,root,state,servers,verify=current
            task=workspace_task(job.text)
            script=script_request(task)
            if script and args.allow_commands and not args.read_only:
                return run_script(script,workspace,state,job,view)
            listed=list_directory_request(task,workspace,state,system_read=getattr(args,'allow_system_read',False))
            if listed is not None:
                return listed
            events={}
            def progress(kind,data):
                if kind=='tool_result':
                    from jarvis_desktop_tools import record_evidence
                    record_evidence(events,data.get('name',''),data.get('result',''))
                if kind in ('tool_start','tool_result'):
                    from jarvis_freefall_tasks import trace_event
                    trace_event(view,job,'performing' if kind=='tool_start' else 'monitoring',data.get('name'))
                view.progress(kind,data)
            desktop=bool(mode.allow_control and not args.read_only)
            acquired=False
            try:
                if desktop:
                    acquired=mode.desktop.acquire(job.cancel,hub.stop)
                    if not acquired:raise InterruptedError('Stopped')
                result=execute(api,workspace,state,task,job.history,commands=args.allow_commands,
                    web=args.allow_web,servers=servers,read_only=args.read_only,verify=verify,
                    budget=args.budget_min*60,steps=args.steps,rounds=args.rounds,on_event=progress,
                    cancel=job.cancel,resume_checkpoint=job.checkpoint,desktop=desktop,local_root=root,
                    system_read=getattr(args,'allow_system_read',False),freefall=True,
                    freefall_browser_opened=getattr(job,'browser_opened',False),
                    external_approval=lambda server,tool,arguments:hub.approve_freefall(server,tool,arguments,job.cancel))
                return workspace_result(result,events,job.text,reveal=desktop,popen=mode.popen)
            except TaskRetry as exc:
                active=read_active(state)
                if active and active['task']==task:
                    write_active(state,task,active['checkpoint'],active['permissions'],'paused',str(exc))
                return {'status':'interrupted','answer':'Workspace task paused. Checkpoint saved. '+str(exc)}
            except Exception as exc:
                active=read_active(state)
                if active and active['task']==task:
                    write_active(state,task,active['checkpoint'],active['permissions'],'paused',str(exc))
                raise
            finally:
                if acquired:mode.desktop.release()
                load_recovery(hub,current,args)
        mode.tool_runner=freefall_workspace
    job=None;delay=1;started=False;failures=0
    while not hub.stop.is_set():
        try:
            with server_factory(root,args.port) as api:
                started=True;hub.state(engine='ready',profile=getattr(api,'profile',{}))
                while not hub.stop.is_set():
                    if job is None:
                        try:job=hub.jobs.get(timeout=.25)
                        except queue.Empty:continue
                    if job.is_freefall:
                        hub.launch_freefall(api,job)
                        job=None
                        continue
                    with hub.lock:current=hub.prepared or prepared
                    workspace,root,state,servers,verify=current
                    try:
                        if job.stop_requested:raise ValueError('Stopped by user')
                        control=hub.freefall_control(job.text)
                        if control is not None:
                            result={'status':'completed','answer':control}
                        elif hub.freefall and hub.freefall.enabled and not job.checkpoint:
                            job.is_freefall=True
                            result=hub.freefall.run(api,job,hub)
                        else:
                            result=execute(api,workspace,state,job.text,job.history,commands=args.allow_commands,
                                web=args.allow_web,servers=servers,read_only=args.read_only,verify=verify,
                                budget=args.budget_min*60,steps=args.steps,rounds=args.rounds,on_event=hub.progress,
                                cancel=job.cancel,resume_checkpoint=job.checkpoint,
                                desktop=getattr(args,'allow_desktop',False),local_root=root,system_read=getattr(args,'allow_system_read',False),
                                external_approval=lambda server,tool,arguments:hub.approve_external(server,tool,arguments,job.cancel))
                    except TaskRetry as exc:
                        if job.stop_requested:
                            result={'status':'cancelled','answer':'Stopped.'}
                        else:
                            job.checkpoint=exc.checkpoint
                            raise
                    except Exception as exc:
                        if not job.stop_requested:
                            active=read_active(state)
                            if active and active['task']==job.text:
                                write_active(state,job.text,active['checkpoint'],active['permissions'],'paused',str(exc))
                        result={'status':'incomplete','answer':'Task stopped: '+str(exc)}
                    with hub.lock:
                        if job.stop_requested:
                            active=read_active(state)
                            if active and active['task']==job.text:clear_active(state,active['checkpoint'])
                            hub.recovery=None
                        else:
                            load_recovery(hub,current,args)
                        hub.finish(job,result)
                    if result.get('shutdown'):raise KeyboardInterrupt
                    job=None;delay=1;failures=0
                if hub.stop.is_set():hub.wait_freefall()
        except Exception as exc:
            if hub.stop.is_set():break
            if job and job.stop_requested:
                active=read_active(state)
                if active and active['task']==job.text:clear_active(state,active['checkpoint'])
                with hub.lock:hub.recovery=None
                hub.finish(job,{'status':'cancelled','answer':'Stopped.'})
                job=None;delay=1;failures=0
                continue
            failures+=1
            if failures>=3:
                if job:
                    active=read_active(state)
                    if active:
                        write_active(state,job.text,active['checkpoint'],active['permissions'],'paused',str(exc))
                    load_recovery(hub,(workspace,root,state,servers,verify),args)
                    hub.finish(job,{'status':'interrupted','answer':'Inference could not reconnect. Checkpoint saved.'})
                    job=None;delay=1;failures=0
                    continue
                hub.event('notice',{'text':'Inference could not reconnect: '+str(exc)})
                if hub.response_overlay:hub.response_overlay.publish('JARVIS could not start. '+str(exc))
                hub.state(engine='error',stage='Inference unavailable')
                while not hub.jobs.empty():
                    try:hub.finish(hub.jobs.get_nowait(),{'status':'incomplete','answer':'Model unavailable.'})
                    except queue.Empty:break
                return
            transient=isinstance(exc,(OSError,TimeoutError)) or any(
                s in str(exc).lower() for s in ('telemetry','other model servers','temperature','cooldown','occupied','timed out'))
            if not started and not transient:
                hub.event('notice',{'text':'Model failed to start: '+str(exc)})
                if hub.response_overlay:hub.response_overlay.publish('JARVIS could not start. '+str(exc))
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
                    if job.stop_requested:
                        if active and active['task']==job.text:clear_active(state,active['checkpoint'])
                        with hub.lock:hub.recovery=None
                        hub.finish(job,{'status':'cancelled','answer':'Stopped.'})
                    else:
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
    if getattr(args,'freefall',False):
        from jarvis_instance import InstanceLock
        from engine import available_port, _probe_shared_server
        with InstanceLock(prepared[2]) as acquired:
            if not acquired:
                print('Integrated JARVIS is already running. Close its terminal before restarting.',flush=True)
                return 2
            old_port,old_ui=args.port,args.ui_port
            shared_key=os.environ.get('JARVIS_SHARED_API_KEY','').strip()
            if not (shared_key and _probe_shared_server(args.port, shared_key)):
                args.port=available_port(args.port)
            args.ui_port=available_port(args.ui_port)
            if args.port!=old_port:print(f'Model port {old_port} is busy. Using {args.port}.',flush=True)
            if args.ui_port!=old_ui:print(f'Dashboard port {old_ui} is busy. Using {args.ui_port}.',flush=True)
            return _serve(args,prepared,execute,server_factory,spoken)
    return _serve(args,prepared,execute,server_factory,spoken)


def _serve(args,prepared,execute,server_factory,spoken):
    hub=Hub();hub.wake=args.wake_word;hub.workspace=prepared[0];voice=NativeVoice(hub,args)
    hub.mic_muted=bool(args.no_voice or getattr(args,'mobile',False))
    hub.mic_control=lambda muted:voice.mode(not muted)
    hub.mode_changed=voice.refresh_listening
    if getattr(args,'freefall',False):
        from jarvis_freefall import FreefallMode
        hub.freefall=FreefallMode(prepared[2],allow_control=not args.read_only)
        hub.ack_enabled=False
    if not getattr(args,'mobile',False):
        from jarvis_response_overlay import ResponseOverlay
        hub.response_overlay=ResponseOverlay(hub,prepared[2]/'freefall')
    hub.prepared=prepared;hub.capability_options=args;hub.operation_log=prepared[2]/'operations.jsonl'
    hub.load_preferences(prepared[2])
    hub.attach_chats(prepared[2])
    from jarvis_milestones import Milestones
    from jarvis_system_inventory import refresh as refresh_inventory
    def start_local_context(state,root):
        store=Milestones(state);hub.milestones=store
        def initialize():
            try:store.initialize()
            except OSError:pass
            try:refresh_inventory(state,root)
            except (OSError,ValueError):pass
        threading.Thread(target=initialize,name='jarvis-local-context',daemon=True).start()
    start_local_context(prepared[2],prepared[1])
    load_recovery(hub,prepared,args,auto=True)
    hub.monitor=ResourceMonitor(hub.workspace);hub.monitor.start()
    assets=Path(args.root).resolve()/'jarvis-voice'
    hub.neural=installed(assets);speaker=NeuralSpeaker(assets) if hub.neural else None
    if hub.neural and enhanced(assets):
        hub.speech=SpeechOutput(assets,speaker,precache_common=True)
        hub.barge_enabled=bool(getattr(args,'hands_free_barge_in',False))
        def on_speech_play():
            if hub.barge_enabled:voice.arm_barge()
            elif hub.freefall and hub.freefall.enabled:voice.refresh_listening()
        hub.speech.on_play=on_speech_play
        hub.speak_replies=not bool(hub.freefall)
    def switch_workspace(value):
        if not isinstance(value,str) or not value.strip():raise ValueError('Enter an absolute directory path')
        path=Path(value).expanduser()
        if not path.is_absolute():raise ValueError('Enter an absolute directory path')
        path=path.resolve(strict=True)
        if not path.is_dir():raise ValueError('Select an existing directory')
        if path==Path(path.anchor):raise ValueError('Select a project directory, not an entire drive')
        with hub.lock:
            if hub.busy or hub.background_jobs or hub.task_queue:raise ValueError('Finish or remove Freefall tasks first')
            if path==hub.workspace:return
            updated=copy.copy(args);updated.workspace=path
            result=prepare(updated)
            monitor=ResourceMonitor(result[0]);monitor.start()
            previous=hub.monitor
            hub.prepared=result;hub.workspace=result[0];hub.monitor=monitor;hub.preview=None;hub.draft='';hub.visuals.clear()
            hub.operation_log=result[2]/'operations.jsonl'
            hub.load_preferences(result[2])
            hub.attach_chats(result[2])
            start_local_context(result[2],result[1])
            hub.source_view=None;hub.desktop_frame=None
            load_recovery(hub,result,updated,auto=True)
            hub.event('workspace',{'path':str(hub.workspace)})
        threading.Thread(target=previous.close,daemon=True).start()
    hub.switch_workspace=switch_workspace
    hub.mobile_service=MobileService(hub,voice,speaker,args.ui_port,getattr(args,'mobile_address',None))
    from jarvis_mobile_audio import MobileTranscriber,MobileVoiceWarmup
    hub.mobile_transcriber=MobileTranscriber(assets)
    hub.mobile_voice_warmup=MobileVoiceWarmup(hub.mobile_transcriber,speaker)
    http=LocalServer(('127.0.0.1',args.ui_port),handler_for(hub,voice,speaker))
    thread=threading.Thread(target=http.serve_forever,daemon=True);thread.start()
    url='http://127.0.0.1:'+str(http.server_address[1])+'/'
    hub.desktop_url=url
    print('JARVIS V'+VERSION, 'from', ASSETS, flush=True)
    print('Jarvis browser UI:',url,flush=True)
    if getattr(args,'mobile',False):
        try:
            pairing=hub.mobile_service.start()
            print('Trusted LAN only. Paired devices can control JARVIS.',flush=True)
            if not pairing['https']:print('Mobile HTTP is unencrypted.',flush=True)
            print('One-use mobile pairing link:',pairing['url'],flush=True)
        except (OSError,ValueError) as exc:print('Mobile access unavailable:',exc,flush=True)
    print('Workspace:',prepared[0],flush=True)
    print('Press Ctrl+C to stop.',flush=True)
    try:
        if not args.no_open:
            try:webbrowser.open(url+('?mobile-qr=1' if getattr(args,'mobile',False) else ''))
            except Exception:pass
        if not args.no_voice and not getattr(args,'mobile',False):voice.mode(True)
        run_engine(hub,args,prepared,execute,server_factory,spoken)
        # Keep the error visible until the user stops the process.
        while not hub.stop.wait(1):pass
    finally:
        hub.stop.set();voice.mode(False);hub.monitor.close()
        if hub.response_overlay:hub.response_overlay.close()
        if hub.speech:hub.speech.close()
        if speaker:speaker.close()
        hub.mobile_service.stop();hub.mobile_transcriber.close()
        http.shutdown();http.server_close();thread.join(timeout=2)
    return 2 if args.voice_required and hub.voice=='error' else 0
