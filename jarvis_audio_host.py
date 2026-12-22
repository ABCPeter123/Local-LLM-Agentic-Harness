"""Local CPU speech worker. Run with the dedicated Jarvis voice environment."""
import argparse
import base64
import io
import json
import os
import queue
import threading
from contextlib import nullcontext
from pathlib import Path
import sys
import time
import wave

from jarvis_audio_core import Segmenter,split_wake,usable_segments,unfinished_command
from jarvis_voice_assets import voice_path
from jarvis_voice_v2 import enhanced, DEFAULT_VOICE, VOICE_NAMES, VOSK_DIR


_output_lock=threading.Lock()


def emit(event,**data):
    with _output_lock:
        print(json.dumps({'event':event,**data},ensure_ascii=True),flush=True)


def input_rate(sd,device=None):
    """Select a supported device rate and convert to Whisper's 16 kHz."""
    rates=[16000]
    try:rates.append(int(sd.query_devices(device,'input')['default_samplerate']))
    except (ValueError,KeyError,TypeError):pass
    rates.extend((48000,44100,32000))
    for rate in dict.fromkeys(rates):
        try:
            sd.check_input_settings(device=device,samplerate=rate,channels=1,dtype='float32')
            return rate
        except Exception:continue
    raise ValueError('No supported mono microphone sample rate. Run with --list-devices.')


def resample_frame(frame,rate):
    if rate==16000:return frame
    import numpy as np
    count=round(len(frame)*16000/rate)
    return np.interp(np.arange(count)*rate/16000,np.arange(len(frame)),frame).astype('float32')


class AudioDeviceError(RuntimeError):
    pass


class Microphone:
    """Keep capturing while recognition runs so the start of a command is retained."""
    def __init__(self,device=None):
        self.device=device;self.frames=queue.Queue(maxsize=300);self.stream=None
        self.last_callback=0;self.dropped_frames=0;self.input_overflows=0;self.latest_level=0.
    def __enter__(self):
        import sounddevice as sd
        import numpy as np
        try:self.rate=input_rate(sd,self.device)
        except Exception as exc:raise AudioDeviceError('Microphone configuration unavailable: '+str(exc)) from exc
        def callback(indata,frames,when,status):
            self.last_callback=time.monotonic()
            if getattr(status,'input_overflow',False):self.input_overflows+=1
            frame=resample_frame(indata[:,0].copy(),self.rate)
            self.latest_level=min(1.,float(np.sqrt(np.mean(frame*frame)))/.06)
            item=(frame,self.last_callback)
            try:self.frames.put_nowait(item)
            except queue.Full:
                self.dropped_frames+=1
                try:self.frames.get_nowait()
                except queue.Empty:pass
                try:self.frames.put_nowait(item)
                except queue.Full:pass
        try:
            self.stream=sd.InputStream(samplerate=self.rate,channels=1,dtype='float32',
                                       blocksize=round(self.rate*.03),device=self.device,callback=callback)
            self.last_callback=time.monotonic();self.stream.start()
        except Exception as exc:
            if self.stream:self.stream.close()
            raise AudioDeviceError('Microphone could not open: '+str(exc)) from exc
        return self
    def __exit__(self,*exc):
        if self.stream:
            try:self.stream.stop()
            except Exception:pass
            finally:self.stream.close()
    def read(self):
        try:return self.frames.get(timeout=.25)[0]
        except queue.Empty:
            if self.stream and (not self.stream.active or time.monotonic()-self.last_callback>2):
                raise AudioDeviceError('Microphone stream stopped receiving audio')
            return None
    def pending_speech(self):
        import numpy as np
        with self.frames.mutex:
            return any(float(np.sqrt(np.mean(frame*frame)))>.006 for frame,_ in self.frames.queue)
    def drain(self):
        frames=[]
        with self.frames.mutex:
            while self.frames.queue:frames.append(self.frames.queue.popleft()[0])
        return frames
    def discard_before(self,when):
        with self.frames.mutex:
            while self.frames.queue and self.frames.queue[0][1]<=when:self.frames.queue.popleft()


