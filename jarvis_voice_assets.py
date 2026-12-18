"""Pinned model locations for the local voice installation."""
from pathlib import Path
import argparse
import os
from functools import lru_cache
import json
import shutil

VOICE_REPO='rhasspy/piper-voices'
VOICE_REV='3001aba6a7e29fca16fd6174d4fac367951b7929'
VOICE_PREFIX='en/en_GB/cori/high'
VOICE_FILE='en_GB-cori-high.onnx'
WHISPER_REPO='Systran/faster-whisper-base.en'
WHISPER_REV='fad79c08a643e3aa623adfae1c1861e50438482d'
READY_VERSION=1


def get_model(assets=None):
    """Load the installed local Whisper model on demand."""
    if assets is None:
        assets=os.environ.get('JARVIS_VOICE_ASSETS') or str(
            Path(os.environ.get('LOCALAI_ROOT',r'E:\LocalAI'))/'jarvis-voice')
    return _load_model(str(Path(assets).resolve()))


@lru_cache(maxsize=2)
def _load_model(assets):
    folder=Path(assets)/'whisper'
    if not (folder/'model.bin').is_file():
        raise FileNotFoundError('Local Whisper model missing. Install the Jarvis voice pack first: '+str(folder))
    from faster_whisper import WhisperModel
    return WhisperModel(str(folder),device='cpu',compute_type='int8',
                        cpu_threads=min(3,os.cpu_count() or 2),local_files_only=True)


def voice_path(assets):
    return Path(assets)/'voice'/VOICE_PREFIX/VOICE_FILE


def installed(assets):
    assets=Path(assets)
    try:
        marker=json.loads((assets/'ready.json').read_text(encoding='utf8'))
        return (marker.get('version')==READY_VERSION and
                (assets/'venv'/'Scripts'/'python.exe').is_file() and
                voice_path(assets).is_file() and
                voice_path(assets).with_suffix('.onnx.json').is_file() and
                (assets/'whisper'/'model.bin').is_file() and
                (assets/'whisper'/'tokenizer.json').is_file())
    except (OSError,ValueError,AttributeError):return False


def prepare(assets):
    from huggingface_hub import snapshot_download
    assets=Path(assets);assets.mkdir(parents=True,exist_ok=True)
    marker=assets/'ready.json'
    if marker.exists():marker.unlink()
    snapshot_download(VOICE_REPO,revision=VOICE_REV,local_dir=str(assets/'voice'),
        allow_patterns=[f'{VOICE_PREFIX}/{VOICE_FILE}',f'{VOICE_PREFIX}/{VOICE_FILE}.json',
                        f'{VOICE_PREFIX}/MODEL_CARD'])
    snapshot_download(WHISPER_REPO,revision=WHISPER_REV,local_dir=str(assets/'whisper'),
        allow_patterns=['config.json','model.bin','tokenizer.json','vocabulary.txt','preprocessor_config.json','README.md'])
    # Load both models and synthesize a sample before marking the installation ready.
    from faster_whisper import WhisperModel
    from piper_tts import PiperVoice
    import io,wave
    WhisperModel(str(assets/'whisper'),device='cpu',compute_type='int8',local_files_only=True,cpu_threads=2)
    voice=PiperVoice.load(str(voice_path(assets)))
    output=io.BytesIO()
    with wave.open(output,'wb') as wav:voice.synthesize_wav('Jarvis voice is ready.',wav)
    if len(output.getvalue())<100:raise RuntimeError('Voice synthesis produced no audio')
    marker.write_text(json.dumps({'version':READY_VERSION,'voice':'Cori high','recognition':'base.en'},indent=2),encoding='utf8')
    print('Local voice models verified:',assets,flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--assets',required=True,type=Path)
    prepare(p.parse_args().assets)

