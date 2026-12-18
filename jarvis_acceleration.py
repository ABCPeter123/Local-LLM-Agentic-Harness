"""Bounded CPU, memory and disk settings for the local Jarvis runtime."""
import ctypes
import hashlib
import json
import os
import re
import shutil
import tempfile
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
    ram=max(0,min(4096 if fast else 2048,(available-2*GIB)//MIB//4))
    # Some builds interpret zero as unlimited, so retain a small bounded cache.
    ram=max(64,ram)
    return {'mode':mode,'settings':{'--threads':str(threads),'--threads-batch':str(batch),'--cache-ram':str(ram)},
            'io_workers':max(1,min(16 if fast else 10,cpus+2)),
            'cpu_workers':max(1,min(6 if fast else 4,cpus-2)),
            'index_bytes':64*MIB if fast and available>=8*GIB else 24*MIB if available>=4*GIB else 6_000_000}


def flag_supported(helptext,flag):
    return bool(re.search(r'(?<![\w-])'+re.escape(flag)+r'(?=[\s,=]|$)',helptext))


def disk_options(helptext,cache,model,mode):
    info={'enabled':False,'path':str(cache),'reason':'baseline' if mode=='baseline' else 'runtime does not advertise disk cache'}
    if mode=='baseline' or not all(flag_supported(helptext,x) for x in ('--cache-disk','--cache-disk-max-size')):
        return [],info
    try:
        cache=Path(cache).resolve();cache.mkdir(parents=True,exist_ok=True)
        free=shutil.disk_usage(cache).free
        limit=min((16384 if mode=='throughput' else 8192),max(0,(free-2*GIB)//MIB//4))
        if limit<512:
            info['reason']='less than 512 MiB cache budget after reserve';return [],info
        model=Path(model).resolve()
        try:
            st=model.stat();version=f'{st.st_size}|{st.st_mtime_ns}'
        except OSError:version='unknown'
        identity=hashlib.sha256((str(model).casefold()+'|'+version).encode()).hexdigest()[:20]
        path=cache/'prompt-cache'/identity;path.mkdir(parents=True,exist_ok=True)
        info.update(enabled=True,path=str(path),limit_mib=limit,reason='enabled')
        return ['--cache-disk',str(path),'--cache-disk-max-size',str(limit)],info
    except OSError as exc:
        info['reason']='cache unavailable: '+str(exc);return [],info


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