def capture(device=None,wait=15,on_level=lambda level:None,*,mic=None,on_partial=None,cancel=None,silence=.36):
    import numpy as np
    segment=Segmenter(silence=silence,maximum=15,minimum=.09,floor=.0025,noise_ratio=2.6,onset=2)
    start=time.monotonic();last=0;partial_sent=False
    with (nullcontext(mic) if mic is not None else Microphone(device)) as source:
        while True:
            if cancel and cancel.is_set():on_level(0);return None
            frame=source.read();now=time.monotonic()
            if frame is None:
                if now-start>=wait and not segment.frames:on_level(0);return None
                continue
            level=float(np.sqrt(np.mean(frame*frame)))
            if now-last>.15:on_level(min(1.0,level/.06));last=now
            result=segment.push(frame,level)
            if result:
                on_level(0);return np.concatenate(result)
            if (on_partial and not partial_sent and segment.frames and
                    len(segment.frames)*segment.dt>=.85 and segment.quiet<.12):
                partial_sent=True
                on_partial(np.concatenate(segment.frames))
            if now-start>=wait and not segment.frames:
                on_level(0);return None


def transcribe(model,audio,wake=False,*,cancel=None):
    if audio is None or (cancel and cancel.is_set()):return ''
    options={'language':'en','beam_size':1 if wake else 2,
             'condition_on_previous_text':False,'vad_filter':False,'without_timestamps':True,
             'temperature':0.0}
    segments,_=model.transcribe(audio,**options)
    if cancel:
        def until_cancelled():
            iterator=iter(segments)
            while not cancel.is_set():
                try:yield next(iterator)
                except StopIteration:return
        return usable_segments(until_cancelled())
    return usable_segments(segments)


def with_microphone_retry(operation,cancel,emit_event=emit):
    """Reopen a disconnected input device a bounded number of times."""
    for attempt in range(3):
        try:return operation()
        except AudioDeviceError as exc:
            if cancel and cancel.is_set():emit_event('cancelled');return
            if attempt==2:raise
            emit_event('transcript_status',status='reconnecting',message=str(exc))
            if cancel:
                if cancel.wait(.5*(attempt+1)):emit_event('cancelled');return
            else:time.sleep(.5*(attempt+1))


def wake_chime():
    """Play a short cached tone without waiting for speech synthesis."""
    if os.name!='nt':return
    try:
        import math,struct,winsound
        rate=22050;n=int(rate*.075)
        samples=b''.join(struct.pack('<h',int(4500*math.sin(2*math.pi*880*i/rate)*
                         min(1,i/100,(n-i)/100))) for i in range(n))
        buf=io.BytesIO()
        with wave.open(buf,'wb') as wav:
            wav.setnchannels(1);wav.setsampwidth(2);wav.setframerate(rate);wav.writeframes(samples)
        winsound.PlaySound(buf.getvalue(),winsound.SND_MEMORY)
    except (OSError,RuntimeError):pass


def render_wave(voice,text):
    from piper_tts import SynthesisConfig
    out=io.BytesIO()
    with wave.open(out,'wb') as wav:
        voice.synthesize_wav(text[:700],wav,syn_config=SynthesisConfig(
            length_scale=1.08,noise_scale=.5,noise_w_scale=.65,sentence_silence=.18))
    return out.getvalue()


def speak(voice,text):
    import winsound
    winsound.PlaySound(render_wave(voice,text),winsound.SND_MEMORY)


