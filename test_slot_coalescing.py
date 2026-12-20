import tempfile
import threading
import time
import unittest
from pathlib import Path

from jarvis_acceleration import SlotCache
from orchestrator import CoolingAPI


class FakeAPI:
    manual_thermal=True

    def __init__(self,path):
        self.path=Path(path);self.calls=0;self.fail=False
        self.started=[];self.gates=[];self.requests=[]

    def request(self,path,data=None,timeout=300):
        self.requests.append(path)
        if path!='/slots/0?action=save':return {'ok':True}
        i=self.calls;self.calls+=1
        if i<len(self.started):self.started[i].set()
        if i<len(self.gates) and not self.gates[i].wait(3):raise TimeoutError('test gate')
        if self.fail:raise OSError('test failure')
        (self.path/'slot-next.bin').write_bytes(str(i+1).encode())
        return {'n_saved':1}


def wait_until(check,seconds=3):
    deadline=time.monotonic()+seconds
    while time.monotonic()<deadline:
        if check():return
        time.sleep(.01)
    raise AssertionError('timed out')


class SlotTests(unittest.TestCase):
    def test_unchanged_and_coalescing(self):
        with tempfile.TemporaryDirectory() as d:
            api=FakeAPI(d);slot=SlotCache(api,d,debounce=.12,min_interval=0)
            try:
                self.assertFalse(slot.schedule())
                for _ in range(3):
                    with slot.inference():pass
                    self.assertTrue(slot.schedule())
                wait_until(lambda:slot.saved_generation==3)
                self.assertEqual(api.calls,1)
                self.assertFalse(slot.schedule())
                self.assertEqual((Path(d)/'slot.bin').read_bytes(),b'1')
            finally:slot.close()
            self.assertEqual(api.calls,1)

    def test_waits_for_active_inference(self):
        with tempfile.TemporaryDirectory() as d:
            api=FakeAPI(d);slot=SlotCache(api,d,debounce=0,min_interval=0)
            try:
                with slot.inference():
                    slot.schedule()
                    time.sleep(.05)
                    self.assertEqual(api.calls,0)
                wait_until(lambda:slot.saved_generation==1)
                self.assertEqual(api.calls,1)
            finally:slot.close()

    def test_new_generation_during_save_remains_dirty(self):
        with tempfile.TemporaryDirectory() as d:
            api=FakeAPI(d);api.started=[threading.Event(),threading.Event()]
            api.gates=[threading.Event(),threading.Event()]
            slot=SlotCache(api,d,debounce=0,min_interval=0)
            try:
                with slot.inference():pass
                slot.schedule();self.assertTrue(api.started[0].wait(2))
                with slot.inference():pass
                slot.schedule();api.gates[0].set()
                self.assertTrue(api.started[1].wait(2))
                self.assertEqual(slot.saved_generation,1)
                self.assertEqual(slot.generation,2)
                api.gates[1].set();wait_until(lambda:slot.saved_generation==2)
                self.assertEqual(api.calls,2)
            finally:
                for gate in api.gates:gate.set()
                slot.close()

    def test_failure_preserves_previous_snapshot_and_retries(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d)/'slot.bin').write_bytes(b'old')
            api=FakeAPI(d);api.fail=True
            slot=SlotCache(api,d,debounce=0,min_interval=0)
            try:
                with slot.inference():pass
                slot.schedule();wait_until(lambda:slot.worker is None)
                self.assertEqual(slot.saved_generation,0)
                self.assertEqual((Path(d)/'slot.bin').read_bytes(),b'old')
                api.fail=False;slot.schedule()
                wait_until(lambda:slot.saved_generation==1)
                self.assertEqual(api.calls,2)
            finally:slot.close()

    def test_close_flushes_pending_and_chat_hook_ignores_other_requests(self):
        with tempfile.TemporaryDirectory() as d:
            api=FakeAPI(d);slot=SlotCache(api,d,debounce=60,min_interval=60);api.slot_cache=slot
            wrapped=CoolingAPI(api,time.monotonic()+10)
            wrapped.request('/health');self.assertEqual(slot.generation,0)
            wrapped.request('/v1/chat/completions',{})
            self.assertEqual(slot.generation,1)
            slot.schedule();slot.close()
            self.assertEqual(slot.saved_generation,1);self.assertEqual(api.calls,1)

    def test_failed_chat_ends_tracking(self):
        with tempfile.TemporaryDirectory() as d:
            api=FakeAPI(d);slot=SlotCache(api,d,debounce=0,min_interval=0);api.slot_cache=slot
            original=api.request
            def fail_chat(path,*args,**kwargs):
                if path=='/v1/chat/completions':raise OSError('disconnected')
                return original(path,*args,**kwargs)
            api.request=fail_chat
            try:
                with self.assertRaises(OSError):CoolingAPI(api,time.monotonic()+10).request('/v1/chat/completions',{})
                self.assertEqual(slot.active,0);self.assertEqual(slot.generation,1)
            finally:slot.close()


if __name__=='__main__':unittest.main()
