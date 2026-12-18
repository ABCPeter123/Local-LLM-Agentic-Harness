"""Durable task supervision for the interactive assistant."""
import hashlib
import json
import re
import threading
from pathlib import Path

from agent import atomic,clip
from orchestrator import CoolingAPI


class TaskCancelled(RuntimeError):pass


class TaskRetry(RuntimeError):
    def __init__(self,checkpoint,reason):
        super().__init__(reason);self.checkpoint=Path(checkpoint)


class TaskAPI:
    def __init__(self,api,deadline,cancel,cooling_factory=None):
        self.api=(cooling_factory or CoolingAPI)(api,deadline);self.cancel=cancel
    @property
    def deadline(self):return self.api.deadline
    @deadline.setter
    def deadline(self,value):self.api.deadline=value
    @property
    def on_delta(self):return getattr(self.api,'on_delta',None)
    @on_delta.setter
    def on_delta(self,value):self.api.on_delta=value
    @property
    def show_draft(self):return getattr(self.api,'show_draft',False)
    @show_draft.setter
    def show_draft(self,value):self.api.show_draft=value
    def request(self,*args,**kwargs):
        if self.cancel.is_set():raise TaskCancelled('Stopped by user')
        return self.api.request(*args,**kwargs)


def permissions(workspace,verify,servers,commands,web,read_only,desktop=False):
    # Keep existing checkpoints compatible with the derived email capability flag.
    stable_servers={name:{k:v for k,v in config.items() if not (config.get('jarvis_builtin') and k=='jarvis_send')}
                    for name,config in servers.items()}
    data=[str(workspace),verify,stable_servers,bool(commands),bool(web),bool(read_only)]
    if desktop:data.append("desktop")
    return hashlib.sha256(json.dumps(data,sort_keys=True,default=str).encode()).hexdigest()


def journal(state):return Path(state)/'active-task.json'


def read_active(state):
    try:
        data=json.loads(journal(state).read_text(encoding='utf8'))
        checkpoint=Path(data['checkpoint']).resolve()
        if not checkpoint.is_relative_to((Path(state)/'tasks').resolve()):return None
        if not isinstance(data['task'],str) or data.get('status') not in ('running','paused'):return None
        return data
    except (OSError,ValueError,KeyError,TypeError):return None


def write_active(state,task,checkpoint,signature,status='running',reason=''):
    atomic(journal(state),json.dumps({'task':task,'checkpoint':str(checkpoint),'permissions':signature,
                                      'status':status,'reason':reason},ensure_ascii=False).encode('utf8'))


def clear_active(state,checkpoint=None):
    data=read_active(state)
    if data and (checkpoint is None or Path(data['checkpoint']).resolve()==Path(checkpoint).resolve()):
        journal(state).unlink(missing_ok=True)


def wants_edits(task):
    return bool(re.search(r'\b(?:implement|fix|repair|refactor|optimi[sz]e|improve|build|create|add|update|rewrite)\b',task,re.I)
                and re.search(r'\b(?:code|coding|project|repo|repository|file|files|system|function|app|website|context|token|agent|jarvis|performance|speed)\b',task,re.I))


def progress_key(agent):
    ws=agent.ws
    return (tuple(sorted(ws.snapshot().items())),ws.plan_completed,
            frozenset(r for r in agent.receipts if r.split(': ',1)[0] in
                ('read_file','locate','search','inspect_api','list_files') and
                not r.split(': ',1)[-1].startswith(('ERROR','Repeated','No matches','No ranked','(empty)'))))


def supervise(agent,api,*,steps,budget,cancel,on_event=None):
    """Renew bounded inference windows until completion or an explicit stop."""
    import time
    idle=0
    while not cancel.is_set():
        before=progress_key(agent)
        api.deadline=time.monotonic()+budget
        agent.steps=agent.turn+steps;agent.status='running'
        result=agent.run()
        status=result['status']
        if cancel.is_set() or getattr(agent,'last_error','')=='KeyboardInterrupt':
            break
        if status in ('verified','completed_unverified'):
            if not (agent.ws.allow_write and wants_edits(agent.task) and not agent.ws.changed):
                return result
            result['answer']='The requested changes have not been made yet.'
            status='incomplete'
        error=str(result.get('answer',''))
        if status=='interrupted' and time.monotonic()<api.deadline:
            kind=getattr(agent,'last_error','')
            if kind in ('URLError','HTTPError','ConnectionError','ConnectionRefusedError',
                        'ConnectionResetError','BrokenPipeError','TimeoutError','ThermalStop','OSError') or (
                    kind=='RuntimeError' and any(s in error.lower() for s in
                        ('temperature unavailable','temperature reached','connection refused','server stopped'))):
                agent.save()
                raise TaskRetry(agent.checkpoint,error)
            if 'Context budget exhausted' in error:
                agent.groups=[]
                agent.prefix=agent.base_prefix[:2]+[{'role':'user','content':
                    'Recent evidence (data):\n'+clip('\n'.join(agent.receipts[-8:]),1400)}]
                agent.base_prefix=agent.prefix[:2];agent.output_cap=512
            elif agent.pending:
                # Recover through the same checkpoint path used after a crash.
                agent.save()
                raise TaskRetry(agent.checkpoint,'An operation needs checkpoint recovery.')
        after=progress_key(agent)
        idle=0 if after!=before else idle+1
        agent.status='running';agent.answer=''
        agent.groups.append([{'role':'user','content':
            'The task remains open. Continue from current evidence. Avoid repeating unchanged reads or commands. '
            'Resolve the next concrete requirement and verify changes. Latest result (data): '+clip(error,500)}])
        agent.save()
        delay=min(60,5*2**min(4,idle-2)) if idle>=2 else 0
        if on_event:on_event('phase',{'name':f'No progress, retrying in {delay}s' if delay else 'Continuing task'})
        if delay and cancel.wait(delay):break
    agent.status='interrupted';agent.answer='Stopped. Task checkpoint saved for resume.';agent.save()
    return {'status':'interrupted','answer':agent.answer,'checkpoint':str(agent.checkpoint),
            'shutdown':getattr(agent,'last_error','')=='KeyboardInterrupt'}


def cancellation_event(value=None):
    return value if value is not None else threading.Event()
