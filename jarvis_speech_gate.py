"""Foreground speech endpointing for continuous 16 kHz microphone input."""
from collections import deque
from functools import lru_cache


@lru_cache(maxsize=4)
def _band_window(size):
    import numpy as np
    frequencies=np.fft.rfftfreq(size,1/16000)
    return np.hanning(size),(frequencies>=300)&(frequencies<=3400)


def speech_band(frame):
    """Return the fraction of frame energy in the main speech band."""
    import numpy as np
    window,mask=_band_window(len(frame))
    power=np.abs(np.fft.rfft(frame*window))**2
    return float(power[mask].sum()/max(1e-12,power.sum()))


class ForegroundCapture:
    """Retain pre-roll and distinguish sustained speech from room noise."""
    def __init__(self, dt=.03, silence=.8, settle=.35, maximum=90):
        self.dt=dt
        self.silence=silence
        self.settle=settle
        self.maximum=maximum
        self.floor=.001
        self.pre=deque(maxlen=round(.48/dt))
        self.onset=deque(maxlen=8)
        self.votes=deque(maxlen=6)
        self.levels=deque(maxlen=9)
        self.energy=deque(maxlen=40)
        self.ambient=deque(maxlen=40)
        self.energy_onset=deque(maxlen=10)
        self.recent_energy=deque(maxlen=6)
        self.energy_floor=.001
        self.samples=0
        self.frames=[]
        self.state='idle'
        self.peak=0.
        self.quiet=self.voiced=self.ending=0.

    def reset(self):
        self.pre.clear()
        self.onset.clear()
        self.votes.clear()
        self.levels.clear()
        self.energy_onset.clear()
        self.recent_energy.clear()
        self.frames=[]
        self.state='idle'
        self.peak=self.quiet=self.voiced=self.ending=0.

    @property
    def tentative(self):
        return len(self.votes)>=2 and self.votes[-1] and self.votes[-2]

    def push(self, frame, level, probability=None, band=None):
        level=max(0.,float(level))
        speech_level=level*(max(0.,min(1.,band))**.5 if band is not None else 1.)
        # A lower percentile tracks room level even when the VAD misses quiet speech.
        self.ambient.append(speech_level);self.samples+=1
        self.recent_energy.append(speech_level)
        if len(self.ambient)>=12 and self.samples%4==0:
            ordered=sorted(self.ambient)
            self.energy_floor=max(.0003,ordered[len(ordered)//5])
        steady=(len(self.recent_energy)==6 and max(self.recent_energy)-min(self.recent_energy)
                <max(.00005,max(self.recent_energy)*.2))
        energetic=(len(self.ambient)>=12 and not steady and
                   speech_level>=max(.0007,self.energy_floor*2.1))
        self.energy_onset.append(energetic and len(self.ambient)>=20 and
                                 (probability is None or probability>=.15))
        # Learn the room from non-speech. Keep this estimate across utterances.
        if probability is None or probability<.25:
            if self.state=='idle' or level<self.floor*1.5:
                sample=min(level,.018)
                rate=.06 if sample>self.floor else .035
                cap=.05 if probability is None else .008
                self.floor=min(cap,max(.0003,self.floor*(1-rate)+sample*rate))
        if probability is None:
            self.energy.append(level)
            if len(self.energy)==self.energy.maxlen:
                ordered=sorted(self.energy)
                median=ordered[len(ordered)//2]
                if median>.001 and ordered[35]-ordered[4]<median*.22:
                    self.floor=max(self.floor,median)
        else:self.energy.clear()

        if self.state=='idle':
            self.pre.append(frame)
            if probability is None:
                strict=moderate=level>=max(.0017,self.floor*1.65)
                needed=4
            else:
                strict=probability>=.78 and level>=max(.0012,self.floor*1.45)
                moderate=probability>=.66 and level>=max(.0015,self.floor*1.8)
                needed=6
            self.onset.append((strict,moderate))
            if probability is None:
                if sum(int(a) for a,_ in self.onset)<needed:return None
            elif (sum(int(a) for a,_ in list(self.onset)[-6:])<4 and sum(
                    int(b) for _,b in self.onset)<needed and sum(self.energy_onset)<6):
                return None
            self.frames=list(self.pre)
            self.pre.clear()
            self.state='recording'
            self.peak=max(level,self.floor*1.45)
            self.levels.append(level)
            self.voiced=4*self.dt
            self.quiet=0.
            self.votes.clear()
            return 'start'

        self.frames.append(frame)
        threshold=max(.0013,self.floor*1.4,self.peak*.24)
        if self.state=='ending':
            threshold=max(threshold,self.peak*.32,self.floor*1.55)
        raw=level>=threshold and (probability is None or probability>=.58 or
                                  (energetic and probability>=.1))
        self.votes.append(bool(raw))
        if raw:self.levels.append(level)
        votes=sum(self.votes)
        confirmed=raw and votes>=3
        if confirmed:
            robust=sorted(self.levels)[-min(3,len(self.levels))]
            self.peak=max(self.peak,robust)
            self.voiced+=self.dt
            self.quiet=0.
        else:self.quiet+=self.dt
        if len(self.frames)*self.dt>=self.maximum:return 'limit'
        if self.state=='ending':
            if raw and votes>=4:
                self.state='recording'
                self.ending=0.
                return 'resume'
            self.ending+=self.dt
            if self.ending>=self.settle:return 'ready'
        elif self.quiet>=self.silence:
            if self.voiced<.12:
                self.reset()
                return 'discard'
            self.state='ending'
            self.ending=0.
            return 'end'
        return None


class FastForegroundCapture:
    """Silero endpointing with pre-roll and a short settling period."""
    def __init__(self, dt=.03, silence=.39, settle=.12, maximum=60):
        self.dt=dt;self.silence=silence;self.settle=settle;self.maximum=maximum
        self.pre=deque(maxlen=12);self.votes=deque(maxlen=3)
        self.floor=.0007
        self.reset()

    def reset(self):
        self.pre.clear();self.votes.clear();self.frames=[];self.state='idle'
        self.peak=self.quiet=self.voiced=self.ending=0.

    def push(self, frame, level, probability=None, band=None):
        level=max(0.,float(level))
        onset=(probability>=.50 and level>=.0007) if probability is not None else level>=max(.002,self.floor*2)
        active=(probability>=.35 and level>=.00045) if probability is not None else onset
        if self.state=='idle':
            self.pre.append(frame);self.votes.append(bool(onset))
            if probability is None or probability<.25:
                self.floor=max(.0004,min(.008,self.floor*.97+min(level,.008)*.03))
            if sum(self.votes)<2:return None
            self.frames=list(self.pre);self.pre.clear();self.votes.clear()
            self.state='recording';self.peak=level;self.voiced=2*self.dt
            return 'start'
        self.frames.append(frame)
        self.votes.append(bool(onset))
        if active:
            self.peak=max(self.peak,level);self.voiced+=self.dt;self.quiet=0.
        else:self.quiet+=self.dt
        if len(self.frames)*self.dt>=self.maximum:return 'limit'
        if self.state=='ending':
            if sum(self.votes)>=2:
                self.state='recording';self.ending=0.
                return 'resume'
            self.ending+=self.dt
            if self.ending>=self.settle:return 'ready'
        elif self.quiet>=self.silence:
            if self.voiced<.09:
                self.reset();return 'discard'
            self.state='ending';self.ending=0.;self.votes.clear()
            return 'end'
        return None
