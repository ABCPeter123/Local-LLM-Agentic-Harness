"""Protocol adapter for the isolated neural speech environment."""
from pathlib import Path
import os
import threading

from jarvis_voice import WindowsVoice,VoiceError
from jarvis_voice_assets import installed
from jarvis_voice_v2 import DEFAULT_VOICE,VOICE_NAMES


class NeuralVoice(WindowsVoice):
    def __init__(self,assets,*args,**kwargs):
        super().__init__(*args,**kwargs)
        self.assets=Path(assets).resolve()
    def start(self):
        if os.name!='nt':raise VoiceError('Neural microphone and playback currently require Windows')
        wake,_,_,_=self.options
        python=self.assets/'venv'/'Scripts'/'python.exe'
        host=Path(__file__).with_name('jarvis_audio_host.py').resolve()
        return self._launch([str(python),'-u',str(host),'--assets',str(self.assets),'--wake',wake],120)
    def interrupt(self):
        self._send('cancel')
    def arm_followup(self):
        self._send('followup')
    def finish_listening(self):
        self._send('finish')
    def listen_manual(self,on_event=None):
        return self._listen('listen_manual',on_event)
    def listen_conversation(self,on_event=None):
        return self._listen('listen_conversation',on_event)
    def discard_pending(self):
        self._send('discard')


class NeuralSpeaker:
    """A separate lazy TTS worker for browser replies while the microphone is active."""
    def __init__(self,assets):
        self.assets=Path(assets).resolve();self.worker=None;self.lock=threading.Lock()
    def warm(self):
        with self.lock:
            self._start()
    def _start(self):
        if self.worker is None:
            worker=WindowsVoice()
            python=self.assets/'venv'/'Scripts'/'python.exe'
            host=Path(__file__).with_name('jarvis_audio_host.py').resolve()
            worker._launch([str(python),'-u',str(host),'--assets',str(self.assets),'--tts-only'],120)
            self.worker=worker
    def synthesize(self,text,voice=DEFAULT_VOICE):
        if not isinstance(text,str) or not text.strip() or len(text)>700:
            raise ValueError('Invalid speech text')
        with self.lock:
            try:
                if voice not in VOICE_NAMES:raise ValueError('Unknown voice')
                self._start()
                self.worker._send('synthesize',text=text,voice=voice)
                event=self.worker._event(120)
                if event.get('event')!='audio' or not event.get('data'):raise VoiceError('No speech audio returned')
                return event['data']
            except (OSError,VoiceError):
                if self.worker:self.worker.close();self.worker=None
                raise
    def close(self):
        with self.lock:
            if self.worker:self.worker.close();self.worker=None


def make_voice(root,wake='Hey Jarvis',culture='',voice='',confidence=.55):
    assets=Path(root)/'jarvis-voice'
    if installed(assets):return NeuralVoice(assets,wake,culture,voice,confidence)
    raise VoiceError('Local voice files are incomplete. Run start_jarvis.ps1 to verify the Parakeet setup.')
