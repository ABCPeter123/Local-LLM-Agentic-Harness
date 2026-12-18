"""Local speech capture with revisable Whisper previews and a full-utterance final pass."""
import threading
import time
import inspect

from jarvis_audio_core import Segmenter, split_wake, unfinished_command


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
        self.thread.join(timeout=.15)


def listen_conversation(model,wake_model,wake,device,cancel,*,microphone,transcribe,emit,followup=None):
    """Keep one microphone open through wake, command and continuation."""
    import numpy as np
    from jarvis_wake import WakeDetector

    detector=WakeDetector(wake_model,wake)
    segment=Segmenter(silence=.85,maximum=30,minimum=.09,floor=.0025,noise_ratio=2.8,onset=2)
    mode='wake';armed=False;buffer=[];live=None;prefix='';deadline=0;last_display='';next_level=0

    def display(text,final=False):
        nonlocal last_display
        if mode=='wake':
            matched,text=split_wake(text,wake)
            if not matched:return
        elif mode=='command':
            matched,remainder=split_wake(text,wake)
            if matched:text=remainder
        if prefix:text=(prefix+' '+text).strip()
        if text!=last_display or final:
            last_display=text
            emit('transcript',text=text,final=final)

    def start_live():
        emit('transcript_status',status='warming')
        return LiveWhisper(model,transcribe,display,lambda value:emit('transcript_status',status=value))

    def stop_live():
        nonlocal live
        if live is not None:
            live.close();live=None

    def reset(next_mode='wake',wait=0):
        nonlocal mode,armed,buffer,deadline,last_display
        mode=next_mode;armed=False;buffer=[];last_display=''
        deadline=time.monotonic()+wait if wait else 0
        detector.reset()

    try:
        with microphone(device) as mic:
            while not (cancel and cancel.is_set()):
                now=time.monotonic()
                if followup is not None and followup.is_set():
                    followup.clear()
                    if mode=='wake' and not armed:reset('followup',6)
                if deadline and not armed and now>=deadline:
                    if mode in ('command','continuation'):
                        emit('timeout');return
                    reset()
                frame=mic.read()
                if frame is None:continue
                level=float(np.sqrt(np.mean(frame*frame)))
                if now>=next_level:
                    emit('level',level=min(1,level/.06));next_level=now+.15
                result=segment.push(frame,level)
                if not armed:
                    detected=detector.push(frame) if mode=='wake' else bool(segment.frames or result)
                    if not detected or not (segment.frames or result):continue
                    armed=True
                    buffer=list(result or segment.frames)
                    live=start_live()
                    if mode=='wake':emit('wake_detected',text=wake)
                    elif mode=='followup':emit('command_listening',attempt=1,followup=True)
                else:
                    buffer.append(frame)
                if live and result is None:live.push(buffer,segment.dt)
                if result is None:continue
                stop_live()
                if not result:
                    reset(mode,max(0,deadline-time.monotonic()) if deadline else 0)
                    continue
                emit('transcript_status',status='finalizing')
                final=transcribe(model,np.concatenate(buffer),False)
                if mode=='wake':
                    matched,command=split_wake(final,wake)
                    if not matched:
                        emit('wake_rejected',message='Wake phrase was not confirmed.')
                        emit('transcript',text='',final=True)
                        reset();continue
                    emit('wake',text=wake)
                    if not command:
                        emit('transcript',text='',final=True)
                        reset('command',8)
                        emit('command_listening',attempt=1)
                        continue
                else:
                    command=final.strip()
                    if mode=='command':
                        matched,remainder=split_wake(command,wake)
                        if matched:command=remainder
                if prefix:command=(prefix+' '+command).strip()
                if command and unfinished_command(command) and mode!='continuation':
                    prefix=command;reset('continuation',2.5)
                    emit('transcript',text=prefix,final=False)
                    emit('command_listening',attempt=2)
                    continue
                if not command or unfinished_command(command):
                    emit('timeout');return
                emit('transcript',text=command,final=True)
                emit('utterance',text=command)
                return
            emit('cancelled')
    finally:
        stop_live()


def listen_once_live(model,device,cancel,*,microphone,transcribe,emit):
    """Push-to-talk uses the same recognizer and preview path as wake commands."""
    import numpy as np
    segment=Segmenter(silence=.6,maximum=30,minimum=.09,floor=.0025,noise_ratio=2.8,onset=2)
    start=time.monotonic();last_level=0;last_text=''
    def display(text):
        nonlocal last_text
        if text!=last_text:
            last_text=text;emit('transcript',text=text,final=False)
    live=LiveWhisper(model,transcribe,display,lambda value:emit('transcript_status',status=value))
    emit('transcript_status',status='warming')
    try:
        with microphone(device) as mic:
            while not (cancel and cancel.is_set()):
                frame=mic.read();now=time.monotonic()
                if now-start>=8 and not segment.frames:
                    emit('timeout');return
                if frame is None:continue
                level=float(np.sqrt(np.mean(frame*frame)))
                if now>=last_level:
                    emit('level',level=min(1,level/.06));last_level=now+.15
                result=segment.push(frame,level)
                if result is not None:
                    if not result:continue
                    live.close()
                    emit('transcript_status',status='finalizing')
                    text=transcribe(model,np.concatenate(result),False)
                    emit('transcript',text=text,final=True)
                    if text:emit('utterance',text=text)
                    else:emit('timeout')
                    return
                if segment.frames:live.push(segment.frames,segment.dt)
            emit('cancelled')
    finally:
        live.close()
