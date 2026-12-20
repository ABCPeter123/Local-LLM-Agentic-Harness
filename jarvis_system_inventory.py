"""Bounded local inventory. Never reads credentials, document contents or shell history."""
import argparse
import concurrent.futures
import importlib.metadata
import json
import os
import platform
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

TOOLS=('python','py','git','gh','node','npm','pnpm','docker','kubectl','aws','az',
       'gcloud','rustc','cargo','dotnet','java','go','rg','ffmpeg','nvidia-smi',
       'ollama','pwsh','powershell','cmake','uv','pip','pytest','code','psql',
       'gcc','clang','winget','adb','terraform','cl')
VERSIONS={'python':['--version'],'git':['--version'],'node':['--version'],
          'rustc':['--version'],'cargo':['--version'],'go':['version'],
          'java':['-version'],'cmake':['--version'],'uv':['--version'],
          'nvidia-smi':['--query-gpu=name,driver_version,memory.total','--format=csv,noheader']}
PACKAGES={'numpy','torch','torchaudio','transformers','faster-whisper','ctranslate2',
          'onnxruntime','onnxruntime-gpu','sounddevice','vosk','kokoro','piper-tts',
          'requests','pandas','pytest','pip','llama-cpp-python','scipy'}
MODEL_EXT={'.gguf','.safetensors','.onnx','.pt','.pth'}
ROOT_DIRS=('models','model','runtimes','runtime','jarvis-voice','voices','voice','tools')
BINARIES={'llama-server.exe','llama-cli.exe','llama-bench.exe','llama-server','llama-cli',
          'whisper-cli.exe','whisper.exe','ffmpeg.exe','ffprobe.exe','python.exe','python3',
          'node.exe','ollama.exe','git.exe','cmake.exe'}
CACHE_TTL=24*3600


def _version(item):
    name,path=item
    result={'name':name,'path':path}
    args=VERSIONS.get(name)
    if args and Path(path).suffix.lower() not in ('.cmd','.bat','.ps1'):
        try:
            p=subprocess.run([path,*args],capture_output=True,text=True,errors='replace',
                             timeout=3,stdin=subprocess.DEVNULL,check=False,
                             creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            lines=(p.stdout+'\n'+p.stderr).strip().splitlines()
            if p.returncode==0 and lines:result['version']=lines[0][:160]
        except (OSError,subprocess.TimeoutExpired):pass
    return result


def _hardware():
    info={'os':platform.platform(),'architecture':platform.machine(),'cpu':platform.processor(),
          'logical_cpus':os.cpu_count()}
    if os.name=='nt':
        import ctypes
        from ctypes import wintypes
        class Memory(ctypes.Structure):
            _fields_=[('length',wintypes.DWORD),('load',wintypes.DWORD),
                      ('total',ctypes.c_ulonglong),('available',ctypes.c_ulonglong),
                      ('page_total',ctypes.c_ulonglong),('page_available',ctypes.c_ulonglong),
                      ('virtual_total',ctypes.c_ulonglong),('virtual_available',ctypes.c_ulonglong),
                      ('extended',ctypes.c_ulonglong)]
        m=Memory();m.length=ctypes.sizeof(m)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m)):
            info.update(ram_bytes=m.total,available_ram_bytes=m.available)
    return info


def _disks():
    roots=[]
    if os.name=='nt':
        import ctypes
        kernel=ctypes.windll.kernel32
        mask=kernel.GetLogicalDrives()
        for i in range(26):
            root=chr(65+i)+':\\'
            if mask & (1<<i) and kernel.GetDriveTypeW(root)==3:roots.append(root)
    else:roots=[os.path.abspath(os.sep)]
    out=[]
    for root in roots:
        try:
            total,used,free=shutil.disk_usage(root)
            out.append({'root':root,'total':total,'free':free})
        except OSError:pass
    return out


