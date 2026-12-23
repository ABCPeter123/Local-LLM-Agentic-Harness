"""Measure Freefall's real local model paths using synthetic screen and speech input.

Close JARVIS first. No microphone is opened and no desktop actions are sent.
"""
import argparse
import base64
import json
import os
from pathlib import Path
import subprocess
import tempfile
import threading
import time
from types import SimpleNamespace
from unittest.mock import patch

import engine
from jarvis_freefall import FreefallMode


def synthetic_voice(text):
    from jarvis_neural_voice import NeuralSpeaker
    assets = engine.ROOT / 'jarvis-voice'
    speaker = NeuralSpeaker(assets)
    started = time.perf_counter()
    try:
        wav = base64.b64decode(speaker.synthesize(text))
        synthesis = time.perf_counter() - started
        warm_start = time.perf_counter()
        speaker.synthesize('Gravity pulls objects toward each other.')
        warm_synthesis = time.perf_counter() - warm_start
    finally:
        speaker.close()
    # Use the dedicated voice environment for the real Parakeet decoder.
    code = '''
import json, sys, time, wave
import numpy as np
from jarvis_parakeet import Parakeet
with wave.open(sys.argv[1], 'rb') as f:
    rate, channels, width = f.getframerate(), f.getnchannels(), f.getsampwidth()
    assert width == 2
    samples = np.frombuffer(f.readframes(f.getnframes()), dtype='<i2').astype('float32') / 32768
if channels > 1: samples = samples.reshape(-1, channels).mean(axis=1)
if rate != 16000:
    samples = np.interp(np.arange(round(len(samples)*16000/rate))*rate/16000,
                        np.arange(len(samples)), samples).astype('float32')
start = time.perf_counter()
model = Parakeet()
loaded = time.perf_counter()
text = model.transcribe_audio(samples)
print('PROBE_RESULT ' + json.dumps({'text':text,'load_s':loaded-start,'decode_s':time.perf_counter()-loaded}))
'''
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / 'synthetic.wav'
        path.write_bytes(wav)
        proc = subprocess.run([str(assets / 'venv/Scripts/python.exe'), '-B', '-c', code, str(path)],
            cwd=Path(__file__).resolve().parent, capture_output=True, text=True, encoding='utf8',
            errors='replace', timeout=120)
    if proc.returncode:
        raise RuntimeError('Synthetic speech decoding failed: ' + proc.stderr[-500:])
    line = next((line for line in reversed(proc.stdout.splitlines()) if line.startswith('PROBE_RESULT ')), None)
    if not line:raise RuntimeError('Synthetic speech decoder returned no result')
    return {**json.loads(line.removeprefix('PROBE_RESULT ')), 'synthesis_cold_s': synthesis,
            'synthesis_warm_s': warm_synthesis}


class ProbeHub:
    def __init__(self):
        self.stop = threading.Event()
        self.first = None
        self.started = time.perf_counter()

    def progress(self, kind, data):
        if kind == 'freefall_chat_delta' and self.first is None:
            self.first = time.perf_counter() - self.started


def measure(api, text, mode, screen=None, history=()):
    hub = ProbeHub()
    job = SimpleNamespace(text=text, history=list(history), cancel=threading.Event())
    if screen is None:
        result = mode.run(api, job, hub)
    else:
        with patch('PIL.ImageGrab.grab', return_value=screen):
            result = mode.run(api, job, hub)
    return {'first_text_s': hub.first, 'total_s': time.perf_counter()-hub.started, **result}


def planner_probe(api, out):
    """Exercise the actual planner with a synthetic screen and all input disabled."""
    env = os.environ.copy()
    env['JARVIS_FREEFALL_STATE'] = str(out/'planner-state')
    env.pop('JARVIS_FREEFALL_CHECKOUT', None)
    script = Path(__file__).with_name('test_jarvis_freefall_upstream.py')
    events = []
    started = time.perf_counter()
    with (out/'planner-stderr.log').open('w', encoding='utf8') as log:
        proc = subprocess.Popen([os.sys.executable, '-B', '-u', str(script), '--worker'],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log, text=True, encoding='utf8', env=env)
        def collect():
            for line in proc.stdout:
                try:events.append(json.loads(line))
                except ValueError:pass
        reader = threading.Thread(target=collect, daemon=True);reader.start()
        try:
            request = {'port':api.port, 'api_key':api.key, 'live':False, 'max_edge':512,
                       'text':'Move the mouse to the center of the red square, then stop.', 'history':[]}
            proc.stdin.write(json.dumps(request)+'\n');proc.stdin.flush()
            try:proc.wait(timeout=90)
            except subprocess.TimeoutExpired:
                proc.stdin.write('{"kind":"cancel"}\n');proc.stdin.flush()
                try:proc.wait(timeout=3)
                except subprocess.TimeoutExpired:proc.terminate();proc.wait(timeout=10)
            reader.join(timeout=3)
        finally:
            if proc.poll() is None:proc.kill();proc.wait()
            proc.stdin.close();proc.stdout.close()
    return {'total_s':time.perf_counter()-started, 'exit_code':proc.returncode,
            'events':[e for e in events if e.get('kind') in ('reply','summary','outcome','error','finished')]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--voice', action='store_true', help='Also test local synthesized speech through Parakeet')
    parser.add_argument('--planner', action='store_true', help='Also run a read-only synthetic planner test')
    args = parser.parse_args()
    out = args.output.resolve()
    if out.is_relative_to(Path(__file__).resolve().parent):parser.error('Choose an output directory outside the repository')
    out.mkdir(parents=True, exist_ok=False)
    os.environ['JARVIS_DATA_DIR'] = str(out)
    report = {}
    def save():
        (out/'summary.json').write_text(json.dumps(report, indent=2), encoding='utf8')
    if args.voice:
        try:report['synthetic_voice'] = synthetic_voice('Explain gravity in one sentence.')
        except (OSError, RuntimeError, subprocess.TimeoutExpired) as exc:report['voice_error'] = str(exc)
        save()
    from PIL import Image, ImageDraw
    screen = Image.new('RGB', (1280, 720), '#f5f5f5')
    ImageDraw.Draw(screen).rectangle((100, 100, 500, 500), fill='#d52332')
    mode = FreefallMode(out, allow_control=False)
    port = engine.available_port(18081)
    print('Starting the local Qwen server', flush=True)
    with engine.server(engine.ROOT, port, config={'--ctx-size':'16384'}, layers=99,
            performance='auto', ssd_cache_dir=out/'cache', thermal='guarded',
            prompt_lookup=True, vision=True) as api:
        cases = [('chat', 'Explain gravity in one sentence.', None, ()),
                 ('followup_chat', 'Why does that happen?', None,
                  [{'request':'Explain gravity in one sentence.', 'answer':'Masses attract one another.'}]),
                 ('screen', 'What is on my screen? Name the color of the square.', screen, ())]
        if report.get('synthetic_voice', {}).get('text'):
            cases.insert(2, ('spoken_chat', report['synthetic_voice']['text'], None, ()))
        for name, text, image, history in cases:
            row = measure(api, text, mode, image, history)
            report[name] = row
            save()
            print(name, json.dumps(row), flush=True)
        if args.planner:
            report['planner'] = planner_probe(api, out)
            save()
            print('planner', json.dumps(report['planner']), flush=True)
    print('Saved', out/'summary.json', flush=True)


if __name__ == '__main__':main()
