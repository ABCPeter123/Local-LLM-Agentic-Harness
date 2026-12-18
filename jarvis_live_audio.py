"""Incremental local dictation. Audio stays on the machine."""
import json
import time

from jarvis_audio_core import Segmenter, split_wake, unfinished_command


def pcm(frame):
    import numpy as np
    return (np.clip(frame, -1, 1) * 32767).astype('<i2').tobytes()


class LiveText:
    """Vosk supplies provisional text. Whisper supplies the final command."""
    def __init__(self, model, recognizer=None, clock=time.monotonic):
        if recognizer is None:
            from vosk import KaldiRecognizer
            recognizer = KaldiRecognizer(model, 16000)
        self.rec = recognizer
        self.parts = []
        self.partial = ''
        self.last = ''
        self.when = 0
        self.clock = clock

    def push(self, frame):
        if self.rec.AcceptWaveform(pcm(frame)):
            text = json.loads(self.rec.Result()).get('text', '').strip()
            if text:
                self.parts.append(text)
            self.partial = ''
        else:
            self.partial = json.loads(self.rec.PartialResult()).get('partial', '').strip()
        text = ' '.join([*self.parts, self.partial]).strip()
        now = self.clock()
        if text != self.last and now - self.when >= .12:
            self.last, self.when = text, now
            return text
        return None

    def finish(self):
        text = json.loads(self.rec.FinalResult()).get('text', '').strip()
        return ' '.join([*self.parts, text]).strip()


def listen_conversation(model, wake_model, wake, device, cancel, *, microphone,
                        transcribe, emit, followup=None):
    """Keep the same microphone open from wake through the final command."""
    import numpy as np
    from jarvis_wake import WakeDetector

    detector = WakeDetector(wake_model, wake)
    segment = Segmenter(silence=.85, maximum=30, minimum=.09, floor=.0025,
                        noise_ratio=2.8, onset=2)
    armed = False
    live = None
    buffered = []
    wake_audio = []
    followup_active = False
    followup_until = 0
    last_display = ''

    def cancelled():
        return cancel is not None and cancel.is_set()

    def display(text):
        nonlocal last_display
        if not armed:
            return
        if not followup_active:
            matched, text = split_wake(text, wake)
            if not matched:
                return
        if text != last_display:
            last_display = text
            emit('transcript', text=text)

    with microphone(device) as mic:
        while not cancelled():
            now = time.monotonic()
            # Follow-up is explicitly armed after the previous reply finishes.
            if followup is not None and followup.is_set():
                followup.clear()
                followup_until = now + 6
            frame = mic.read()
            if frame is None:
                continue
            level = float(np.sqrt(np.mean(frame * frame)))
            # Throttle the meter independently of recognition.
            if now >= getattr(mic, '_next_level', 0):
                emit('level', level=min(1, level / .06))
                mic._next_level = now + .15
            result = segment.push(frame, level)
            if not armed:
                detected = detector.push(frame)
                if detected and (segment.frames or result):
                    armed = True
                    buffered = list(result or segment.frames)
                    live = LiveText(wake_model)
                    for item in buffered:
                        text = live.push(item)
                        if text is not None:
                            display(text)
                    emit('wake_detected', text=wake)
                elif now < followup_until and segment.frames:
                    armed = followup_active = True
                    buffered = list(segment.frames)
                    live = LiveText(wake_model)
                    for item in buffered:
                        text = live.push(item)
                        if text is not None:
                            display(text)
                    emit('command_listening', attempt=1, followup=True)
                else:
                    continue
            else:
                buffered.append(frame)
                text = live.push(frame)
                if text is not None:
                    display(text)
            if result is None:
                continue
            if not result:
                armed = followup_active = False
                buffered = wake_audio = []
                live = None
                detector.reset()
                continue
            provisional = live.finish()
            display(provisional)
            # A wake phrase followed by a pause leaves the microphone open.
            matched, command = split_wake(provisional, wake)
            if not followup_active and matched and not command:
                # A Vosk match can open the listening window, but only the
                # second recognizer can authorize a command.
                confirmed, _ = split_wake(transcribe(model, np.concatenate(buffered), True), wake)
                if not confirmed:
                    emit('wake_rejected', message='Wake phrase was not confirmed.')
                    emit('transcript', text='')
                    armed = followup_active = False
                    buffered = []
                    live = None
                    detector.reset()
                    continue
                buffered = []
                live = LiveText(wake_model)
                emit('wake', text=wake)
                emit('command_listening', attempt=1)
                # Capture the next utterance without resetting the audio device.
                while not cancelled():
                    frame = mic.read()
                    if frame is None:
                        continue
                    level = float(np.sqrt(np.mean(frame * frame)))
                    result = segment.push(frame, level)
                    buffered.append(frame)
                    text = live.push(frame)
                    if text is not None:
                        emit('transcript', text=text)
                    if result is not None:
                        if not result:
                            buffered = []
                            live = LiveText(wake_model)
                            continue
                        break
                    if len(buffered) * segment.dt > 12 and not segment.frames:
                        emit('timeout')
                        return
                if cancelled():
                    break
                # Whisper sees the complete command, with no wake boundary truncation.
                command = transcribe(model, np.concatenate(buffered), False)
                if unfinished_command(command):
                    emit('command_listening', attempt=2)
                    extra = _continuation(model, mic, segment, live, emit, cancel)
                    if not extra or unfinished_command(extra):
                        emit('timeout')
                        return
                    command = (command + ' ' + extra).strip()
                if command:
                    emit('utterance', text=command)
                else:
                    emit('timeout')
                return
            final = transcribe(model, np.concatenate(buffered), False)
            if followup_active:
                command = final.strip()
            else:
                matched, command = split_wake(final, wake)
                if not matched:
                    emit('wake_rejected', message='Wake phrase was not confirmed.')
                    emit('transcript', text='')
                    armed = followup_active = False
                    buffered = []
                    live = None
                    detector.reset()
                    continue
                emit('wake', text=wake)
                if not command:
                    emit('command_listening',attempt=1)
                    from jarvis_audio_host import capture
                    audio=capture(device,wait=8,mic=mic,cancel=cancel,silence=.85)
                    command=transcribe(model,audio,False) if audio is not None else ''
            if command and unfinished_command(command):
                emit('command_listening', attempt=2)
                extra = _continuation(model, mic, segment, live, emit, cancel)
                if not extra or unfinished_command(extra):
                    emit('timeout')
                    return
                command = (command + ' ' + extra).strip()
            emit('utterance', text=command) if command else emit('timeout')
            return
    emit('cancelled')


def _continuation(model, mic, segment, live, emit, cancel):
    import numpy as np
    from jarvis_audio_host import capture
    audio = capture(wait=2.5, mic=mic, cancel=cancel, silence=.85)
    return transcribe_safe(model, audio)


def transcribe_safe(model, audio):
    from jarvis_audio_host import transcribe
    return transcribe(model, audio, False) if audio is not None else ''
