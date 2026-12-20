"""Local Kokoro speech and Vosk wake assets. Downloads occur only during installation."""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import tempfile
import urllib.request
import wave
import zipfile

VOICE_NAMES={'af_heart':'Heart','af_nicole':'Nicole','af_sarah':'Sarah'}
DEFAULT_VOICE='af_heart'
ACKS=(
    'Request received.', 'I have your request.', 'Understood. Working on it.',
    'On it.', 'I am on it.', 'Got it. Starting now.', 'Request confirmed.',
    'I will get started.', 'Processing your request.', 'All right. Let me check.',
    'Understood. I am starting.', 'Got it.', 'I have that. Working now.',
    'Starting the task.', 'I will take a look.', 'Command received.',
    'Let me handle that.', 'I am checking the workspace.', 'Ready. I am working on it.',
    'I will look into that.', 'Acknowledged. Starting work.', 'Okay. I am on it.',
    'Your request is queued.', 'Understood. Let us begin.',
)
BASE='https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.1/'
DOWNLOADS={
    'kokoro-v1.0.onnx':(BASE+'kokoro-v1.0.onnx','beb0d1848dee9a49da392cc3df26958d46cfa35d321edf434f52949153f0df3a'),
    'voices-v1.0.bin':(BASE+'voices-v1.0.bin','bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d'),
    'vosk.zip':('https://alphacephei.com/vosk/models/vosk-model-small-en-us-0.15.zip',
                '30f26242c4eb449f948e42cb302dd7a686cb29a3423a8367f99ff41780942498'),
}
VOSK_DIR='vosk-model-small-en-us-0.15'


def enhanced(assets):
    root=Path(assets)/'enhanced'
    try:
        marker=json.loads((root/'ready.json').read_text(encoding='utf8'))
        return (marker.get('version')==2 and (root/'kokoro-v1.0.onnx').is_file() and
                (root/'voices-v1.0.bin').is_file() and (root/VOSK_DIR/'am'/'final.mdl').is_file() and
                all((root/'acks'/v/'23.wav').is_file() for v in VOICE_NAMES))
    except (OSError,ValueError,AttributeError):return False


def sha256(path):
    h=hashlib.sha256()
    with Path(path).open('rb') as f:
        for block in iter(lambda:f.read(1024*1024),b''):h.update(block)
    return h.hexdigest()


def download(root,name):
    url,expected=DOWNLOADS[name];dest=root/name
    if dest.is_file() and sha256(dest)==expected:return
    partial=root/(name+'.part')
    try:
        with urllib.request.urlopen(url,timeout=90) as src,partial.open('wb') as out:
            shutil.copyfileobj(src,out,1024*1024)
        if sha256(partial)!=expected:raise RuntimeError('Checksum mismatch: '+name)
        os.replace(partial,dest)
    finally:
        if partial.exists():partial.unlink()


def prepare(assets):
    root=Path(assets)/'enhanced';root.mkdir(parents=True,exist_ok=True)
    marker=root/'ready.json'
    if marker.exists():marker.unlink()
    for name in DOWNLOADS:download(root,name)
    if not (root/VOSK_DIR/'am'/'final.mdl').is_file():
        with zipfile.ZipFile(root/'vosk.zip') as archive:
            for name in archive.namelist():
                path=(root/name).resolve()
                if not path.is_relative_to(root.resolve()) or not name.startswith(VOSK_DIR+'/'):
                    raise ValueError('Unexpected Vosk archive path')
            archive.extractall(root)
    from vosk import Model,KaldiRecognizer,SetLogLevel
    SetLogLevel(-1)
    model=Model(str(root/VOSK_DIR))
    if model.vosk_model_find_word('jarvis')<0:raise RuntimeError('Wake model lacks Jarvis vocabulary')
    KaldiRecognizer(model,16000,'["hey jarvis", "[unk]"]')
    engine=KokoroEngine(root)
    for voice in VOICE_NAMES:
        folder=root/'acks'/voice;folder.mkdir(parents=True,exist_ok=True)
        for i,text in enumerate(ACKS):
            path=folder/f'{i:02}.wav'
            if not path.is_file():path.write_bytes(engine.render(text,voice))
        (folder/'sample.wav').write_bytes(engine.render('Hello. I am ready to help with your next request.',voice))
    marker.write_text(json.dumps({'version':2,'default_voice':DEFAULT_VOICE}),encoding='utf8')
    print('Enhanced voice, wake detector and cached replies verified:',root,flush=True)


class KokoroEngine:
    def __init__(self,root):
        import onnxruntime as ort
        from kokoro_onnx import Kokoro
        root=Path(root);opts=ort.SessionOptions()
        try:threads=int(os.environ.get('JARVIS_TTS_THREADS',min(4,max(1,(os.cpu_count() or 2)//2))))
        except ValueError:threads=2
        opts.intra_op_num_threads=max(1,min(8,threads));opts.inter_op_num_threads=1
        session=ort.InferenceSession(str(root/'kokoro-v1.0.onnx'),sess_options=opts,
                                      providers=['CPUExecutionProvider'])
        self.model=Kokoro.from_session(session,str(root/'voices-v1.0.bin'))
    def render(self,text,voice=DEFAULT_VOICE):
        import numpy as np
        if voice not in VOICE_NAMES:raise ValueError('Unknown voice')
        samples,rate=self.model.create(text,voice=voice,speed=1.05,lang='en-us')
        pcm=(np.clip(samples,-1,1)*32767).astype('<i2').tobytes()
        out=io.BytesIO()
        with wave.open(out,'wb') as wav:
            wav.setnchannels(1);wav.setsampwidth(2);wav.setframerate(rate);wav.writeframes(pcm)
        return out.getvalue()


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--assets',type=Path,required=True)
    prepare(p.parse_args().assets)
