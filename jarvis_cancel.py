"""Run local commands that can stop with their owning task."""
import os
import signal
import subprocess
import tempfile
import time


def stop_process(proc):
    if proc.poll() is not None:return
    if os.name=='nt':
        try:
            subprocess.run(['taskkill','/PID',str(proc.pid),'/T','/F'],stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,timeout=2,creationflags=subprocess.CREATE_NO_WINDOW)
        except (OSError,subprocess.TimeoutExpired):pass
    else:
        try:os.killpg(proc.pid,signal.SIGKILL)
        except ProcessLookupError:pass
    if proc.poll() is None:proc.kill()
    proc.wait()


def run_cancellable(argv, *, cancel=None, timeout=None, input=None, **options):
    if cancel is None:
        return subprocess.run(argv,timeout=timeout,input=input,**options)
    if cancel.is_set():raise InterruptedError('Task stopped')
    # A file avoids blocking on a full stdin pipe while cancellation is pending.
    with tempfile.TemporaryFile() as source:
        if input is not None:
            source.write(input);source.seek(0);options['stdin']=source
        if os.name!='nt':options['start_new_session']=True
        else:options.setdefault('creationflags',subprocess.CREATE_NO_WINDOW)
        proc=subprocess.Popen(argv,**options)
        deadline=time.monotonic()+timeout if timeout is not None else None
        try:
            while proc.poll() is None:
                if cancel.wait(.05):raise InterruptedError('Task stopped')
                if deadline and time.monotonic()>=deadline:
                    raise subprocess.TimeoutExpired(argv,timeout)
            return subprocess.CompletedProcess(argv,proc.returncode)
        finally:
            if proc.poll() is None:stop_process(proc)
