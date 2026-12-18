"""Local audio helpers. Model loading never downloads assets."""
from jarvis_audio_host import capture, transcribe
from jarvis_audio_core import split_wake


def listen_once(model=None,wake=False,timeout=15,on_level=None,on_partial=None,cancel=None,silence=.85):
    if model is None:
        from jarvis_voice_assets import get_model
        model=get_model()
    audio=capture(wait=timeout,on_level=on_level or (lambda _:None),
                  on_partial=on_partial,cancel=cancel,silence=silence)
    return transcribe(model,audio,wake=wake) if audio is not None else ''


def listen(model=None,**kwargs):
    text=listen_once(model,**kwargs)
    if text:yield text


def listen_once_wake(model=None,timeout=15,on_level=None,on_partial=None,cancel=None,wake='Hey Jarvis'):
    text=listen_once(model,timeout=timeout,on_level=on_level,on_partial=on_partial,cancel=cancel)
    return split_wake(text,wake)


def quick_transcribe(audio,model=None):
    if model is None:
        from jarvis_voice_assets import get_model
        model=get_model()
    return transcribe(model,audio)
