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
    # decoding it twice before Whisper reads it.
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
        from jarvis_voice_assets import get_model
        from jarvis_audio_core import usable_segments
        model=get_model(args.assets)
        emit('ready')
        for line in sys.stdin:
            try:
                request=json.loads(line)
                if request.get('op')=='close':break
                if request.get('op')=='warm':
                    # Cached local replies exercise both speech detection and decoding.
                    cache=args.assets/'reply-cache-v1'
                    sample=next((p for p in sorted(cache.glob('*.wav')) if 32000<p.stat().st_size<2_000_000),None)
                    try:
                        if not sample:raise ValueError('No cached speech')
                        segments,_=model.transcribe(str(sample),language='en',beam_size=2,
                            condition_on_previous_text=False,vad_filter=True,without_timestamps=True)
                        for _ in segments:pass
                    except (OSError,ValueError):
                        import numpy as np
                        segments,_=model.transcribe(np.zeros(16000,dtype=np.float32),language='en',beam_size=2,
                            condition_on_previous_text=False,vad_filter=False,without_timestamps=True)
                        for _ in segments:pass
                    emit('warmed');continue
                if request.get('op')!='transcribe':raise ValueError('Unknown operation')
                audio=checked_audio(request.get('data'))
                segments,_=model.transcribe(audio,language='en',beam_size=2,
                    condition_on_previous_text=False,vad_filter=True,without_timestamps=True)
                text=usable_segments(segments)[:12000]
                emit('transcript',text=text)
            except Exception as exc:emit('error',message=str(exc)[:300])
    except Exception as exc:
        emit('error',message='Local transcription unavailable: '+str(exc)[:300]);return 1
    return 0


if __name__=='__main__':raise SystemExit(main())
