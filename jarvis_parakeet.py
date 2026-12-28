"""Local NVIDIA Parakeet TDT 0.6B v3 transcription through sherpa-onnx."""
import json
import os
from pathlib import Path
import sys
import threading


VERSION='1.13.2'
REVISION='ed5d745623472f97cfc2e6c2916ee248798fc5a8'
REPOSITORY='csukuangfj/sherpa-onnx-nemo-parakeet-tdt-0.6b-v3-int8'
FILES={
    'encoder.int8.onnx':(652282294,'1afbe69c1ffdabee94755f42e4daf1d93549131a3da11356bda84fcef0f2c479'),
    'decoder.int8.onnx':(11845274,'0222a86147299d4dee90edf95b6d13827edb42ad8b7c9cf0b2582f030937c0b5'),
    'joiner.int8.onnx':(6355277,'cbd02f3696e9944970111fb439d9c3fd365a80374565f13f2b9c7007d253fc98'),
    'tokens.txt':(93939,'d58544679ea4bc6ac563d1f545eb7d474bd6cfa467f0a6e2c1dc1c7d37e3c35d'),
}


def home():
    default_home = Path(__file__).resolve().parent / 'jarvis-parakeet'
    return Path(os.environ.get('JARVIS_PARAKEET_HOME', str(default_home))).resolve()


def packages(root):
    return Path(root)/('packages-'+VERSION)


def model_dir(root):
    return Path(root)/'parakeet-tdt-0.6b-v3-int8'


def asset_signature(root):
    folder=model_dir(root)
    result={}
    try:
        for name,(size,sha) in FILES.items():
            stat=(folder/name).stat()
            if stat.st_size!=size:return None
            result[name]=[size,stat.st_mtime_ns,sha]
    except OSError:return None
    return result


def assets_ready(root):
    signature=asset_signature(root)
    if signature is None:return False
    try:return json.loads((model_dir(root)/'verified.json').read_text(encoding='utf8'))==signature
    except (OSError,ValueError):return False


class Parakeet:
    def __init__(self,root=None):
        root=Path(root) if root is not None else home()
        if not assets_ready(root):
            raise RuntimeError('Parakeet model is missing. Run start_jarvis.ps1 to install it.')
        if not packages(root).is_dir():
            raise RuntimeError('Parakeet runtime is missing. Run start_jarvis.ps1 to install it.')
        import numpy  # Keep the voice environment's NumPy ahead of the package directory.
        sys.path.insert(0,str(packages(root)))
        import sherpa_onnx
        folder=model_dir(root)
        self.recognizer=sherpa_onnx.OfflineRecognizer.from_transducer(
            encoder=str(folder/'encoder.int8.onnx'),decoder=str(folder/'decoder.int8.onnx'),
            joiner=str(folder/'joiner.int8.onnx'),tokens=str(folder/'tokens.txt'),
            model_type='nemo_transducer',provider='cpu',num_threads=min(4,os.cpu_count() or 2))
        self.lock=threading.Lock()

    def transcribe_audio(self,audio,cancel=None):
        import numpy as np
        if audio is None or (cancel and cancel.is_set()):return ''
        samples=np.asarray(audio,dtype=np.float32).reshape(-1)
        if not samples.size or not np.isfinite(samples).all():return ''
        # Raise very quiet speech to a usable level, while limiting noise gain.
        peak=float(np.max(np.abs(samples)))
        if peak<1e-5:return ''
        if peak<.2:samples=samples*min(8.,.7/peak)
        samples=np.clip(samples,-1.,1.)
        with self.lock:
            if cancel and cancel.is_set():return ''
            stream=self.recognizer.create_stream()
            stream.accept_waveform(16000,samples)
            self.recognizer.decode_stream(stream)
            text=stream.result.text.strip()
        return '' if cancel and cancel.is_set() else text
