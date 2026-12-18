"""Local resource, workspace and Git telemetry. Sampling never blocks the UI."""
import csv
import ctypes
import os
from pathlib import Path
import re
import shutil
import subprocess
import threading
import time
from collections import deque

from agent import SKIP, SECRET, reserved_path


def allowed(name):
    return name.lower() not in SKIP and not SECRET.search(name) and not reserved_path(name)


def is_link(path):
    try:
        return path.is_symlink() or bool(getattr(path.lstat(),'st_file_attributes',0)&0x400)
    except OSError:return False


def workspace_path(root, name):
    root=Path(root).resolve()
    rel=Path(name)
    if rel.is_absolute() or any(p=='..' or not allowed(p) for p in rel.parts):
        raise ValueError('Path unavailable')
    path=root/rel
    if any(is_link(p) for p in (path,*path.parents) if p!=root and p.is_relative_to(root)):
        raise ValueError('Links are unavailable')
    path=path.resolve()
    if not path.is_relative_to(root):raise ValueError('Path unavailable')
    return path


def file_view(root,name):
    path=workspace_path(root,name)
    if not path.is_file() or path.suffix.lower() not in {
        '.py','.js','.jsx','.ts','.tsx','.css','.html','.md','.json','.toml','.yaml','.yml',
        '.txt','.ps1','.sh','.c','.cpp','.h','.rs','.go','.sql','.csv','.xml','.ini'}:
        raise ValueError('Text file unavailable')
    with path.open('rb') as f:data=f.read(32769)
    return {'path':str(path.relative_to(Path(root).resolve())).replace('\\','/'),
            'text':data[:32768].decode('utf8','replace'),'truncated':len(data)>32768,
            'size':path.stat().st_size}


def file_tree(root,limit=400,depth=5):
    root=Path(root).resolve();entries=[];truncated=False
    def visit(folder,level):
        nonlocal truncated
        try:
            children=sorted(folder.iterdir(),key=lambda p:(not p.is_dir(),p.name.lower()))
        except OSError:return
        for p in children:
            if not allowed(p.name) or is_link(p):continue
            if len(entries)>=limit:truncated=True;return
            try:
                stat=p.stat();directory=p.is_dir()
            except OSError:continue
            entries.append({'path':p.relative_to(root).as_posix(),'name':p.name,
                            'directory':directory,'level':level,'size':stat.st_size if not directory else 0})
            if directory and level<depth:visit(p,level+1)
            elif directory:truncated=True
    visit(root,0)
    return {'entries':entries,'truncated':truncated}


def git_run(root,args):
    git=shutil.which('git')
    if not git:return None
    try:
        env={**os.environ,'GIT_OPTIONAL_LOCKS':'0','GIT_TERMINAL_PROMPT':'0'}
        r=subprocess.run([git,'-c','core.fsmonitor=false','-C',str(root),*args],
                         capture_output=True,text=True,encoding='utf8',errors='replace',timeout=5,env=env)
        return r.stdout if r.returncode==0 else None
    except (OSError,subprocess.SubprocessError):return None


def git_info(root):
    branch=git_run(root,['rev-parse','--abbrev-ref','HEAD'])
    if branch is None:return {'available':False,'commits':[]}
    status=git_run(root,['status','--porcelain=v1','--untracked-files=normal']) or ''
    log=git_run(root,['log','--all','--topo-order','-30',
                      '--format=%H%x1f%h%x1f%an%x1f%aI%x1f%s%x1f%P%x1f%D%x1e']) or ''
    commits=[]
    for record in log.split('\x1e'):
        fields=record.strip('\r\n').split('\x1f')
        if len(fields)==7:
            row=dict(zip(('hash','short','author','date','subject','parents','refs'),fields))
            row['parents']=row['parents'].split()
            commits.append(row)
    return {'available':True,'branch':branch.strip(),'changes':len(status.splitlines()),'commits':commits}


def git_detail(root,commit):
    if not re.fullmatch(r'[0-9a-f]{40}',commit):raise ValueError('Invalid commit')
    result=git_run(root,['show','--no-ext-diff','--no-renames','--format=short','--stat',commit,'--'])
    if result is None:raise ValueError('Commit unavailable')
    return result[:16000]


def number(s):
    try:return float(s.strip())
    except (ValueError,TypeError):return None


def parse_gpu(output):
    rows=[]
    for row in csv.reader(output.splitlines(),skipinitialspace=True):
        if len(row)<10:continue
        rows.append(dict(zip(('index','name','temperature','utilization','memory_utilization',
                              'memory_used','memory_total','clock','memory_clock','power','power_limit'),
                             [int(number(row[0]) or 0),row[1],*[number(v) for v in row[2:]]])))
    return rows


