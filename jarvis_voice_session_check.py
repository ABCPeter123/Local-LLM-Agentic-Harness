"""Exercise repeated speech sessions with local synthetic audio. No microphone is opened."""
import argparse
import gc
import io
from itertools import chain
from pathlib import Path
import threading
import time
import wave


def wav_frames(data):
    import numpy as np
    with wave.open(io.BytesIO(data), 'rb') as wav:
        if wav.getsampwidth() != 2 or wav.getnchannels() != 1:
            raise ValueError('Expected mono 16-bit speech')
        rate = wav.getframerate()
        audio = np.frombuffer(wav.readframes(wav.getnframes()), dtype='<i2').astype('float32') / 32768
    if rate != 16000:
        audio = np.interp(np.arange(round(len(audio)*16000/rate))*rate/16000,
                          np.arange(len(audio)), audio).astype('float32')
    audio = np.concatenate((np.zeros(9600, dtype='float32'), audio, np.zeros(48000, dtype='float32')))
    audio = np.pad(audio, (0, (-len(audio)) % 480))
    return [audio[i:i+480] for i in range(0, len(audio), 480)]


class PlaybackInput:
    """Reuse the same capture gate across sessions, like the live microphone host."""
    def __init__(self):
        import numpy as np
        self.speech_gate = None
        self.frames = iter(())
        self.silence = np.zeros(480, dtype='float32')

    def __enter__(self):return self
    def __exit__(self, *args):pass
    def load(self, frames):self.frames = chain(self.frames, frames)
    def read(self):
        time.sleep(.01)
        return next(self.frames, self.silence)
    def discard_before(self, when):pass


def run(assets, timeout):
    from jarvis_voice_v2 import KokoroEngine
    from jarvis_voice_activity import SpeechActivity, load_activity_model
    from jarvis_audio_host import transcribe
    from jarvis_live_audio import listen_conversation
    from jarvis_voice_v2 import VOSK_DIR
    from jarvis_parakeet import Parakeet
    from vosk import Model, SetLogLevel

    phrases = [('Hey Jarvis, open the dashboard.', 'dashboard', False),
               ('Show the next item.', 'next', True),
               ('Hey Jarvis, show the latest report.', 'report', False),
               ('Hey Jarvis, turn on Freefall mode.', 'freefall_on', False),
               ('Turn off Freefall.', 'freefall_off', True)]
    engine = KokoroEngine(assets / 'enhanced')
    clips = [wav_frames(engine.render(text)) for text, _, _ in phrases]
    del engine
    gc.collect()
    model = Parakeet()
    SetLogLevel(-1)
    wake_model = Model(str(assets / 'enhanced' / VOSK_DIR))
    activity_model = load_activity_model()
    activity = lambda: SpeechActivity(activity_model)
    mic = PlaybackInput()
    passed = True
    for (phrase, expected, followup_mode), frames in zip(phrases, clips):
        mic.load(frames)
        cancel = threading.Event()
        followup = threading.Event()
        if followup_mode:followup.set()
        events = []
        timer = threading.Timer(timeout, cancel.set)
        timer.start()
        try:
            listen_conversation(model, wake_model, 'Hey Jarvis', None, cancel,
                microphone=lambda _:mic, transcribe=transcribe, activity=activity,
                followup=followup, conversation=followup_mode,
                emit=lambda event, **data:events.append((event, data)))
        finally:
            timer.cancel()
        result = next((data.get('text', '') for event, data in events if event == 'utterance'), '')
        metrics = [data for event, data in events if event == 'capture_metrics']
        mode = 'followup' if followup_mode else 'wake'
        measured = any(item.get('mode') == mode and item.get('outcome') == 'recognized' for item in metrics)
        if expected.startswith('freefall_'):
            from jarvis_freefall import control_command
            recognized = control_command(result) == expected
        else:recognized = expected in result.lower()
        ok = recognized and measured and not cancel.is_set()
        print(f'{"PASS" if ok else "FAIL"} {phrase!r} -> {result!r}', flush=True)
        passed = passed and ok
    return passed


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--assets', type=Path, required=True, help='Installed jarvis-voice directory')
    parser.add_argument('--timeout', type=int, default=45, help='Maximum seconds per session')
    args = parser.parse_args()
    if args.timeout < 1:parser.error('--timeout must be positive')
    raise SystemExit(0 if run(args.assets.resolve(), args.timeout) else 1)