def _assets(root):
    models=[];envs=[];packages=[];binaries=[];visited=0
    for dirname in ROOT_DIRS:
        start=root/dirname
        if not start.is_dir() or start.is_symlink():continue
        stack=[(start,0)]
        while stack and visited<12000 and len(models)<200:
            folder,depth=stack.pop()
            try:
                with os.scandir(folder) as entries:
                    for item in entries:
                        visited+=1
                        if visited>=12000:break
                        p=Path(item.path)
                        if item.is_symlink() or getattr(item,'is_junction',lambda:False)():continue
                        if getattr(item.stat(follow_symlinks=False),'st_file_attributes',0)&0x400:continue
                        if item.is_file(follow_symlinks=False):
                            if p.name.lower() in BINARIES and len(binaries)<100:
                                binaries.append({'name':p.name,'path':str(p)})
                            if p.suffix.lower() in MODEL_EXT or p.name.lower() in ('model.bin','final.mdl'):
                                models.append({'path':str(p),'bytes':item.stat(follow_symlinks=False).st_size})
                            if p.name.lower()=='python.exe' and p.parent.name.lower()=='scripts':
                                envs.append(str(p))
                        elif item.is_dir(follow_symlinks=False) and depth<5:
                            if item.name.lower() in ('.git','node_modules','__pycache__','cache','logs'):continue
                            if item.name.lower()=='site-packages':
                                try:
                                    for dist in importlib.metadata.distributions(path=[str(p)]):
                                        name=(dist.metadata.get('Name') or '').lower().replace('_','-')
                                        if name in PACKAGES and len(packages)<150:
                                            packages.append({'name':name,'version':dist.version,'location':str(p)})
                                except (OSError,ValueError):pass
                                continue
                            stack.append((p,depth+1))
            except (OSError,PermissionError):pass
    return {'models':models,'binaries':binaries,'environments':sorted(set(envs)),'packages':packages,
            'scan_limited':visited>=12000 or len(models)>=200}


def collect(root):
    root=Path(root).resolve()
    paths=[(name,shutil.which(name)) for name in TOOLS]
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        tools=list(pool.map(_version,[(n,p) for n,p in paths if p]))
    return {'schema':1,'time':time.time(),'root':str(root),'hardware':_hardware(),
            'disks':_disks(),'tools':tools,**_assets(root)}


def load_cached(state):
    try:
        data=json.loads((Path(state)/'system-inventory.json').read_text(encoding='utf8'))
        return data if data.get('schema')==1 else {}
    except (OSError,ValueError,TypeError):return {}


def refresh(state,root,force=False):
    cached=load_cached(state)
    if not force and cached and cached.get('root')==str(Path(root).resolve()) and time.time()-cached['time']<CACHE_TTL:
        return cached
    data=collect(root)
    folder=Path(state);folder.mkdir(parents=True,exist_ok=True)
    tmp=None
    try:
        with tempfile.NamedTemporaryFile(mode='w',encoding='utf8',dir=folder,delete=False) as f:
            json.dump(data,f,indent=2);tmp=f.name
        os.replace(tmp,folder/'system-inventory.json')
    finally:
        if tmp:
            try:os.unlink(tmp)
            except FileNotFoundError:pass
    return data


def context(state):
    data=load_cached(state)
    if not data:return ''
    names=', '.join(t['name'] for t in data.get('tools',[]))
    hardware=data.get('hardware',{})
    ram=round(hardware.get('ram_bytes',0)/1024**3,1)
    gpu=next((t.get('version','') for t in data.get('tools',[]) if t['name']=='nvidia-smi'),'')
    models=', '.join(Path(m['path']).name for m in data.get('models',[])[:8])
    return ('Local inventory, cached. Root: '+data.get('root','')+'. CPU threads: '+
            str(hardware.get('logical_cpus','unknown'))+'. RAM GiB: '+str(ram)+
            '. GPU: '+(gpu or 'unknown')+'. PATH tools: '+names+'. Models: '+models+
            '. Use system_inventory or find_installed for paths and versions. '
            'Check before downloading or installing.')[:1400]


def find(data,query,limit=30):
    query=str(query).strip().casefold()[:160]
    if not query:raise ValueError('Provide a tool, package or model name')
    rows=[]
    for kind in ('tools','binaries','environments','models','packages'):
        for item in data.get(kind,[]):
            value=item if isinstance(item,dict) else {'path':item}
            if query in ' '.join(str(v) for v in value.values()).casefold():
                rows.append({'kind':kind,**value})
    return rows[:max(1,min(100,int(limit)))]


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--root',type=Path,required=True)
    parser.add_argument('--output',type=Path)
    args=parser.parse_args()
    data=collect(args.root)
    if args.output:args.output.write_text(json.dumps(data,indent=2),encoding='utf8')
    else:print(json.dumps(data,indent=2))