def gpu_sample():
    exe=shutil.which('nvidia-smi')
    if not exe:
        candidate=Path(os.environ.get('ProgramFiles','C:/Program Files'))/'NVIDIA Corporation/NVSMI/nvidia-smi.exe'
        if candidate.is_file():exe=str(candidate)
    if not exe:return []
    fields='index,name,temperature.gpu,utilization.gpu,utilization.memory,memory.used,memory.total,clocks.sm,clocks.mem,power.draw,power.limit'
    try:
        r=subprocess.run([exe,'--query-gpu='+fields,'--format=csv,noheader,nounits'],
                         capture_output=True,text=True,timeout=3)
        if r.returncode==0:return parse_gpu(r.stdout)
        fallback=subprocess.run([exe,'--query-gpu=index,name,temperature.gpu,utilization.gpu,memory.used,memory.total',
            '--format=csv,noheader,nounits'],capture_output=True,text=True,timeout=3)
        rows=[]
        if fallback.returncode==0:
            for row in csv.reader(fallback.stdout.splitlines(),skipinitialspace=True):
                if len(row)==6:
                    rows.append(dict(index=int(number(row[0]) or 0),name=row[1],temperature=number(row[2]),
                        utilization=number(row[3]),memory_used=number(row[4]),memory_total=number(row[5])))
        return rows
    except (OSError,subprocess.SubprocessError):return []


class SystemSampler:
    def __init__(self):self.previous=None
    def sample(self):
        cpu=ram=used=total=None
        try:
            if os.name=='nt':
                from ctypes import wintypes
                class Memory(ctypes.Structure):
                    _fields_=[('length',wintypes.DWORD),('load',wintypes.DWORD)]+[
                        (x,ctypes.c_ulonglong) for x in ('total','available','page_total','page_available',
                                                        'virtual_total','virtual_available','extended')]
                m=Memory();m.length=ctypes.sizeof(m)
                if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m)):
                    ram=m.load;total=m.total;used=m.total-m.available
                idle,kernel,user=(wintypes.FILETIME() for _ in range(3))
                if ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(idle),ctypes.byref(kernel),ctypes.byref(user)):
                    val=lambda f:(f.dwHighDateTime<<32)|f.dwLowDateTime
                    now=(val(idle),val(kernel)+val(user))
                else:now=None
            else:
                fields=Path('/proc/stat').read_text().splitlines()[0].split()[1:]
                ticks=list(map(int,fields[:8]));now=(ticks[3]+ticks[4],sum(ticks))
                mem={line.split(':')[0]:int(line.split()[1])*1024 for line in
                     Path('/proc/meminfo').read_text().splitlines() if len(line.split())>=2}
                total=mem['MemTotal'];used=total-mem.get('MemAvailable',mem['MemFree'])
                ram=round(100*used/total,1)
            if now and self.previous:
                delta=now[1]-self.previous[1]
                if delta>0:cpu=round(max(0,min(100,100*(1-(now[0]-self.previous[0])/delta))),1)
            self.previous=now
        except (OSError,ValueError,KeyError,AttributeError):pass
        return {'cpu':cpu,'ram':ram,'ram_used':used,'ram_total':total}


class ResourceMonitor:
    def __init__(self,workspace,interval=3):
        self.root=Path(workspace).resolve();self.interval=interval;self.lock=threading.Lock()
        self.stop=threading.Event();self.refresh=threading.Event();self.history=deque(maxlen=120)
        self.current={};self.details={};self.detail_at=0;self.thread=None
    def start(self):
        self.thread=threading.Thread(target=self.loop,name='jarvis-monitor',daemon=True);self.thread.start()
    def close(self):
        self.stop.set();self.refresh.set()
        if self.thread:self.thread.join(timeout=6)
    def loop(self):
        sampler=SystemSampler()
        while not self.stop.is_set():
            now=time.time();sample={'time':now,**sampler.sample(),'gpus':gpu_sample()}
            try:
                d=shutil.disk_usage(self.root)
                sample.update(disk=round(100*d.used/d.total,1),disk_used=d.used,disk_total=d.total)
            except OSError:pass
            if self.refresh.is_set() or (self.detail_at and now-self.detail_at>20):
                self.refresh.clear()
                detail={'tree':file_tree(self.root),'git':git_info(self.root)}
                with self.lock:self.details=detail;self.detail_at=now
            with self.lock:self.current=sample;self.history.append(sample)
            self.refresh.wait(self.interval)
    def snapshot(self,details=False,force=False):
        with self.lock:
            result={'current':self.current,'history':list(self.history)}
            if details:
                result.update(self.details)
                if force or not self.detail_at or time.time()-self.detail_at>20:self.refresh.set()
            return result
