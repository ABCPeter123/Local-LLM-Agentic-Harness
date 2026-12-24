"""Serialize local model requests across JARVIS tools and research workers."""
from contextlib import contextmanager, nullcontext
import threading
import time


class SharedModelAPI:
    def __init__(self,api):
        self.api=api
        self.inference_lock=threading.Lock()

    def __getattr__(self,name):
        return getattr(self.api,name)

    @contextmanager
    def inference(self,timeout,cancel=None):
        start=time.monotonic()
        while True:
            if cancel and cancel.is_set():raise InterruptedError('Stopped')
            if timeout is None:
                if self.inference_lock.acquire(timeout=.1):break
                continue
            left=timeout-(time.monotonic()-start)
            if left<=0:raise TimeoutError('The shared model is busy')
            if self.inference_lock.acquire(timeout=min(.1,left)):break
        try:
            left=None if timeout is None else timeout-(time.monotonic()-start)
            if left is not None and left<=0:raise TimeoutError('The shared model is busy')
            if cancel and cancel.is_set():raise InterruptedError('Stopped')
            yield left
        finally:self.inference_lock.release()

    def request(self,path,data=None,timeout=300):
        if path!='/v1/chat/completions':return self.api.request(path,data,timeout=timeout)
        with self.inference(timeout) as left:
            return self.api.request(path,data,timeout=left)

    def stream_chat(self,path,data,timeout=300,on_delta=None):
        with self.inference(timeout,getattr(on_delta,'cancel',None)) as left:
            return self.api.stream_chat(path,data,timeout=left,on_delta=on_delta)

    @contextmanager
    def external_inference(self,timeout=None,cancel=None):
        """Reserve the same model while the Freefall process calls it directly."""
        slot=getattr(self.api,'slot_cache',None)
        with self.inference(timeout,cancel):
            try:
                with (slot.inference() if slot else nullcontext()):yield
            finally:
                if slot:slot.schedule()
