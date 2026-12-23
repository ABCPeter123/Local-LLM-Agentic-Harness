"""Run independent Freefall jobs with separate progress and shared resources."""
import re
import threading
import json
import time
from datetime import datetime,timezone
from pathlib import Path

_trace_lock=threading.Lock()


def trace_event(hub,job,phase,action=None):
    """Keep a small local record of task lifecycle events without storing speech."""
    try:
        path=Path(hub.freefall.state)/'task-events.jsonl'
        row={'time':datetime.now(timezone.utc).isoformat(),'task':job.id,'phase':phase}
        if action:row['action']=str(action)[:80]
        with _trace_lock:
            path.parent.mkdir(parents=True,exist_ok=True)
            with path.open('a',encoding='utf8') as log:log.write(json.dumps(row)+'\n')
    except (AttributeError,OSError,TypeError):pass


class BackgroundView:
    def __init__(self,hub,job):
        self.hub=hub;self.job=job;self.stop=hub.stop;self.response_overlay=None;self.freefall=hub.freefall

    def progress(self,kind,data):
        with self.hub.lock:
            if self.job.cancel.is_set():return
            if kind=='phase':self.job.stage=str(data.get('name','Working'))[:120]
            elif kind=='model_start':self.job.stage='Processing prompt'
            elif kind in ('model_first_token','model_metrics') and data.get('tokens',1):
                self.job.stage='Generating response'
            elif kind=='tool_start':self.job.stage='Using '+str(data.get('name','tool'))[:80]

    def state(self,**changes):
        if 'stage' in changes:self.progress('phase',{'name':changes['stage']})

    def approve_external(self,server,tool,arguments,cancel,timeout=None):
        return self.hub.approve_external(server,tool,arguments,cancel,timeout=timeout)

    def approve_freefall(self,server,tool,arguments,cancel,timeout=None):
        return self.hub.approve_freefall(server,tool,arguments,cancel,timeout=timeout)


def run_job(hub,api,job):
    """Execute one task until it completes, fails, or receives cancellation."""
    view=BackgroundView(hub,job) if job.background else hub
    result={'status':'incomplete','answer':'Freefall stopped unexpectedly.'}
    started=time.monotonic()
    try:
        trace_event(hub,job,'performing')
        if job.cancel.is_set():result={'status':'cancelled','answer':'Stopped.'}
        else:
            execution=job
            if getattr(job,'previous_goal','') and re.match(
                    r'^(?:make|change|set|switch|redo)\s+(?:it|that|this|the current)\b',job.text,re.I):
                import copy
                execution=copy.copy(job)
                execution.text=('Continue the previous task: '+job.previous_goal+'\n'
                                'Apply this new instruction: '+job.text)
            result=hub.freefall.run(api,execution,view)
    except InterruptedError:
        result={'status':'cancelled','answer':'Stopped.'}
    except Exception as exc:
        result={'status':'incomplete','answer':'Freefall task failed. '+str(exc)}
    finally:
        trace_event(hub,job,'monitoring')
        trace_event(hub,job,'cancelled' if job.cancel.is_set() else
                    'completed' if result.get('status') in ('completed','verified','completed_unverified') else 'failed',
                    f'{time.monotonic()-started:.3f}s')
        if job.background:hub.finish_background(job,result)
        else:hub.finish(job,result)


class DesktopAccess:
    """Only one task may operate on the shared desktop at a time."""
    def __init__(self):self.lock=threading.Lock()

    def acquire(self,cancel,stop):
        while not (cancel.is_set() or stop.is_set()):
            if self.lock.acquire(timeout=.1):return True
        return False

    def release(self):self.lock.release()
