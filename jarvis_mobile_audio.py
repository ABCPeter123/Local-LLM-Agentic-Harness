"""Lazy adapter to the isolated local phone transcription worker."""
from pathlib import Path
import threading

from jarvis_voice import WindowsVoice,VoiceError
from jarvis_voice_assets import installed


class MobileTranscriber:
    def __init__(self,assets):
        self.assets=Path(assets).resolve();self.lock=threading.Lock();self.worker=None;self.warmed=False

    @property
    def available(self):return installed(self.assets)

    def _start(self):
        if self.worker is None:
            worker=WindowsVoice()
            python=self.assets/'venv'/'Scripts'/'python.exe'
            script=Path(__file__).with_name('jarvis_mobile_transcribe.py')
            worker._launch([str(python),'-u',str(script),'--assets',str(self.assets)],120)
            self.worker=worker

    def warm(self):
        if not self.available:raise VoiceError('Install the JARVIS voice pack on the PC first')
        with self.lock:
            try:
                self._start()
                if not self.warmed:
                    self.worker._send('warm')
                    if self.worker._event(120).get('event')!='warmed':raise VoiceError('Unexpected warmup response')
                    self.warmed=True
            except (OSError,VoiceError):
                if self.worker:self.worker.close();self.worker=None
                self.warmed=False
                raise

    def transcribe(self,data):
        if not isinstance(data,str) or not data or len(data)>5_333_336:
            raise ValueError('Recording is empty or too large')
        # Reject malformed recordings before they can interrupt the warm worker.
        from jarvis_mobile_transcribe import checked_audio
        checked_audio(data).close()
        if not self.available:raise VoiceError('Install the JARVIS voice pack on the PC first')
        with self.lock:
            try:
                self._start()
                self.worker._send('transcribe',data=data)
                result=self.worker._event(120)
                if result.get('event')!='transcript':raise VoiceError('Unexpected transcription response')
                self.warmed=True
                return result.get('text','')
            except (OSError,VoiceError):
                if self.worker:self.worker.close();self.worker=None
                self.warmed=False
                raise

    def close(self):
        with self.lock:
            if self.worker:self.worker.close();self.worker=None
            self.warmed=False


class MobileVoiceWarmup:
    """Start local audio models in the background when a paired phone opens."""
    def __init__(self,transcriber,speaker):
        self.services=[service for service in (transcriber,speaker) if service is not None]
        self.lock=threading.Lock();self.running=set()

    def start(self):
        for service in self.services:
            with self.lock:
                if service in self.running:continue
                self.running.add(service)
            def warm(item=service):
                try:item.warm()
                except (OSError,VoiceError):pass
                finally:
                    with self.lock:self.running.discard(item)
            threading.Thread(target=warm,name='jarvis-phone-audio-warm',daemon=True).start()
