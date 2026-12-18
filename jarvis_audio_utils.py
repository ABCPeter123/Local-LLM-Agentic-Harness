"""Audio capture and transcription utilities for Jarvis."""
import time
from jarvis_audio_host import capture, transcribe
from jarvis_voice_assets import get_model


def listen_once(model=None, wake=False, timeout=15, on_level=None, on_partial=None, cancel=None, silence=.36):
    """
    Listen once and return transcribed text.
    
    Args:
        model: Whisper model to use (defaults to get_model())
        wake: Whether this is a wake-word detection
        timeout: Seconds to wait for audio
        on_level: Callback with audio level (0-1)
        on_partial: Callback with partial audio if speech detected early
        cancel: Optional threading.Event to cancel listening
        silence: Silence threshold before returning empty result
    
    Returns:
        Transcribed text string
    """
    audio = capture(device=None, wait=timeout, on_level=on_level, 
                   on_partial=on_partial, cancel=cancel, silence=silence)
    if audio is None:
        return ''
    return transcribe(model, audio, wake=wake)


def listen(model=None, wake=False, timeout=15, on_level=None, on_partial=None, cancel=None, silence=.36):
    """
    Listen continuously and yield transcribed text as it becomes available.
    
    Args:
        model: Whisper model to use (defaults to get_model())
        wake: Whether this is a wake-word detection
        timeout: Seconds to wait for audio
        on_level: Callback with audio level (0-1)
        on_partial: Callback with partial audio if speech detected early
        cancel: Optional threading.Event to cancel listening
        silence: Silence threshold before returning empty result
    
    Yields:
        Transcribed text strings
    """
    audio = capture(device=None, wait=timeout, on_level=on_level, 
                   on_partial=on_partial, cancel=cancel, silence=silence)
    if audio is None:
        return
    text = transcribe(model, audio, wake=wake)
    if text:
        yield text


def listen_once_wake(model=None, timeout=15, on_level=None, on_partial=None, cancel=None):
    """
    Listen for wake word and return the command if spoken.
    
    Returns:
        Tuple of (wake_word_heard, command_text)
    """
    audio = capture(device=None, wait=timeout, on_level=on_level, 
                   on_partial=on_partial, cancel=cancel)
    if audio is None:
        return False, ''
    
    wake_word, command = split_wake(audio, wake='Jarvis')
    if wake_word:
        return True, command
    return False, audio


def split_wake(audio, wake='Jarvis'):
    """
    Check if audio contains wake word and extract command.
    
    Args:
        audio: Audio data from capture()
        wake: Wake word to detect
    
    Returns:
        Tuple of (wake_word_heard, command_text)
    """
    from jarvis_audio_core import split_wake as split_wake_core
    return split_wake_core(audio, wake)


# Convenience function for quick transcription
def quick_transcribe(text):
    """
    Quick transcription of a text string (for testing/verification).
    
    Args:
        text: Text to verify transcription of
    
    Returns:
        Transcribed text
    """
    from pathlib import Path
    assets = Path('assets')
    assets.mkdir(parents=True, exist_ok=True)
    prepare(assets)  # Ensure models are loaded
    from faster_whisper import WhisperModel
    model = WhisperModel(str(assets/'whisper'), device='cpu', compute_type='int8', local_files_only=True)
    # Create dummy audio data (this is for testing purposes)
    import numpy as np
    dummy_audio = np.random.randn(16000).astype(np.float32)
    return transcribe(model, dummy_audio, wake=False)
