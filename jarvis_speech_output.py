"""Cached acknowledgements and cancellable, sentence-by-sentence local playback."""
import base64
import hashlib
import os
import random
import re
import tempfile
import threading
from collections import deque, OrderedDict
from pathlib import Path

from jarvis_voice_v2 import ACKS, DEFAULT_VOICE, VOICE_NAMES


def speech_text(text):
    text=re.sub(r'```[\s\S]*?```',' Code is available in the command stream. ',str(text))
    text=re.sub(r'https?://\S+',' link ',text)
    text=re.sub(r'[#*_`]+','',text)
    return ' '.join(text.split())[:2000]


def first_chunk(text):
    """Return a stable first phrase as soon as a boundary is available."""
    for match in re.finditer(r'[.!?](?=\s|$)|,(?=\s)',text):
        end=match.end()
        if end>64:break
        if match.group()==',' and end<28:continue
        return text[:end].strip(),text[end:].strip()
    if len(text)>64:
        cut=text.rfind(' ',0,57)
        if cut>=28:return text[:cut].strip(),text[cut:].strip()
    return None,text


def stable_first_phrase(text):
    """Return a complete opening sentence from a growing response."""
    if '`' in text or 'http' in text.lower():return None
    text=speech_text(text)
    match=re.search(r'[.!?](?=\s)',text)
    if not match or match.end()>160:return None
    return text[:match.end()].strip()


def speech_chunks(text, limit=160):
    text=speech_text(text)
    chunks=[]
    first,rest=first_chunk(text)
    if first and len(first)<=limit:
        chunks.append(first);text=rest
    for sentence in re.split(r'(?<=[.!?])\s+',text):
        while len(sentence)>limit:
            cut=sentence.rfind(' ',0,limit+1)
            if cut<limit//2:cut=limit
            chunks.append(sentence[:cut].strip());sentence=sentence[cut:].strip()
        if not sentence:continue
        chunks.append(sentence)
    return chunks


def play_wave(data,cancel=None):
    from jarvis_waveout import output
    output.play(data,cancel)


def stop_wave():
    from jarvis_waveout import output
    output.stop()


