"""One cancellable, sequential desktop worker per active task."""
import contextlib
import json
import queue
import subprocess
import threading
import time


class DesktopSession:
    def __init__(self,argv,cancel=None):
        self.argv=argv;self.cancel=cancel;self.proc=None;self.rows=None

    def start(self):
        self.rows=queue.Queue();rows=self.rows
        self.proc=subprocess.Popen(self.argv,stdin=subprocess.PIPE,stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,text=True,encoding='utf8',bufsize=1,
            creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        proc=self.proc
        def read():
            try:
                for line in proc.stdout:rows.put(line)
            finally:rows.put(None)
        threading.Thread(target=read,daemon=True).start()

    def call(self,operation,arguments,cancel=None,timeout=45):
        cancel=cancel or self.cancel
        if cancel is not None and cancel.is_set():raise InterruptedError('Task stopped')
        if self.proc is None or self.proc.poll() is not None:
            self.close();self.start()
        try:
            self.proc.stdin.write(json.dumps({'operation':operation,'arguments':arguments})+'\n')
            self.proc.stdin.flush()
            deadline=time.monotonic()+timeout
            while True:
                if cancel is not None and cancel.is_set():raise InterruptedError('Task stopped')
                if time.monotonic()>=deadline:raise TimeoutError('Desktop operation timed out')
                try:row=self.rows.get(timeout=.05)
                except queue.Empty:continue
                if row is None:raise RuntimeError('Desktop worker exited; action outcome unknown. Inspect before retrying.')
                response=json.loads(row);break
        except (OSError,ValueError,RuntimeError,InterruptedError,TimeoutError):
            self.close();raise
        if not response.get('ok'):raise ValueError(response.get('error') or 'Desktop worker failed')
        return response['result']

    def close(self):
        proc=self.proc;self.proc=None
        if proc is None:return
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=5)
        for stream in (proc.stdin,proc.stdout):
            if stream:stream.close()


_local=threading.local()


def current():return getattr(_local,'session',None)


@contextlib.contextmanager
def task_session(argv,cancel=None):
    previous=current();session=DesktopSession(argv,cancel);_local.session=session
    try:yield session
    finally:
        _local.session=previous
        session.close()
