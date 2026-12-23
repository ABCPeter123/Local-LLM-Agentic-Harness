"""Local speech capture with revisable Whisper previews and a full-utterance final pass."""
import threading
import time
import inspect
from collections import deque

from jarvis_audio_core import split_wake, unfinished_command


class LiveWhisper:
    """Run one preview at a time. Replace queued audio with the newest snapshot."""
    def __init__(self, model, transcribe, display, status=lambda value:None):
        self.model=model;self.transcribe=transcribe;self.display=display;self.status=status
        try:self.can_cancel='cancel' in inspect.signature(transcribe).parameters
        except (TypeError,ValueError):self.can_cancel=False
        self.condition=threading.Condition();self.pending=None;self.closed=False
        self.cancel=threading.Event()
        self.last_duration=0;self.thread=threading.Thread(target=self._run,daemon=True)
        self.thread.start()

    def push(self, frames, dt):
        duration=len(frames)*dt
        if duration<.65 or (self.last_duration and duration-self.last_duration<.8):return
        self.last_duration=duration
        with self.condition:
            if self.closed:return
            self.pending=tuple(frames)
            self.condition.notify()

    def _run(self):
        import numpy as np
        while True:
            with self.condition:
                self.condition.wait_for(lambda:self.closed or self.pending is not None)
                if self.closed:return
                frames,self.pending=self.pending,None
            try:
                options={'cancel':self.cancel} if self.can_cancel else {}
                text=self.transcribe(self.model,np.concatenate(frames),False,**options)
            except Exception:
                with self.condition:
                    if not self.closed:self.status('unavailable')
                continue
            with self.condition:
                if not self.closed:
                    self.status('live')
                    self.display(text)

    def close(self):
        with self.condition:
            self.closed=True;self.pending=None;self.cancel.set();self.condition.notify()
        # Final recognition can use the second model worker while a preview stops.
        self.thread.join(timeout=.02)


class NoPreview:
    def __init__(self,*args,**kwargs):pass
    def push(self,*args):pass
    def close(self):pass


class DecodeJob:
    def __init__(self,frames):
        self.frames=frames
        self.started=time.monotonic()
        self.cancel=threading.Event()
        self.done=threading.Event()
        self.text=''
        self.error=None


class FinalDecoder:
    """One worker, with only the latest pending utterance retained."""
    def __init__(self,model,transcribe):
        self.model=model
        self.transcribe=transcribe
        try:self.can_cancel='cancel' in inspect.signature(transcribe).parameters
        except (TypeError,ValueError):self.can_cancel=False
        self.condition=threading.Condition()
        self.pending=self.current=None
        self.closed=False
        self.thread=threading.Thread(target=self._run,daemon=True)
        self.thread.start()

    def submit(self,frames):
        job=DecodeJob(frames)
        with self.condition:
            if self.current:self.current.cancel.set()
            if self.pending:
                self.pending.cancel.set()
                self.pending.done.set()
            self.pending=job
            self.condition.notify()
        return job

    def _run(self):
        import numpy as np
        while True:
            with self.condition:
                self.condition.wait_for(lambda:self.closed or self.pending is not None)
                if self.closed:return
                job,self.pending=self.pending,None
                self.current=job
            try:
                if not job.cancel.is_set():
                    options={'cancel':job.cancel} if self.can_cancel else {}
                    job.text=self.transcribe(self.model,np.concatenate(job.frames),False,**options)
            except Exception as exc:job.error=exc
            finally:
                job.frames=[]
                job.done.set()
                with self.condition:self.current=None

    def close(self):
        with self.condition:
            self.closed=True
            if self.current:self.current.cancel.set()
            if self.pending:
                self.pending.cancel.set()
                self.pending.done.set()
                self.pending=None
            self.condition.notify()