def tts_loop(assets):
    if enhanced(assets):
        from jarvis_voice_v2 import KokoroEngine
        engine=KokoroEngine(assets/'enhanced')
        render=lambda text,voice:engine.render(text,voice)
        name='Kokoro Heart'
    else:
        from piper_tts import PiperVoice
        voice=PiperVoice.load(str(voice_path(assets)))
        render=lambda text,_:render_wave(voice,text)
        name='Piper Cori'
    emit('ready',voice=name,backend='neural')
    for line in sys.stdin:
        try:
            request=json.loads(line)
            if request.get('op')=='close':break
            if request.get('op')!='synthesize':raise ValueError('Unknown operation')
            audio=render(str(request.get('text','')),request.get('voice',DEFAULT_VOICE))
            emit('audio',data=base64.b64encode(audio).decode('ascii'))
        except Exception as exc:emit('error',message=str(exc))


def complete_command(model,command,device,mic,cancel,level):
    if not unfinished_command(command):return command
    emit('command_listening',attempt=1)
    extra=transcribe(model,capture(device,wait=2.5,on_level=level,mic=mic,
                                   cancel=cancel,silence=.6))
    if cancel and cancel.is_set():return ''
    return (command+' '+extra).strip() if extra and not unfinished_command(extra) else ''


def listen(model,voice,wake,device,cancel=None,*,mic=None):
    level=lambda value:emit('level',level=value)
    with (nullcontext(mic) if mic is not None else Microphone(device)) as mic:
        while not (cancel and cancel.is_set()):
            heard=False;checked=False
            def partial(audio):
                nonlocal heard,checked
                checked=True
                matched,_=split_wake(transcribe(model,audio,True),wake)
                if matched:
                    heard=True;emit('wake_detected',text=wake)
            audio=capture(device,on_level=level,mic=mic,on_partial=partial,cancel=cancel)
            if cancel and cancel.is_set():emit('cancelled');return
            # Long ordinary speech needs only the initial wake check.
            if checked and not heard and audio is not None and len(audio)>48000:continue
            text=transcribe(model,audio,True)
            matched,command=split_wake(text,wake)
            if not matched:
                # A partial match alone cannot authorize a command.
                if heard:emit('wake_rejected',message='Wake phrase was not confirmed.')
                continue
            emit('wake',text=wake)
            if command:
                command=complete_command(model,command,device,mic,cancel,level)
                if command:emit('utterance',text=command);return
            if not mic.pending_speech():
                wake_chime();mic.discard_before(time.monotonic())
            for attempt in range(2):
                emit('command_listening',attempt=attempt+1)
                command=transcribe(model,capture(device,wait=8,on_level=level,mic=mic,
                                                  cancel=cancel,silence=.6),False)
                if cancel and cancel.is_set():emit('cancelled');return
                if command:
                    matched,remainder=split_wake(command,wake)
                    if matched:command=remainder
                    if command:command=complete_command(model,command,device,mic,cancel,level)
                    if command:emit('utterance',text=command);return
                if attempt==0:emit('retry',message='No command detected. Listening again.')
            emit('timeout');return
        emit('cancelled')


class ListenControl(threading.Event):
    def __init__(self):
        super().__init__()
        self.finish=threading.Event()


def read_requests(requests,followup=None):
    """Read cancellation while the audio thread is capturing or transcribing."""
    current=None
    for line in sys.stdin:
        try:
            request=json.loads(line);op=request.get('op')
            if op=='followup':
                if followup:followup.set()
                continue
            if op=='cancel':
                if current:current.set()
                continue
            if op=='finish':
                if current:current.finish.set()
                continue
            event=ListenControl() if op in ('listen','listen_once','listen_manual') else None
            if event:current=event
            requests.put((request,event))
            if op=='close':return
        except (ValueError,AttributeError):requests.put(({},None))
    if current:current.set()
    requests.put(({'op':'close'},None))


