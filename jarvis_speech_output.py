"""Cached acknowledgements and cancellable, sentence-by-sentence local playback."""
import base64
import random
import re
import threading
from collections import deque
from pathlib import Path

from jarvis_voice_v2 import ACKS, DEFAULT_VOICE, VOICE_NAMES


def speech_chunks(text, limit=160):
    text=re.sub(r'```[\s\S]*?```',' Code is available in the command stream. ',str(text))
    text=re.sub(r'https?://\S+',' link ',text)
    text=re.sub(r'[#*_`]+','',text)
    text=' '.join(text.split())[:2000]
    chunks=[]
    for sentence in re.split(r'(?<=[.!?])\s+',text):
        while len(sentence)>limit:
            cut=sentence.rfind(' ',0,limit+1)
            if cut<limit//2:cut=limit
            chunks.append(sentence[:cut].strip());sentence=sentence[cut:].strip()
        if not sentence:continue
        if chunks and len(chunks[-1])+len(sentence)+1<=limit:
            chunks[-1]+=' '+sentence
        else:chunks.append(sentence)
    return chunks


def play_wave(data):
    import winsound
    winsound.PlaySound(data,winsound.SND_MEMORY|winsound.SND_NODEFAULT)


def stop_wave():
    try:
        import winsound
        winsound.PlaySound(None,0)
    except (ImportError,OSError,RuntimeError):pass


class SpeechOutput:
    def __init__(self,assets,speaker,play=play_wave,stop=stop_wave):
        self.root=Path(assets)/'enhanced'/'acks';self.speaker=speaker
        self.play=play;self.stop=stop;self.voice=DEFAULT_VOICE
        self.lock=threading.RLock();self.generation=0;self.closed=False
        self.pending=deque();self.texts=deque();self.ready=threading.Condition(self.lock)
        self.bags={};self.last={};self.thread=threading.Thread(target=self._loop,name='jarvis-speech',daemon=True)
        self.thread.start()
        self.synthesis=threading.Thread(target=self._synthesize,name='jarvis-synthesis',daemon=True)
        self.synthesis.start()
        threading.Thread(target=self._warm,name='jarvis-tts-warm',daemon=True).start()
    def _warm(self):
        try:self.speaker.warm()
        except (OSError,RuntimeError,ValueError):pass
    def _ack(self,voice):
        bag=self.bags.setdefault(voice,[])
        if not bag:
            bag.extend(range(len(ACKS)));random.shuffle(bag)
            if bag[-1]==self.last.get(voice) and len(bag)>1:bag[0],bag[-1]=bag[-1],bag[0]
        index=bag.pop();self.last[voice]=index
        return self.root/voice/f'{index:02}.wav'
    def begin(self,ack=True):
        with self.ready:
            self.generation+=1;self.pending.clear();self.texts.clear();self.stop()
            if ack and not self.closed:
                self.pending.append((self.generation,'ack',self._ack(self.voice),self.voice))
                self.ready.notify_all()
            return self.generation
    def reply(self,text,generation):
        with self.ready:
            if self.closed or generation!=self.generation:return
            for chunk in speech_chunks(text):
                self.texts.append((generation,chunk,self.voice))
            self.ready.notify_all()
    def set_voice(self,voice):
        if not isinstance(voice,str) or voice not in VOICE_NAMES:raise ValueError('Unknown voice')
        with self.ready:self.voice=voice
    def sample(self,voice):
        if not isinstance(voice,str) or voice not in VOICE_NAMES:raise ValueError('Unknown voice')
        return base64.b64encode((self.root/voice/'sample.wav').read_bytes()).decode('ascii')
    def _synthesize(self):
        while True:
            with self.ready:
                self.ready.wait_for(lambda:self.closed or self.texts)
                if self.closed:return
                generation,text,voice=self.texts.popleft()
            try:
                data=base64.b64decode(self.speaker.synthesize(text,voice))
                with self.ready:
                    if not self.closed and generation==self.generation:
                        self.pending.append((generation,'wave',data,voice));self.ready.notify_all()
            except (OSError,RuntimeError,ValueError):continue
    def _loop(self):
        while True:
            with self.ready:
                self.ready.wait_for(lambda:self.closed or self.pending)
                if self.closed:return
                generation,kind,value,voice=self.pending.popleft()
            try:
                data=value.read_bytes() if kind=='ack' else value
                with self.lock:
                    if self.closed or generation!=self.generation:continue
                self.play(data)
            except (OSError,RuntimeError,ValueError):continue
    def close(self):
        with self.ready:
            self.closed=True;self.generation+=1;self.pending.clear();self.texts.clear();self.stop();self.ready.notify_all()
        self.thread.join(timeout=3)