def _listen(model,wake_model,wake,device,cancel,*,microphone,transcribe,emit,
            followup=None,activity=None,once=False,use_wake_detector=True,response_only=False,
            conversation=False):
    import numpy as np
    from jarvis_speech_gate import ForegroundCapture,FastForegroundCapture,speech_band
    from jarvis_wake import WakeDetector,command_after_wake,wake_preroll

    detector=WakeDetector(wake_model,wake) if wake and use_wake_detector and not conversation else None
    vad=activity() if activity else None
    gate=FastForegroundCapture() if response_only and vad else ForegroundCapture()
    preview=NoPreview if response_only else LiveWhisper
    mode='followup' if conversation else 'command' if once or not wake else 'wake'
    live=None
    final=None
    decoder=None
    armed=mode in ('command','followup')
    last_display=''
    next_level=0.
    extended=False
    ready=False
    candidate=None
    candidate_age=0.
    forced=False
    wake_job=None
    final_started=None
    resumes=0
    wake_confirmed=False
    wake_ring=deque(maxlen=80)
    next_wake_fallback=0.

    def display(text):
        nonlocal last_display
        if mode=='wake':
            matched,text=split_wake(text,wake)
            if not matched:return
        elif wake:
            matched,remainder=split_wake(text,wake)
            if matched:text=remainder
        if not response_only and text!=last_display:
            last_display=text
            emit('transcript',text=text,final=False)

    def stop_live():
        nonlocal live
        if live:
            live.close()
            live=None

    def stop_final():
        nonlocal final
        if final:
            final.cancel.set()
            final=None

    def start_final():
        nonlocal final,decoder,final_started
        if not final:
            stop_live()
            emit('transcript_status',status='finalizing')
            if not decoder:decoder=FinalDecoder(model,transcribe)
            final_started=time.monotonic()
            final=decoder.submit(list(gate.frames))

    def reset(next_mode):
        nonlocal mode,armed,last_display,extended,ready,candidate,candidate_age,forced,wake_job,final_started,resumes,wake_confirmed
        stop_live()
        stop_final()
        if wake_job:wake_job.cancel.set();wake_job=None
        gate.reset()
        mode=next_mode
        armed=mode in ('command','followup')
        last_display=''
        extended=ready=False
        candidate=None
        candidate_age=0.
        forced=False
        final_started=None
        resumes=0
        wake_confirmed=False
        wake_ring.clear()
        if detector:detector.reset()

    try:
        with microphone(device) as mic:
            if hasattr(mic,'speech_gate'):
                if mic.speech_gate is None:mic.speech_gate=gate
                else:gate=mic.speech_gate;gate.reset()
            if once or conversation:emit('listening_ready',mode=mode)
            while not (cancel and cancel.is_set()):
                # Parakeet confirms candidates when streaming detection misses the phrase.
                if wake_job and wake_job.done.is_set():
                    job,wake_job=wake_job,None
                    matched,_=command_after_wake(job.text,wake) if not job.error and not job.cancel.is_set() else (False,'')
                    if matched and candidate and not armed:
                        armed=True
                        wake_confirmed=True
                        emit('wake_detected',text=wake)
                        if gate.state=='idle' and not any(gate.votes):
                            # Reuse the completed decode when no new speech has started.
                            gate.frames=list(candidate);gate.state='ending';gate.ending=gate.settle
                            final=job;final_started=job.started;ready=True
                        else:
                            tail=list(gate.frames) if gate.state!='idle' else list(gate.pre)
                            gate.frames=list(candidate)+tail
                            if gate.state=='idle':gate.state='ending';gate.ending=0.
                        candidate=None
                        if gate.state=='ending' and not final:start_final()
                        elif gate.state=='recording':
                            emit('transcript_status',status='warming')
                            live=preview(model,transcribe,display,
                                             lambda value:emit('transcript_status',status=value))
                finish=getattr(cancel,'finish',None)
                if finish and finish.is_set() and not forced:
                    finish.clear()
                    if not armed or not gate.frames:
                        emit('cancelled')
                        return
                    forced=True
                    if hasattr(mic,'drain'):gate.frames.extend(mic.drain())
                    stop_final()
                    start_final()
                    ready=True
                if forced:
                    if not final.done.wait(.05):continue
                if not forced:
                    if followup is not None and followup.is_set():
                        followup.clear()
                        if mode=='wake' and not armed:
                            reset('followup')
                            armed=True
                            if hasattr(mic,'discard_before'):
                                mic.discard_before(time.monotonic()-.30)
                            emit('listening_ready',mode='followup')
                    frame=mic.read()
                    if frame is None:continue
                    now=time.monotonic()
                    level=float(np.sqrt(np.mean(frame*frame)))
                    if vad:
                        speech=vad.push(frame)
                        prob=getattr(vad,'probability',1. if speech else 0.)
                    else:prob=None
                    if now>=next_level:
                        emit('level',level=min(1.,level/.06))
                        next_level=now+.10
                    transition=gate.push(frame,level,prob,speech_band(frame) if vad and not response_only else None)
                    if mode=='wake' and not armed:wake_ring.append(frame)
                    if mode=='wake' and not armed and not detector and transition=='start':
                        # Confirm the wake phrase in the final decode without Vosk.
                        armed=True
                        emit('transcript_status',status='warming')
                        live=preview(model,transcribe,display,
                                         lambda value:emit('transcript_status',status=value))
                    if mode=='wake' and not armed and detector and detector.push(frame):
                        armed=True
                        wake_confirmed=True
                        if wake_job:wake_job.cancel.set();wake_job=None
                        candidate=None
                        emit('wake_detected',text=wake)
                        # The VAD may start after the wake phrase. Retain the
                        # continuous input so a command in the same breath survives.
                        gate.frames=wake_preroll(wake_ring)
                        if gate.state=='idle':
                            gate.state='recording';gate.quiet=0.;gate.voiced=.09
                        if gate.state=='recording':
                            emit('transcript_status',status='warming')
                            live=preview(model,transcribe,display,
                                             lambda value:emit('transcript_status',status=value))
                        if gate.state=='ending':
                            start_final()
                            ready=gate.ending>=gate.settle
                    if not armed:
                        # Keep a completed wake candidate briefly for delayed recognition.
                        if transition=='ready' or transition=='limit':
                            emit('capture_metrics',mode=mode,endpoint='limit' if transition=='limit' else 'settled',
                                 outcome='candidate',seconds=round(len(gate.frames)*gate.dt,3),
                                 voiced_seconds=round(gate.voiced,3),floor=round(gate.floor,6),peak=round(gate.peak,6),
                                 resumes=resumes)
                            # Honor the detector's wake hint when it provides one.
                            if detector and getattr(detector,'possible',True) and now>=next_wake_fallback:
                                candidate=list(gate.frames)
                                candidate_age=0.
                                next_wake_fallback=now+2.
                                if not decoder:decoder=FinalDecoder(model,transcribe)
                                wake_job=decoder.submit(candidate)
                            if detector:detector.reset()
                            wake_ring.clear()
                            gate.reset()
                        elif candidate:
                            candidate_age+=gate.dt
                            if candidate_age>8:
                                candidate=None
                                if wake_job:wake_job.cancel.set();wake_job=None
                        continue
                    if transition=='start':
                        emit('command_listening',followup=(mode=='followup'))
                        emit('transcript_status',status='warming')
                        if not live:
                            live=preview(model,transcribe,display,
                                             lambda value:emit('transcript_status',status=value))
                    elif transition=='resume':
                        resumes+=1
                        stop_final()
                        ready=False
                        if not live:
                            live=preview(model,transcribe,display,
                                             lambda value:emit('transcript_status',status=value))
                    elif transition=='discard':
                        stop_live()
                        stop_final()
                        continue
                    elif transition in ('end','limit'):
                        start_final()
                        ready=transition=='limit'
                    elif transition=='ready':
                        ready=True
                    if gate.state=='ending' and gate.ending<gate.settle and transition!='limit':
                        ready=False
                    if live and gate.state=='recording':
                        live.push(gate.frames,gate.dt)
                    if ready and final and not final.done.is_set():
                        final.done.wait(.01)
                if not (ready and final and final.done.is_set()):
                    continue
                if cancel and cancel.is_set():
                    emit('cancelled')
                    return
                emit('capture_metrics',mode=mode,endpoint='manual' if forced else 'limit' if gate.state!='ending' else 'settled',
                     outcome='decode_error' if final.error else 'recognized' if final.text.strip() else 'empty',
                     seconds=round(len(gate.frames)*gate.dt,3),voiced_seconds=round(gate.voiced,3),
                     floor=round(gate.floor,6),peak=round(gate.peak,6),resumes=resumes,
                     decode_seconds=round(time.monotonic()-final_started,3) if final_started else 0)
                if final.error:
                    emit('transcript_status',status='unavailable',message=str(final.error))
                    reset(mode)
                    continue
                text=final.text.strip()
                addressed=mode=='wake'
                if mode=='wake':
                    matched,command=command_after_wake(text,wake,wake_confirmed)
                    if not matched:
                        emit('wake_rejected',message='Wake phrase was not confirmed.')
                        emit('transcript',text='',final=True)
                        reset('wake')
                        continue
                    emit('wake',text=wake)
                    if not command:
                        emit('transcript',text='',final=True)
                        reset('command')
                        emit('listening_ready',mode='command')
                        continue
                else:
                    command=text
                    if wake:
                        matched,remainder=split_wake(command,wake)
                        if matched:command=remainder;addressed=True
                # Give a trailing conjunction more time without splitting the audio.
                if command and unfinished_command(command) and not forced and not extended and gate.ending<1.6:
                    extended=True
                    emit('transcript',text=command,final=False)
                    continue
                if not forced and extended and gate.state=='ending' and gate.ending<1.6:
                    continue
                if not command:
                    emit('transcript',text='',final=True)
                    reset(mode)
                    continue
                emit('transcript',text=command,final=True)
                if conversation and addressed:emit('addressed')
                emit('utterance',text=command)
                return
            emit('cancelled')
    finally:
        stop_live()
        stop_final()
        if decoder:decoder.close()


