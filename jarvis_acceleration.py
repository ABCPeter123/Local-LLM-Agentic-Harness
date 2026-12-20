"""Bounded CPU, memory and disk settings for the local Jarvis runtime."""
import ctypes
from contextlib import contextmanager
import hashlib
import json
import os
import re
import shutil
import tempfile
import threading
from pathlib import Path

MIB=1024**2
GIB=1024**3
MODES=('baseline','auto','throughput')


def available_memory():
    try:
        if os.name=='nt':
            from ctypes import wintypes
            class Memory(ctypes.Structure):
                _fields_=[('length',wintypes.DWORD),('load',wintypes.DWORD)]+[
                    (k,ctypes.c_ulonglong) for k in ('total','available','page_total','page_available',
                    'virtual_total','virtual_available','extended')]
            m=Memory();m.length=ctypes.sizeof(m)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m)):
                return int(m.available)
        else:
            fields={line.split(':')[0]:int(line.split()[1])*1024
                    for line in Path('/proc/meminfo').read_text().splitlines() if len(line.split())>=2}
            return fields.get('MemAvailable',fields.get('MemFree',0))
    except (OSError,ValueError,AttributeError):pass
    return 0


def tuning(mode,available=None,cpus=None):
    if mode not in MODES:raise ValueError('Unknown performance mode')
    if mode=='baseline':return {'mode':mode,'settings':{},'io_workers':1,'cpu_workers':1,'index_bytes':6000000}
    available=available_memory() if available is None else max(0,available)
    cpus=max(1,cpus or os.cpu_count() or 1)
    fast=mode=='throughput'
    # Keep some logical processors and memory available for the OS and GPU runtime.
    threads=max(1,min(12 if fast else 8,cpus-(1 if fast else 2)))
    batch=max(1,min(16 if fast else 12,cpus))
    reserve=768*MIB
    ram=64 if available<=GIB else max(0,min(12288 if fast else 8192,
                                           max(0,available-reserve)*85//100//MIB))
    # Some builds interpret zero as unlimited, so retain a small bounded cache.
    ram=max(64,ram)
    return {'mode':mode,'settings':{'--threads':str(threads),'--threads-batch':str(batch),'--cache-ram':str(ram)},
            'io_workers':max(1,min(16 if fast else 10,cpus+2)),
            'cpu_workers':max(1,min(6 if fast else 4,cpus-2)),
            'available_mib':available//MIB,'reserve_mib':reserve//MIB,
            'index_bytes':64*MIB if fast and available>=8*GIB else 24*MIB if available>=4*GIB else 6_000_000}


def flag_supported(helptext,flag):
    return bool(re.search(r'(?<![\w-])'+re.escape(flag)+r'(?=[\s,=]|$)',helptext))


def disk_options(helptext,cache,model,mode):
    info={'enabled':False,'path':str(cache),'reason':'baseline' if mode=='baseline' else 'runtime does not advertise disk cache'}
    if mode=='baseline':
        return [],info
    if not all(flag_supported(helptext,x) for x in ('--cache-disk','--cache-disk-max-size')):
        return [],info
    try:
        cache=Path(cache).resolve()
        if not cache.is_dir():
            cache.mkdir(parents=True,exist_ok=True)
            if not cache.is_dir():
                raise OSError('Failed to create cache directory')
        free=shutil.disk_usage(cache).free
        # Improved cache size calculation: reserve 10% for safety, minimum 1GB
        reserved=1*GIB
        available=free-reserved
        if available<reserved:
            info['reason']='insufficient cache space (less than reserved)';return [],info
        limit=min((16384 if mode=='throughput' else 8192),max(1024,available//MIB//4))
        if limit<512:
            info['reason']='insufficient cache space (less than 512 MiB after reserve)';return [],info
        model=Path(model).resolve()
        try:
            st=model.stat()
            version=f'{st.st_size}|{st.st_mtime_ns}|{st.st_ctime_ns}'
        except OSError:version='unknown'
        # Improved identity: include more metadata for better cache invalidation
        identity=hashlib.sha256((str(model).casefold()+'|'+version).encode()).hexdigest()[:20]
        path=cache/'prompt-cache'/identity
        # Ensure parent directory exists
        path.parent.mkdir(parents=True,exist_ok=True)
        if not path.is_dir():
            path.mkdir(parents=True,exist_ok=True)
        info.update(enabled=True,path=str(path),limit_mib=limit,reason='enabled')
        return ['--cache-disk',str(path),'--cache-disk-max-size',str(limit)],info
    except OSError as exc:
        info['reason']='cache unavailable: '+str(exc);return [],info


def slot_options(helptext,cache,model,mode,settings,executable,layers,depth):
    """Configure llama-server's explicit slot persistence when disk cache flags are absent."""
    if mode=='baseline' or not flag_supported(helptext,'--slot-save-path'):
        return [],None
    try:
        root=Path(cache).resolve();root.mkdir(parents=True,exist_ok=True)
        if shutil.disk_usage(root).free < 2*GIB:
            return [],None
        def fingerprint(path):
            p=Path(path).resolve();s=p.stat()
            return (str(p).casefold(),s.st_size,s.st_mtime_ns)
        kv_settings={k:v for k,v in settings.items() if k not in
                     ('--threads','--threads-batch','--cache-ram')}
        identity=json.dumps([fingerprint(model),fingerprint(executable),kv_settings,layers,depth],sort_keys=True)
        key=hashlib.sha256(identity.encode()).hexdigest()[:24]
        path=root/'slot-cache'/key;path.mkdir(parents=True,exist_ok=True)
        return ['--slot-save-path',str(path)],path
    except (OSError,ValueError):
        return [],None


class SlotCache:
    """Coalesce snapshots of the single server slot after inference has ended."""
    def __init__(self,api,path,info=None,*,debounce=1.5,min_interval=30):
        self.api=api;self.path=Path(path);self.last_saved=0;self.restored=False
        self.info=info if info is not None else {}
        self.condition=threading.Condition();self.io_lock=threading.Lock()
        self.worker=None;self.pending=False;self.closed=False
        self.generation=0;self.saved_generation=0;self.active=0
        self.requested_at=0;self.debounce=max(0,debounce);self.min_interval=max(0,min_interval)

    @contextmanager
    def inference(self):
        """Track actual chat requests, including failed and cancelled requests."""
        with self.condition:
            self.generation+=1;self.active+=1
            self.condition.notify_all()
        try:yield
        finally:
            with self.condition:
                self.active-=1;self.condition.notify_all()

    def restore(self):
        if not (self.path/'slot.bin').is_file():return False
        try:
            result=self.api.request('/slots/0?action=restore',{'filename':'slot.bin'},timeout=30)
            self.restored=bool(result.get('n_restored',0))
            self.info['state']='restored' if self.restored else 'ready'
        except (OSError,ValueError,RuntimeError):self.info['state']='restore failed'
        return self.restored

    def save(self,generation=None):
        import time
        if generation is None:
            with self.condition:generation=self.generation
        with self.io_lock:
            try:
                result=self.api.request('/slots/0?action=save',{'filename':'slot-next.bin'},timeout=30)
                if result.get('n_saved',0) and (self.path/'slot-next.bin').is_file():
                    os.replace(self.path/'slot-next.bin',self.path/'slot.bin')
                    with self.condition:
                        # A new request may begin while the snapshot is being written.
                        self.saved_generation=max(self.saved_generation,generation)
                        self.last_saved=time.monotonic();self.info['state']='saved'
                        self.condition.notify_all()
                    return True
            except (OSError,ValueError,RuntimeError):pass
            with self.condition:self.info['state']='save failed'
            return False

    def schedule(self):
        import time
        with self.condition:
            if self.closed or self.generation<=self.saved_generation:return False
            self.pending=True;self.requested_at=time.monotonic()
            self._start_worker_locked();self.condition.notify_all()
            return True

    def _start_worker_locked(self):
        if self.worker is None:
            self.worker=threading.Thread(target=self._save_loop,daemon=True)
            self.worker.start()

    def _save_loop(self):
        import time
        while True:
            with self.condition:
                dirty=self.generation>self.saved_generation
                if not dirty or (not self.pending and not self.closed):
                    self.worker=None;return
                if self.active:
                    self.condition.wait();continue
                if not self.closed:
                    due=max(self.requested_at+self.debounce,
                            self.last_saved+self.min_interval if self.last_saved else 0)
                    delay=due-time.monotonic()
                    if delay>0:
                        self.condition.wait(delay);continue
                generation=self.generation;self.pending=False
            if not self.save(generation):
                with self.condition:
                    # A later schedule can retry. Avoid spinning on a broken server.
                    if not self.pending or self.closed:
                        self.worker=None;return

    def close(self):
        with self.condition:
            self.closed=True
            if self.generation>self.saved_generation:self._start_worker_locked()
            worker=self.worker;self.condition.notify_all()
        if worker:worker.join(timeout=35)


def stage_model(source,cache):
    """Copy a GGUF once to a user-selected disk. Never modify the original."""
    source=Path(source).resolve(strict=True);cache=Path(cache).resolve()
    before=source.stat()
    if source.suffix.lower()!='.gguf' or not source.is_file():raise ValueError('Expected a GGUF file')
    with source.open('rb') as f:
        if f.read(4)!=b'GGUF':raise ValueError('Invalid GGUF signature')
    fingerprint=f'{source}|{before.st_size}|{before.st_mtime_ns}|{before.st_ctime_ns}'
    key=hashlib.sha256(fingerprint.encode()).hexdigest()
    folder=cache/'models'/key;folder.mkdir(parents=True,exist_ok=True)
    target=folder/'model.gguf';manifest=folder/'manifest.json'
    if target.is_file() and manifest.is_file() and target.stat().st_size==before.st_size:
        try:
            record=json.loads(manifest.read_text(encoding='ascii'))
            if record['mtime_ns']==target.stat().st_mtime_ns:return target
            check=hashlib.sha256()
            with target.open('rb') as f:
                while chunk:=f.read(8*MIB):check.update(chunk)
            if check.hexdigest()==record['sha256']:return target
        except (OSError,ValueError,KeyError,TypeError):pass
    if shutil.disk_usage(folder).free<before.st_size+GIB:raise OSError('Insufficient free space for model staging')
    fd,tmp=tempfile.mkstemp(prefix='copy-',suffix='.tmp',dir=folder)
    try:
        digest=hashlib.sha256()
        with os.fdopen(fd,'wb') as out,source.open('rb') as inp:
            while chunk:=inp.read(8*MIB):out.write(chunk);digest.update(chunk)
            out.flush();os.fsync(out.fileno())
        after=source.stat()
        if (before.st_size,before.st_mtime_ns,before.st_ctime_ns)!=(after.st_size,after.st_mtime_ns,after.st_ctime_ns):
            raise OSError('Source changed during model staging')
        check=hashlib.sha256()
        with open(tmp,'rb') as f:
            while chunk:=f.read(8*MIB):check.update(chunk)
        if check.digest()!=digest.digest():raise OSError('Staged model checksum mismatch')
        os.replace(tmp,target)
        manifest.write_text(json.dumps({'sha256':digest.hexdigest(),'mtime_ns':target.stat().st_mtime_ns}),encoding='ascii')
        return target
    finally:
        try:os.unlink(tmp)
        except FileNotFoundError:pass
