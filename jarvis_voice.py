"""Windows offline speech host. No Python audio packages are required."""
import json
import os
import queue
import subprocess
import threading
import time
from pathlib import Path


class VoiceError(RuntimeError):
    pass


class WindowsVoice:
    def __init__(self, wake='Jarvis', culture='', voice='', confidence=0.55, *, popen=subprocess.Popen):
        if not 0 <= confidence <= 1 or not wake.strip() or len(wake) > 40:
            raise ValueError('Invalid wake word or confidence')
        self.events=queue.Queue()
        self.stderr=[]
        self.proc=None
        self.threads=[]
        self.options=(wake,culture,voice,confidence)
        self.popen=popen
        self.send_lock=threading.Lock()
        self.audio_handler=None

    def set_audio_handler(self,handler):
        self.audio_handler=handler

    def start(self):
        if os.name != 'nt':
            raise VoiceError('Windows System.Speech requires Windows')
        wake,culture,voice,confidence=self.options
        script=Path(__file__).with_suffix('.ps1').resolve()
        args=['powershell.exe','-NoLogo','-NoProfile','-NonInteractive','-ExecutionPolicy','Bypass',
              '-File',str(script),'-WakeWord',wake,'-Confidence',str(confidence)]
        if culture:args+=['-Culture',culture]
        if voice:args+=['-VoiceName',voice]
        return self._launch(args,30)

    def _launch(self,args,timeout):
        try:
            self.proc=self.popen(args,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,
                                 text=True,encoding='utf8',errors='replace',bufsize=1)
            self.threads=[threading.Thread(target=self._read,args=(self.proc,),daemon=True),
                          threading.Thread(target=self._read_errors,args=(self.proc,),daemon=True)]
            for thread in self.threads:thread.start()
            event=self._event(timeout)
            if event.get('event')!='ready':
                raise VoiceError(event.get('message','Voice host did not start'))
            return event
        except (OSError,VoiceError):
            self.close()
            raise

    def _read(self,proc):
        try:
            for line in proc.stdout:
                try:
                    value=json.loads(line)
                    if isinstance(value,dict):
                        if self.audio_handler and value.get('event') in ('level','audio_health'):
                            self.audio_handler(value)
                        else:self.events.put(value)
                except ValueError:
                    continue
        finally:
            code=proc.poll()
            if code is None:
                try:code=proc.wait(timeout=.5)
                except subprocess.TimeoutExpired:pass
            detail=f' (exit code {code})' if code is not None else ''
            self.events.put({'event':'error','message':'Voice host exited'+detail})

    def _read_errors(self,proc):
        for line in proc.stderr:
            self.stderr.append(line.strip())
            if len(self.stderr)>10:self.stderr.pop(0)

    def _event(self, timeout=None):
        deadline=None if timeout is None else time.monotonic()+timeout
        while True:
            try:result=self.events.get(timeout=0.25)
            except queue.Empty:
                if deadline is not None and time.monotonic()>=deadline:
                    raise VoiceError('Voice host timed out')
                continue
            if result.get('event')=='error':
                raise VoiceError(result.get('message') or '\n'.join(self.stderr) or 'Voice host failed')
            return result

    def _send(self, op, **fields):
        if not self.proc or self.proc.poll() is not None:raise VoiceError('Voice host is not running')
        try:
            with self.send_lock:
                self.proc.stdin.write(json.dumps({'op':op,**fields},ensure_ascii=True)+'\n')
                self.proc.stdin.flush()
        except (OSError,ValueError) as exc:raise VoiceError(str(exc)) from exc

    def say(self, text):
        self._send('say',text=text[:700])
        event=self._event(120)
        if event.get('event')!='spoken':raise VoiceError('Unexpected voice response')

    def listen(self, on_event=None):
        return self._listen('listen',on_event)

    def listen_once(self, on_event=None):
        return self._listen('listen_once',on_event)

    def _listen(self,op,on_event):
        self._send(op)
        while True:
            event=self._event()
            if on_event:on_event(event)
            if event.get('event')=='utterance':return event.get('text','').strip()
            elif event.get('event') in ('timeout','cancelled'):return ''

    def close(self):
        if self.proc:
            proc,self.proc=self.proc,None
            if proc.poll() is None:
                proc.terminate()
                try:proc.wait(timeout=3)
                except subprocess.TimeoutExpired:proc.kill();proc.wait()
            for thread in self.threads:thread.join(timeout=1)
            for stream in (proc.stdin,proc.stdout,proc.stderr):
                if stream:stream.close()
