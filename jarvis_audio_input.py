"""Persistent microphone connection and independent level reporting."""
import threading
import time


class AudioInput:
    def __init__(self,device,factory,emit):
        self.device=device;self.factory=factory;self.emit=emit
        self.lock=threading.Lock();self.stop=threading.Event()
        self.mic=None;self.health='';self.thread=None
        self.speech_gate=None

    def _health(self,state,message=''):
        if state!=self.health:
            self.health=state;self.emit('audio_health',status=state,message=message)

    def _detach(self,expected=None):
        with self.lock:
            if expected is not None and self.mic is not expected:return
            mic,self.mic=self.mic,None
        if mic:
            try:mic.__exit__(None,None,None)
            except Exception:pass

    def _connect(self):
        try:
            mic=self.factory(self.device).__enter__()
        except Exception as exc:
            self._health('reconnecting',str(exc));return False
        with self.lock:self.mic=mic
        self._health('connected');return True

    def start(self):
        self.thread=threading.Thread(target=self._monitor,name='jarvis-microphone',daemon=True)
        self.thread.start()
        return self

    def _monitor(self):
        delay=.5
        while not self.stop.is_set():
            with self.lock:mic=self.mic
            try:stalled=bool(mic and (time.monotonic()-mic.last_callback>2 or not mic.stream.active))
            except Exception:stalled=True
            if stalled:
                self._detach(mic);mic=None
                self._health('reconnecting','Microphone stopped receiving audio')
            if not mic:
                if not self._connect():
                    self.emit('level',level=0)
                    self.stop.wait(delay);delay=min(8,delay*2);continue
                delay=.5
                with self.lock:mic=self.mic
            self.emit('level',level=mic.latest_level)
            self.stop.wait(.1)

    def __enter__(self):return self
    def __exit__(self,*exc):pass

    def read(self):
        with self.lock:mic=self.mic
        if not mic:
            self.stop.wait(.1);return None
        try:return mic.read()
        except (OSError,RuntimeError):
            # The monitor owns reconnects and closes the old stream.
            self._detach(mic);return None

    def pending_speech(self):
        with self.lock:mic=self.mic
        return bool(mic and mic.pending_speech())

    def drain(self):
        with self.lock:mic=self.mic
        return mic.drain() if mic else []

    def discard_before(self,when):
        with self.lock:mic=self.mic
        if mic:mic.discard_before(when)

    def close(self):
        self.stop.set()
        if self.thread:self.thread.join(timeout=5)
        self._detach()