def main():
    p=argparse.ArgumentParser();p.add_argument('--assets',type=Path,required=True)
    p.add_argument('--wake',default='Hey Jarvis');p.add_argument('--list-devices',action='store_true')
    p.add_argument('--tts-only',action='store_true')
    p.add_argument('--probe-seconds',type=int,default=0)
    a=p.parse_args()
    try:
        if a.tts_only:
            tts_loop(a.assets);return 0
        import sounddevice as sd
        if a.list_devices:
            print(sd.query_devices());return 0
        device=os.environ.get('JARVIS_MIC_DEVICE')
        if device and device.isdigit():device=int(device)
        if a.probe_seconds:
            rate=input_rate(sd,device)
            import numpy as np
            end=time.monotonic()+min(30,max(1,a.probe_seconds));levels=[]
            with Microphone(device) as mic:
                while time.monotonic()<end:
                    frame=mic.read()
                    if frame is not None:levels.append(float(np.sqrt(np.mean(frame*frame))))
            emit('probe',sample_rate=rate,frames=len(levels),rms_peak=max(levels,default=0),
                 rms_mean=sum(levels)/max(1,len(levels)),dropped_frames=mic.dropped_frames,
                 input_overflows=mic.input_overflows)
            return 0
        from faster_whisper import WhisperModel
        model=WhisperModel(str(a.assets/'whisper'),device='cpu',compute_type='int8',
                           cpu_threads=min(2,os.cpu_count() or 2),num_workers=2,local_files_only=True)
        def warm_transcription():
            try:
                import numpy as np
                transcribe(model,np.zeros(16000,dtype='float32'),True)
            except (OSError,RuntimeError,ValueError):pass
        threading.Thread(target=warm_transcription,name='jarvis-whisper-warm',daemon=True).start()
        wake_model=None
        if enhanced(a.assets):
            from vosk import Model,SetLogLevel
            SetLogLevel(-1)
            wake_model=Model(str(a.assets/'enhanced'/VOSK_DIR))
        from jarvis_voice_activity import SpeechActivity,load_activity_model
        from jarvis_audio_input import AudioInput
        try:
            activity_model=load_activity_model()
            SpeechActivity(activity_model).push(__import__('numpy').zeros(512,dtype='float32'))
            activity=lambda:SpeechActivity(activity_model)
        except (ImportError,OSError,RuntimeError,ValueError):
            activity=None
        voice=None
        emit('ready',culture='en-US' if wake_model else 'en-GB',voice='Kokoro Heart' if wake_model else 'Piper Cori',backend='neural',speech_activity=bool(activity))
        audio=AudioInput(device,Microphone,emit).start()
        def voice_event(event,**data):
            if event not in ('level','transcript'):emit(event,**data)
        requests=queue.Queue();followup=threading.Event()
        threading.Thread(target=read_requests,args=(requests,followup),daemon=True).start()
        try:
            while True:
                request,cancel=requests.get()
                try:
                    op=request.get('op')
                    if op=='listen':
                        from jarvis_live_audio import listen_conversation
                        listen_conversation(model,wake_model,a.wake,device,cancel,
                            microphone=lambda _:audio,transcribe=transcribe,emit=voice_event,
                            followup=followup,activity=activity,use_wake_detector=wake_model is not None,
                            response_only=True)
                    elif op=='listen_once':
                        from jarvis_live_audio import listen_once_live
                        listen_once_live(model,device,cancel,microphone=lambda _:audio,
                                         transcribe=transcribe,emit=voice_event,activity=activity,response_only=True)
                    elif op=='listen_manual':
                        from jarvis_live_audio import listen_manual
                        listen_manual(model,device,cancel,microphone=lambda _:audio,
                                      transcribe=transcribe,emit=voice_event,response_only=True)
                    elif op=='say':
                        if voice is None:
                            from piper_tts import PiperVoice
                            voice=PiperVoice.load(str(voice_path(a.assets)))
                        speak(voice,str(request.get('text','')));emit('spoken')
                    elif op=='close':break
                    else:emit('error',message='Unknown voice operation')
                except Exception as exc:emit('error',message=str(exc))
        finally:audio.close()
    except Exception as exc:
        emit('error',message=str(exc));return 1
    return 0


if __name__=='__main__':raise SystemExit(main())
