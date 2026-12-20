"""Streaming speech probabilities from the Silero model bundled with faster-whisper."""
class SpeechActivity:
    """Keep recurrent state per stream. Input is mono float32 at 16 kHz."""
    def __init__(self, model):
        import numpy as np
        self.np=np;self.session=model.session
        self.inputs={item.name for item in self.session.get_inputs()}
        self.pending=np.empty(0,dtype='float32')
        self.context=np.zeros(64,dtype='float32')
        self.h=np.zeros((1,1,128),dtype='float32')
        self.c=np.zeros_like(self.h)
        self.state=np.zeros((2,1,128),dtype='float32')
        self.probability=0.;self.active=False

    def push(self, frame):
        np=self.np
        self.pending=np.concatenate((self.pending,np.asarray(frame,dtype='float32')))
        while len(self.pending)>=512:
            chunk=self.pending[:512];self.pending=self.pending[512:]
            audio=np.concatenate((self.context,chunk))[None,:]
            self.context=chunk[-64:].copy()
            if {'h','c'}<=self.inputs:
                prob,self.h,self.c=self.session.run(None,{'input':audio,'h':self.h,'c':self.c})
            elif {'state','sr'}<=self.inputs:
                prob,self.state=self.session.run(None,{'input':audio,'state':self.state,
                                                       'sr':np.array(16000,dtype='int64')})
            else:
                raise RuntimeError('Unsupported speech activity model')
            self.probability=float(np.asarray(prob).reshape(-1)[-1])
            self.active=self.probability >= (.35 if self.active else .55)
        return self.active


def load_activity_model():
    from faster_whisper.vad import get_vad_model
    return get_vad_model()
