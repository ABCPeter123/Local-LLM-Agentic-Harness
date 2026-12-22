"""Isolated local transcription worker for short phone recordings."""
import argparse
import base64
import io
import json
from pathlib import Path
import struct
import sys
import wave

MAX_AUDIO_BYTES=4_000_000
MAX_SECONDS=45


def emit(event,**data):
    print(json.dumps({'event':event,**data},ensure_ascii=True),flush=True)


def checked_audio(data):
    if not isinstance(data,str) or len(data)>5_333_336:raise ValueError('Recording is too large')
    raw=base64.b64decode(data,validate=True)
    if not raw or len(raw)>MAX_AUDIO_BYTES:raise ValueError('Invalid recording size')
    # The phone sends mono 16 kHz PCM WAV. Validate its header and length without
    # decoding it twice before recognition.
    try:
        with wave.open(io.BytesIO(raw),'rb') as media:
            if (media.getnchannels()!=1 or media.getsampwidth()!=2 or
                    media.getframerate()!=16000 or media.getcomptype()!='NONE'):
                raise ValueError('Recording must be mono 16 kHz PCM WAV')
            frames=media.getnframes()
            if not 0<frames<=16000*MAX_SECONDS:raise ValueError('Invalid recording duration')
            if len(media.readframes(frames))!=frames*2:raise ValueError('Recording is truncated')
    except (wave.Error,EOFError,RuntimeError,struct.error,OverflowError) as exc:
        raise ValueError('Invalid WAV recording') from exc
    return io.BytesIO(raw)


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--assets',type=Path,required=True)
    args=parser.parse_args()
    try:
        import numpy as np
        from jarvis_parakeet import Parakeet
        model=Parakeet()
        emit('ready')
        for line in sys.stdin:
            try:
                request=json.loads(line)
                if request.get('op')=='close':break
                if request.get('op')=='warm':
                    model.transcribe_audio(np.full(16000,.0001,dtype=np.float32))
                    emit('warmed');continue
                if request.get('op')!='transcribe':raise ValueError('Unknown operation')
                audio=checked_audio(request.get('data'))
                with wave.open(audio,'rb') as wav:
                    samples=np.frombuffer(wav.readframes(wav.getnframes()),dtype='<i2').astype(np.float32)/32768.
                text=model.transcribe_audio(samples)[:12000]
                emit('transcript',text=text)
            except Exception as exc:emit('error',message=str(exc)[:300])
    except Exception as exc:
        emit('error',message='Local transcription unavailable: '+str(exc)[:300]);return 1
    return 0


if __name__=='__main__':raise SystemExit(main())