class SpeechOutput:
    def __init__(self,assets,speaker,play=play_wave,stop=stop_wave,*,precache_common=False):
        self.root=Path(assets)/'enhanced'/'acks';self.speaker=speaker
        self.precache_common=precache_common
        self.common_dir=Path(assets)/'reply-cache-v1'
        self.play=play;self.stop=stop;self.voice=DEFAULT_VOICE
        self.lock=threading.RLock();self.generation=0;self.closed=False
        self.pending=deque();self.texts=deque();self.ready=threading.Condition(self.lock)
        self.synth_active=False;self.play_active=False;self.play_cancel=threading.Event()
        self.warm_texts=deque();self.common=deque();self.cache=OrderedDict();self.preview_key=None;self.on_play=None
        self.bags={};self.last={};self.thread=threading.Thread(target=self._loop,name='jarvis-speech',daemon=True)
        self.thread.start()
        self.synthesis=threading.Thread(target=self._synthesize,name='jarvis-synthesis',daemon=True)
        self.synthesis.start()
        threading.Thread(target=self._warm,name='jarvis-tts-warm',daemon=True).start()
    def _warm(self):
        try:self.speaker.warm()
        except (OSError,RuntimeError,ValueError):return
        with self.ready:
            if self.closed or not self.precache_common:return
            self._queue_common(self.voice)
    def _common_path(self,voice,text):
        key=hashlib.sha256((voice+'\0'+text).encode('utf8')).hexdigest()
        return self.common_dir/(key+'.wav')
    def _queue_common(self,voice):
        for text in ('I am here and ready to help. How about you?',
                     'You are welcome.','Hey. What would you like to work on?'):
            # Match the chunks used by reply(), including multi-sentence greetings.
            for chunk in speech_chunks(text):
                key=(voice,chunk)
                if key in self.cache or key in self.common:continue
                try:
                    data=self._common_path(voice,chunk).read_bytes()
                    if data[:4]!=b'RIFF' or data[8:12]!=b'WAVE':raise ValueError('Invalid wave')
                    self.cache[key]=data
                except (OSError,ValueError):self.common.append(key)
        self.ready.notify_all()
    def _save_common(self,voice,text,data):
        temporary=None
        try:
            self.common_dir.mkdir(parents=True,exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=self.common_dir,delete=False) as f:
                f.write(data);temporary=f.name
            os.replace(temporary,self._common_path(voice,text))
        except OSError:pass
        finally:
            if temporary:
                try:os.unlink(temporary)
                except FileNotFoundError:pass
    def _ack(self,voice):
        bag=self.bags.setdefault(voice,[])
        if not bag:
            bag.extend(range(len(ACKS)));random.shuffle(bag)
            if bag[-1]==self.last.get(voice) and len(bag)>1:bag[0],bag[-1]=bag[-1],bag[0]
        index=bag.pop();self.last[voice]=index
        return self.root/voice/f'{index:02}.wav'
    def begin(self,ack=True):
        with self.ready:
            self.play_cancel.set();self.play_cancel=threading.Event()
            self.generation+=1;self.pending.clear();self.texts.clear();self.warm_texts.clear();self.preview_key=None;self.stop()
            if ack and not self.closed:
                self.pending.append((self.generation,'ack',self._ack(self.voice),self.voice))
                self.ready.notify_all()
            return self.generation
    def prewarm(self,text,generation):
        """Synthesize a complete first sentence ahead of a confirmed reply."""
        if chr(96)*3 in text: return
        first,_=first_chunk(speech_text(text))
        if not first:return
        key=(self.voice,first)
        with self.ready:
            if self.closed or generation!=self.generation or key==self.preview_key:return
            self.preview_key=key
            if key not in self.cache:
                self.warm_texts.clear();self.warm_texts.append((generation,key[1],key[0]))
                self.ready.notify_all()
    def reply(self,text,generation):
        with self.ready:
            if self.closed or generation!=self.generation:return
            for chunk in speech_chunks(text):
                self.texts.append((generation,chunk,self.voice))
            self.ready.notify_all()
    def set_voice(self,voice):
        if not isinstance(voice,str) or voice not in VOICE_NAMES:raise ValueError('Unknown voice')
        with self.ready:
            self.voice=voice
            if self.precache_common:self._queue_common(voice)
    def sample(self,voice):
        if not isinstance(voice,str) or voice not in VOICE_NAMES:raise ValueError('Unknown voice')
        return base64.b64encode((self.root/voice/'sample.wav').read_bytes()).decode('ascii')
    def _synthesize(self):
        while True:
            with self.ready:
                self.ready.wait_for(lambda:self.closed or self.texts or self.warm_texts or self.common)
                if self.closed:return
                common=not self.texts and not self.warm_texts
                warm=not bool(self.texts)
                if common:
                    voice,text=self.common.popleft();generation=-1
                else:generation,text,voice=(self.warm_texts if warm else self.texts).popleft()
                self.synth_active=not common
                key=(voice,text)
                data=self.cache.get(key)
            try:
                if data is None:data=base64.b64decode(self.speaker.synthesize(text,voice))
                if common:self._save_common(voice,text,data)
                with self.ready:
                    if not self.closed and (common or generation==self.generation):
                        self.cache[key]=data;self.cache.move_to_end(key)
                        while len(self.cache)>32:self.cache.popitem(last=False)
                        if not warm:self.pending.append((generation,'wave',data,voice))
                        self.ready.notify_all()
            except (OSError,RuntimeError,ValueError):pass
            finally:
                with self.ready:self.synth_active=False;self.ready.notify_all()
    def wait_idle(self,generation,cancel):
        with self.ready:
            while not self.closed and generation==self.generation and not cancel.is_set():
                if not (self.pending or self.texts or self.synth_active or self.play_active):return True
                self.ready.wait(.1)
            return False
    def _loop(self):
        while True:
            with self.ready:
                self.ready.wait_for(lambda:self.closed or self.pending)
                if self.closed:return
                generation,kind,value,voice=self.pending.popleft()
                if self.closed or generation!=self.generation:continue
                self.play_active=True;cancel=self.play_cancel
            try:
                data=value.read_bytes() if kind=='ack' else value
                if self.on_play and not cancel.is_set():
                    try:self.on_play()
                    except (OSError,RuntimeError,ValueError):pass
                # Playback must not hold the lock needed by begin() to interrupt it.
                if self.play is play_wave:self.play(data,cancel)
                elif not cancel.is_set():self.play(data)
            except (OSError,RuntimeError,ValueError):pass
            finally:
                with self.ready:self.play_active=False;self.ready.notify_all()
    def close(self):
        with self.ready:
            self.closed=True;self.play_cancel.set();self.play_cancel=threading.Event()
            self.generation+=1;self.pending.clear();self.texts.clear();self.warm_texts.clear();self.preview_key=None;self.stop();self.ready.notify_all()
        self.thread.join(timeout=3)
