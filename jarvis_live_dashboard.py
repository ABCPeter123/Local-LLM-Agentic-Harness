"""Bounded, in-memory task telemetry for the floating dashboard."""
import time

from jarvis_milestones import milestone


def phase_label(name):
    if name in ('read_file','read_files','inspect_api','inspect_source'):
        return 'Reading source'
    if name in ('search','locate','list_files','find_files','project_outline'):
        return 'Finding source'
    if name in ('edit_file','write_file','write_files'):
        return 'Writing changes'
    if name=='verify':return 'Checking changes'
    if name.startswith('web_'):return 'Researching'
    return 'Using tools'


class LiveDashboard:
    """Keep only the current action, one milestone, and aggregate time by phase."""
    def __init__(self,clock=time.monotonic):
        self.clock=clock
        self.status='idle';self.phase='idle';self.action='';self.target=''
        self.started=None;self.since=None;self.times={};self.major=None
        self.finished=None

    def start(self):
        self.status='running';self.phase='preparing';self.action='Preparing context';self.target=''
        self.started=self.since=self.clock();self.finished=None;self.times={};self.major=None

    def transition(self,phase,action,target=''):
        if self.status!='running':return
        now=self.clock()
        if phase!=self.phase:
            self.times[self.phase]=self.times.get(self.phase,0)+max(0,now-self.since)
            self.phase=phase;self.since=now
        self.action=str(action)[:100];self.target=str(target or '')[:140]

    def event(self,kind,data):
        if self.status!='running':return
        if kind=='model_start':self.transition('prefill','Processing prompt')
        elif kind=='model_first_token' or (kind=='model_metrics' and data.get('tokens',0)>0):
            if self.phase=='prefill':self.transition('decode','Generating response')
        elif kind=='tool_start':
            name=str(data.get('name','tool'))
            target=data.get('target','') if name in (
                'read_file','read_files','edit_file','write_file','write_files','search','locate',
                'list_files','inspect_api','verify','web_search','web_fetch') else ''
            self.transition(phase_label(name),name.replace('_',' ').capitalize(),target)
        elif kind=='tool_result':
            item=milestone(kind,data)
            if item:self.major={k:item[k] for k in ('label','target')}
            self.transition('review','Reviewing results')
        elif kind=='phase':self.transition('preparing',data.get('name','Working'))
        elif kind=='verify_start':self.transition('Checking changes','Checking changes')
        elif kind=='subagent_start':self.transition('Researching','Research agents working')

    def finish(self,status):
        if self.status!='running':return
        now=self.clock();self.times[self.phase]=self.times.get(self.phase,0)+max(0,now-self.since)
        self.finished=now;self.status=status;self.phase='done';self.action='Task finished';self.target=''

    def snapshot(self):
        if self.started is None:return {'status':'idle','phase':'idle','times':{}}
        now=self.finished if self.finished is not None else self.clock()
        times=dict(self.times)
        if self.status=='running':times[self.phase]=times.get(self.phase,0)+max(0,now-self.since)
        return {'status':self.status,'phase':self.phase,'action':self.action,'target':self.target,
                'elapsed':round(max(0,now-self.started),1),'phase_seconds':round(max(0,now-self.since),1),
                'times':{k:round(v,1) for k,v in times.items()},'major':self.major}
