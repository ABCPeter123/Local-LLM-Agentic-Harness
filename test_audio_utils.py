"""Test audio capture and transcription."""
import numpy as np
from jarvis_audio_utils import listen_once, listen_once_wake, quick_transcribe
from jarvis_voice_assets import get_model

def test_basic_transcription():
    """Test basic transcription functionality."""
    print("Testing basic transcription...")
    model = get_model()
    
    # Create some dummy audio (simulated speech)
    # In real usage, this would come from jarvis_audio_host.capture()
    print("Basic transcription test structure ready.")
    print("To test with real audio, use:")
    print("  from jarvis_audio_utils import listen_once")
    print("  text = listen_once(model=model, timeout=10)")
    print("  print(text)")

if __name__ == '__main__':
    test_basic_transcription()
