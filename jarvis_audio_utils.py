"""Optional local audio helpers using the installed voice model."""
from jarvis_audio_host import capture, transcribe
from jarvis_audio_core import split_wake
from jarvis_voice_assets import get_model


def listen_once(model=None,wake=False,timeout=15,on_level=None,on_partial=None,cancel=None,silence=.36):
    options={'wait':timeout,'on_partial':on_partial,'cancel':cancel,'silence':silence}
    if on_level is not None:options['on_level']=on_level
    audio=capture(**options)
    if audio is None:return ''
    return transcribe(model if model is not None else get_model(),audio,wake=wake)


def listen(model=None,wake=False,timeout=15,on_level=None,on_partial=None,cancel=None,silence=.36):
    """Yield utterances until timeout or cancellation."""
    while cancel is None or not cancel.is_set():
        text=listen_once(model,wake,timeout,on_level,on_partial,cancel,silence)
        if not text:return
        yield text


def listen_once_wake(model=None,timeout=15,on_level=None,on_partial=None,cancel=None):
    text=listen_once(model,True,timeout,on_level,on_partial,cancel)
    return split_wake(text,'Jarvis')


def quick_transcribe(audio,model=None):
    """Transcribe a local audio file or 16 kHz audio array."""
    if audio is None:return ''
    return transcribe(model if model is not None else get_model(),audio)
