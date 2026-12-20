"""Speech segmentation and wake-word parsing, independent of audio devices."""
from collections import deque
import re


class Segmenter:
    """Collect voiced frames with pre-roll, silence hangover and a hard limit."""
    def __init__(self, frame_seconds=.03, silence=.75, maximum=20, minimum=.15, floor=.0035, noise_ratio=3.2, onset=3):
        self.dt=frame_seconds;self.silence=silence;self.maximum=maximum;self.minimum=minimum
        self.floor=floor;self.noise_ratio=noise_ratio;self.onset=onset
        self.pre=deque(maxlen=max(1,round(.45/frame_seconds)))
        self.frames=[];self.noise=.0015;self.run=0;self.voiced=0;self.quiet=0
    def push(self,frame,level,speech=None):
        threshold=max(self.floor,self.noise*self.noise_ratio)
        active=level>=threshold if speech is None else bool(speech)
        if not self.frames:
            self.pre.append(frame)
            if active:self.run+=1
            else:
                self.run=0
                self.noise=min(.025,max(.0004,self.noise*.97+min(level,.02)*.03))
            if self.run>=self.onset:
                self.frames=list(self.pre);self.pre.clear()
                self.voiced=self.run*self.dt;self.quiet=0
            return None
        self.frames.append(frame)
        if active:self.voiced+=self.dt;self.quiet=0
        else:self.quiet+=self.dt
        if self.quiet>=self.silence or len(self.frames)*self.dt>=self.maximum:
            result=self.frames if self.voiced>=self.minimum else []
            self.frames=[];self.pre.clear();self.run=0;self.voiced=0;self.quiet=0
            return result
        return None


def split_wake(text,wake='Jarvis'):
    """Return whether the wake word was heard and any command in the same utterance."""
    words=wake.strip().split()
    if not words:return False,''
    pattern=r'^\s*'+r'[\s,]+'.join(re.escape(w) for w in words)+r'\b'
    match=re.search(pattern,text,re.I)
    if not match:return False,''
    return True,text[match.end():].lstrip(' ,.!?:;-').strip()


def usable_segments(segments):
    return ' '.join(s.text.strip() for s in segments
        if s.text.strip() and not (s.no_speech_prob>.7 and s.avg_logprob<-1.2)).strip()


def unfinished_command(text):
    """Wait briefly when speech ends on an unfinished phrase."""
    return bool(re.search(r'\b(?:and|or|with|the|a|an|to|for|because|then|into|about|of)$',
                          text.strip().rstrip(' ,.!?;:'),re.I))
