"""Persistent, concise task milestones, separate from the full operations log."""
from collections import deque
import hashlib
import json
from pathlib import Path
import threading
import time


def milestone(kind,data):
    if kind!='tool_result':return None
    name=data.get('name','')
    result=str(data.get('result','')).strip()
    target=str(data.get('target',''))[:300]
    if not result or result.startswith(('ERROR','Patch rejected','Denied')):return None
    if name=='write_files' and result.startswith('Written '):
        label='Created files'
    elif name in ('edit_file','write_file') and result.startswith('Written '):
        label='Updated file' if name=='edit_file' else 'Created file'
    elif name=='verify' and result.startswith('exit='):
        label='Checks passed' if result.startswith('exit=0') else 'Checks failed'
    elif name in ('send_email','reply_email') and 'error' not in result.lower() and 'denied' not in result.lower():
        label='Email reply accepted' if name=='reply_email' else 'Email sent'
    elif name=='show_visual' and result.startswith('Opened floating display:'):label='Visualization opened'
    elif name=='set_plan':label='Plan updated'
    elif name=='delegate_research':label='Research completed'
    else:return None
    return {'kind':name,'label':label,'target':target,'detail':result.splitlines()[0][:300]}


class Milestones:
    def __init__(self,state):
        self.path=Path(state)/'major-updates.jsonl'
        self.operations=Path(state)/'operations.jsonl'
        self.lock=threading.RLock()
        self.recent=deque(maxlen=50)
        self.count=0
        self.last_key=None
        self.initialized=False

    def initialize(self):
        with self.lock:
            if self.initialized:return
            self.path.parent.mkdir(parents=True,exist_ok=True)
            if self.path.exists():
                for row in self._rows(self.path):
                    if isinstance(row.get('id'),int):
                        self.count=max(self.count,row['id'])
                        self.recent.append(row)
                        self.last_key=row.get('key')
            elif self.operations.exists():
                task=''
                for row in self._rows(self.operations):
                    kind=row.get('kind');data=row.get('data') or {}
                    if kind=='user':task=str(data.get('text',''))[:120]
                    item=milestone(kind,data)
                    if item:self._append(item,task,row.get('time',0))
            self.initialized=True

    @staticmethod
    def _rows(path):
        try:
            with path.open(encoding='utf8',errors='replace') as f:
                for line in f:
                    try:
                        row=json.loads(line)
                        if isinstance(row,dict):yield row
                    except ValueError:continue
        except OSError:return

    def _append(self,item,task,when):
        key=hashlib.sha256(json.dumps([task,item],sort_keys=True).encode()).hexdigest()[:20]
        if key==self.last_key:return
        self.count+=1
        row={'id':self.count,'time':when,'task':task,**item,'key':key}
        try:
            with self.path.open('a',encoding='utf8') as f:
                f.write(json.dumps(row,ensure_ascii=False)+'\n')
        except OSError:
            self.count-=1
            return
        self.last_key=key
        self.recent.append(row)

    def record(self,kind,data,task=''):
        item=milestone(kind,data)
        if not item:return
        with self.lock:
            self.initialize()
            self._append(item,str(task)[:120],time.time())

    def finish(self,task,status):
        with self.lock:
            self.initialize()
            label='Task completed' if status in ('verified','completed','completed_unverified') else 'Task stopped'
            self._append({'kind':'task','label':label,'target':'','detail':str(status)[:80]},
                         str(task)[:120],time.time())

    def latest(self):
        with self.lock:
            self.initialize()
            return {'items':list(reversed(self.recent)),'count':self.count}

    def page(self,before=None,limit=50):
        limit=max(1,min(100,int(limit)))
        with self.lock:
            self.initialize()
            rows=deque(maxlen=limit)
            for row in self._rows(self.path):
                if before is None or row.get('id',0)<before:rows.append(row)
            return {'items':list(reversed(rows)),'count':self.count}
