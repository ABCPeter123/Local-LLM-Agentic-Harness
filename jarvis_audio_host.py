"""Local CPU speech worker. Run with the dedicated Jarvis voice environment."""
import argparse
import base64
import io
import json
import os
from pathlib import Path
import sys
import time
import wave

from jarvis_audio_core import Segmenter,split_wake,usable_segments
from jarvis_voice_assets import voice_path


def emit(event,**data):
    print(json.dumps({'event':event,**data},ensure_ascii=True),flush=True)


def capture(device=None,wait=15,on_level=lambda level:None):
    import numpy as np
    import sounddevice as sd
    rate=16000;block=480;segment=Segmenter()
    start=time.monotonic();last=0
    with sd.InputStream(samplerate=rate,channels=1,dtype='float32',blocksize=block,device=device) as stream:
        while True:
            frame,overflow=stream.read(block)
            if overflow:continue
            frame=frame[:,0].copy()
            level=float(np.sqrt(np.mean(frame*frame)))
            now=time.monotonic()
            if now-last>.2:
                on_level(min(1.0,level/.06));last=now
            result=segment.push(frame,level)
            if result:
                on_level(0)
                return np.concatenate(result)
            if now-start>=wait and not segment.frames:
                on_level(0);return None


def transcribe(model,audio,wake=False):
    if audio is None:return ''
    segments,_=model.transcribe(audio,language='en',beam_size=3,condition_on_previous_text=False,
                                vad_filter=False)
    return usable_segments(segments)


def render_wave(voice,text):
    from piper_tts import SynthesisConfig
    out=io.BytesIO()
    with wave.open(out,'wb') as wav:
        voice.synthesize_wav(text[:700],wav,syn_config=SynthesisConfig(
            length_scale=1.08,noise_scale=.5,noise_w_scale=.65,sentence_silence=.18))
    return out.getvalue()


def speak(voice,text):
    import winsound
    winsound.PlaySound(render_wave(voice,text),winsound.SND_MEMORY)


def tts_loop(assets):
    from piper_tts import PiperVoice
    voice=PiperVoice.load(str(voice_path(assets)))
    emit('ready',voice='Piper Cori',backend='neural')
    for line in sys.stdin:
        try:
            request=json.loads(line)
            if request.get('op')=='close':break
            if request.get('op')!='synthesize':raise ValueError('Unknown operation')
            audio=render_wave(voice,str(request.get('text','')))
            emit('audio',data=base64.b64encode(audio).decode('ascii'))
        except Exception as exc:emit('error',message=str(exc))


def listen(model,voice,wake,device):
    while True:
        audio=capture(device,on_level=lambda level:emit('level',level=level))
        text=transcribe(model,audio,True)
        matched,command=split_wake(text,wake)
        if not matched:continue
        emit('wake',text=wake)
        if command:
            emit('utterance',text=command);return
        speak(voice,'Yes?')
        for attempt in range(2):
            emit('command_listening',attempt=attempt+1)
            command=transcribe(model,capture(device,wait=12,on_level=lambda level:emit('level',level=level)),False)
            if command:
                matched,remainder=split_wake(command,wake)
                if matched:command=remainder
                if command:emit('utterance',text=command);return
            if attempt==0:emit('retry',message='No command detected. Listening again.')
        emit('timeout');return


def main():
    p=argparse.ArgumentParser();p.add_argument('--assets',type=Path,required=True)
    p.add_argument('--wake',default='Hey Jarvis');p.add_argument('--list-devices',action='store_true')
    p.add_argument('--tts-only',action='store_true')
    a=p.parse_args()
    try:
        if a.tts_only:
            tts_loop(a.assets);return 0
        import sounddevice as sd
        if a.list_devices:
            print(sd.query_devices());return 0
        from faster_whisper import WhisperModel
        from piper_tts import PiperVoice
        device=os.environ.get('JARVIS_MIC_DEVICE')
        if device and device.isdigit():device=int(device)
        model=WhisperModel(str(a.assets/'whisper'),device='cpu',compute_type='int8',
                           cpu_threads=min(4,os.cpu_count() or 2),local_files_only=True)
        voice=PiperVoice.load(str(voice_path(a.assets)))
        # Verify that the selected input device can actually open.
        sd.check_input_settings(device=device,samplerate=16000,channels=1,dtype='float32')
        emit('ready',culture='en-GB',voice='Piper Cori',backend='neural')
        for line in sys.stdin:
            try:
                request=json.loads(line);op=request.get('op')
                if op=='listen':listen(model,voice,a.wake,device)
                elif op=='listen_once':
                    command=transcribe(model,capture(device,wait=12,on_level=lambda level:emit('level',level=level)))
                    if command:emit('utterance',text=command)
                    else:emit('timeout')
                elif op=='say':
                    speak(voice,str(request.get('text','')));emit('spoken')
                elif op=='close':break
                else:emit('error',message='Unknown voice operation')
            except Exception as exc:emit('error',message=str(exc))
    except Exception as exc:
        emit('error',message=str(exc));return 1
    return 0


if __name__=='__main__':raise SystemExit(main())
