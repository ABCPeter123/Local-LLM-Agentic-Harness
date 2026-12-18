"""Interruptible PCM playback through the Windows wave output API."""
import ctypes
import io
import os
import threading
import time
import wave


class WaveOutput:
    def __init__(self):
        self.lock = threading.Lock()
        self.handle = None

    def play(self, data, cancel=None):
        if os.name != 'nt':
            raise OSError('Windows audio output is unavailable')
        from ctypes import wintypes as w
        class Format(ctypes.Structure):
            _pack_ = 1
            _fields_ = [('tag', w.WORD), ('channels', w.WORD), ('rate', w.DWORD),
                        ('bytes_sec', w.DWORD), ('align', w.WORD),
                        ('bits', w.WORD), ('extra', w.WORD)]
        class Header(ctypes.Structure):
            _fields_ = [('data', ctypes.c_void_p), ('length', w.DWORD),
                        ('recorded', w.DWORD), ('user', ctypes.c_size_t),
                        ('flags', w.DWORD), ('loops', w.DWORD),
                        ('next', ctypes.c_void_p), ('reserved', ctypes.c_size_t)]
        with wave.open(io.BytesIO(data), 'rb') as source:
            if source.getcomptype() != 'NONE' or source.getsampwidth() != 2:
                raise ValueError('Expected 16-bit PCM audio')
            channels, rate = source.getnchannels(), source.getframerate()
            raw = source.readframes(source.getnframes())
        api = ctypes.WinDLL('winmm')
        handle = ctypes.c_void_p()
        fmt = Format(1, channels, rate, rate * channels * 2, channels * 2, 16, 0)
        buffer = ctypes.create_string_buffer(raw)
        header = Header(ctypes.cast(buffer, ctypes.c_void_p), len(raw), 0, 0, 0, 0, None, 0)
        api.waveOutOpen.argtypes = [ctypes.POINTER(ctypes.c_void_p), w.UINT,
                                     ctypes.POINTER(Format), ctypes.c_size_t, ctypes.c_size_t, w.DWORD]
        for name in ('waveOutPrepareHeader', 'waveOutWrite', 'waveOutUnprepareHeader'):
            getattr(api, name).argtypes = [ctypes.c_void_p, ctypes.POINTER(Header), w.UINT]
        api.waveOutReset.argtypes = api.waveOutClose.argtypes = [ctypes.c_void_p]
        prepared = False
        try:
            with self.lock:
                if cancel is not None and cancel.is_set():return
                if api.waveOutOpen(ctypes.byref(handle), 0xFFFFFFFF, ctypes.byref(fmt), 0, 0, 0):
                    raise OSError('Cannot open Windows audio output')
                self.handle = (api, handle)
                if api.waveOutPrepareHeader(handle, ctypes.byref(header), ctypes.sizeof(header)):
                    raise OSError('Cannot prepare audio')
                prepared = True
                if api.waveOutWrite(handle, ctypes.byref(header), ctypes.sizeof(header)):
                    raise OSError('Cannot play audio')
            while not header.flags & 1:
                time.sleep(.01)
        finally:
            with self.lock:
                if handle.value:
                    api.waveOutReset(handle)
                    if prepared:
                        api.waveOutUnprepareHeader(handle, ctypes.byref(header), ctypes.sizeof(header))
                    api.waveOutClose(handle)
                self.handle = None

    def stop(self):
        with self.lock:
            if self.handle:
                api, handle = self.handle
                api.waveOutReset(handle)


output = WaveOutput()
