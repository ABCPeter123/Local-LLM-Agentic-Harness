"""Streaming local wake detection. Whisper confirms the phrase before a command runs."""
from collections import deque
import json

from jarvis_audio_core import split_wake


class WakeDetector:
    def __init__(self,model,wake,recognizer=None):
        if recognizer is None:
            from vosk import KaldiRecognizer
            for word in wake.lower().split():
                if model.vosk_model_find_word(word)<0:raise ValueError('Wake word is outside the Vosk vocabulary')
            recognizer=KaldiRecognizer(model,16000,json.dumps([wake.lower(),'[unk]']))
        self.rec=recognizer;self.wake=wake;self.stable=0
    def push(self,frame):
        import numpy as np
        pcm=(np.clip(frame,-1,1)*32767).astype('<i2').tobytes()
        final=self.rec.AcceptWaveform(pcm)
        result=json.loads(self.rec.Result() if final else self.rec.PartialResult())
        text=result.get('text' if final else 'partial','')
        matched,_=split_wake(text,self.wake)
        self.stable=self.stable+1 if matched else 0
        if matched and (final or self.stable>=2):
            self.rec.Reset();self.stable=0;return True
        return False
    def reset(self):self.rec.Reset();self.stable=0


class PrefixMic:
    def __init__(self,mic,frames):self.mic=mic;self.frames=deque(frames)
    def read(self):return self.frames.popleft() if self.frames else self.mic.read()


def listen_fast(model,wake_model,wake,device,cancel,*,microphone,capture,transcribe,emit,
                complete_command,chime):
    detector=WakeDetector(wake_model,wake)
    level=lambda value:emit('level',level=value)
    import numpy as np
    with microphone(device) as mic:
        # Retain the phrase and any command spoken without a pause.
        ring=deque(maxlen=55)
        last_level=0
        import time
        while not (cancel and cancel.is_set()):
            frame=mic.read()
            if frame is None:continue
            now=time.monotonic()
            if now-last_level>.15:
                level(min(1,float(np.sqrt(np.mean(frame*frame)))/.06));last_level=now
            ring.append(frame)
            if not detector.push(frame):continue
            emit('wake_detected',text=wake)
            chime()
            audio=capture(device,wait=6,on_level=level,mic=PrefixMic(mic,ring),cancel=cancel,silence=.42)
            ring.clear()
            if cancel and cancel.is_set():emit('cancelled');return
            text=transcribe(model,audio,True)
            matched,command=split_wake(text,wake)
            if not matched:
                emit('wake_rejected',message='Wake phrase was not confirmed.')
                detector.reset();continue
            emit('wake',text=wake)
            if command:
                command=complete_command(model,command,device,mic,cancel,level)
                if command:emit('utterance',text=command);return
            if not mic.pending_speech():mic.discard_before(time.monotonic())
            for attempt in range(2):
                emit('command_listening',attempt=attempt+1)
                command=transcribe(model,capture(device,wait=8,on_level=level,mic=mic,
                                                  cancel=cancel,silence=.45),False)
                if cancel and cancel.is_set():emit('cancelled');return
                if command:
                    matched,remainder=split_wake(command,wake)
                    if matched:command=remainder
                    if command:command=complete_command(model,command,device,mic,cancel,level)
                    if command:emit('utterance',text=command);return
                if attempt==0:emit('retry',message='No command detected. Listening again.')
            emit('timeout');return
        emit('cancelled')
