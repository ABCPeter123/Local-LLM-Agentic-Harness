"""Streaming local wake detection with a bounded transcription fallback."""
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
        self.rec=recognizer;self.wake=wake;self.stable=0;self.possible=False
    def push(self,frame):
        import numpy as np
        pcm=(np.clip(frame,-1,1)*32767).astype('<i2').tobytes()
        final=self.rec.AcceptWaveform(pcm)
        result=json.loads(self.rec.Result() if final else self.rec.PartialResult())
        text=result.get('text' if final else 'partial','')
        matched,_=split_wake(text,self.wake)
        # A partial first word can justify a bounded final pass if Vosk misses
        # the rest of the phrase. The final pass still has to confirm the name.
        words=self.wake.lower().split()
        self.possible=self.possible or matched or bool(words and text.lower().split()[:1]==words[:1])
        self.stable=self.stable+1 if matched else 0
        if matched and (final or self.stable>=3):
            self.reset();return True
        return False
    def reset(self):self.rec.Reset();self.stable=0;self.possible=False


def command_after_wake(text,wake,confirmed=False):
    """Strip the wake phrase or accept a command after a streaming match."""
    matched,command=split_wake(text,wake)
    if matched:return matched,command
    import re
    if wake.casefold().strip()=='hey jarvis':
        alias=re.match(r'^\s*hey[\s,]+(?:jervis|jarvus|jarves)\b',text,re.I)
        if alias:return True,text[alias.end():].lstrip(' ,.!?:;-').strip()
    if not confirmed:return False,''
    if wake.casefold().strip()=='hey jarvis':
        # Parakeet can spell the name differently from the streaming detector.
        match=re.search(r'\b(?:hey[\s,]+)?(?:jarvis|jarvus|jervis|jarves)\b',text[:80],re.I)
        if match and len(text[:match.start()].split())<=3:
            return True,text[match.end():].lstrip(' ,.!?:;-').strip()
        if text.strip(' ,.!?:;-').casefold()=='hey':return True,''
    # A false streaming match often decodes as a standalone greeting.
    if text.strip(' ,.!?:;-').casefold() in ('', 'hello', 'hello there', 'hi', 'hi there', 'hey there'):
        return False,''
    return True,text.strip()


def wake_preroll(frames):
    """Keep the latest speech onset with a short lead-in for the final decode."""
    import numpy as np
    frames=list(frames)
    quiet=0;heard=False
    for i in range(len(frames)-1,-1,-1):
        level=float(np.sqrt(np.mean(frames[i]*frames[i])))
        if level>=.001:heard=True
        if not heard:continue
        quiet=quiet+1 if level<.001 else 0
        if quiet>=8:
            return frames[max(0,i+quiet-5):]
    return frames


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