def listen_conversation(model,wake_model,wake,device,cancel,*,microphone,transcribe,emit,
                        followup=None,activity=None,use_wake_detector=True,response_only=False,
                        conversation=False):
    return _listen(model,wake_model,wake,device,cancel,microphone=microphone,
                   transcribe=transcribe,emit=emit,followup=followup,activity=activity,
                   use_wake_detector=use_wake_detector,response_only=response_only,
                   conversation=conversation)


def listen_once_live(model,device,cancel,*,microphone,transcribe,emit,activity=None,response_only=False):
    return _listen(model,None,'',device,cancel,microphone=microphone,
                   transcribe=transcribe,emit=emit,activity=activity,once=True,response_only=response_only)


def listen_manual(model,device,cancel,*,microphone,transcribe,emit,response_only=False):
    """Capture until Finish is pressed, even when speech detection misses the voice."""
    frames=[];live=None
    try:
        with microphone(device) as mic:
            if hasattr(mic,'discard_before'):mic.discard_before(time.monotonic()-.2)
            emit('command_listening',manual=True)
            emit('transcript_status',status='warming')
            live=(NoPreview if response_only else LiveWhisper)(model,transcribe,lambda text:emit('transcript',text=text,final=False),
                             lambda value:emit('transcript_status',status=value))
            finish=getattr(cancel,'finish',None)
            while not (cancel and cancel.is_set()) and not (finish and finish.is_set()):
                frame=mic.read()
                if frame is None:continue
                frames.append(frame)
                live.push(frames,.03)
                if len(frames)*.03>=180:break
            if cancel and cancel.is_set():emit('cancelled');return
            if hasattr(mic,'drain'):frames.extend(mic.drain())
            live.close();live=None
            if not frames:emit('cancelled');return
            import numpy as np
            emit('transcript_status',status='finalizing')
            options={'cancel':cancel} if 'cancel' in inspect.signature(transcribe).parameters else {}
            text=transcribe(model,np.concatenate(frames),False,**options).strip()
            if cancel and cancel.is_set():emit('cancelled');return
            emit('transcript',text=text,final=True)
            if text:emit('utterance',text=text)
            else:emit('cancelled')
    finally:
        if live:live.close()
