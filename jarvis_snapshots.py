"""Explicit local snapshots of files recorded by the latest Jarvis task."""
import hashlib
import json
import os
import tempfile
import time
import uuid
import zipfile
from pathlib import Path
from jarvis_monitor import workspace_path

MAX_FILE=16*1024**2
MAX_TOTAL=128*1024**2


def latest_changes(workspace,state):
    root=Path(workspace).resolve()
    folder=Path(state)/'tasks'
    if not folder.is_dir():return {'task':None,'files':[]}
    for path in sorted(folder.glob('*.json'),key=lambda p:p.stat().st_mtime_ns,reverse=True)[:200]:
        try:
            if path.stat().st_size>20*1024**2:continue
            data=json.loads(path.read_text(encoding='utf8'))
            if Path(data.get('root','')).resolve()!=root or not data.get('changes'):continue
            files=[]
            for name,record in data['changes'].items():
                try:
                    p=workspace_path(root,name)
                    if p.is_file():
                        if p.stat().st_size>MAX_FILE:raise ValueError('File exceeds snapshot limit')
                        h=hashlib.sha256(p.read_bytes()).hexdigest()
                        status='changed since Jarvis edit' if record.get('after') and h!=record['after'] else 'modified' if record.get('before') else 'created'
                    else:status='missing'
                    files.append({'path':name,'status':status})
                except (OSError,ValueError,AttributeError):continue
            if files:return {'task':path.name,'files':sorted(files,key=lambda r:r['path'])}
        except (OSError,ValueError,TypeError,AttributeError):continue
    return {'task':None,'files':[]}


def save_snapshot(workspace,state,task,selected):
    info=latest_changes(workspace,state)
    if not task or task!=info['task']:raise ValueError('The latest task changed. Refresh the file list.')
    allowed={f['path'] for f in info['files']}
    if not isinstance(selected,list) or not selected or not all(isinstance(n,str) for n in selected):
        raise ValueError('Select at least one file')
    if len(selected)!=len(set(selected)) or not set(selected)<=allowed:raise ValueError('Select files from the latest task')
    folder=Path(state)/'snapshots';folder.mkdir(parents=True,exist_ok=True)
    destination=folder/(time.strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:8]+'.zip')
    fd,tmp=tempfile.mkstemp(prefix='snapshot-',suffix='.tmp',dir=folder);os.close(fd)
    manifest={'workspace':str(Path(workspace).resolve()),'task':task,'created':time.time(),'files':[]}
    total=0
    try:
        with zipfile.ZipFile(tmp,'w',zipfile.ZIP_DEFLATED,compresslevel=3) as archive:
            for name in sorted(selected):
                p=workspace_path(workspace,name)
                if not p.exists():
                    manifest['files'].append({'path':name,'missing':True});continue
                if not p.is_file():raise ValueError('Selected path is not a file')
                with p.open('rb') as f:content=f.read(MAX_FILE+1)
                total+=len(content)
                if len(content)>MAX_FILE or total>MAX_TOTAL:raise ValueError('Snapshot size limit exceeded')
                if name=='_jarvis_snapshot.json':raise ValueError('Reserved snapshot filename')
                archive.writestr(name,content)
                manifest['files'].append({'path':name,'sha256':hashlib.sha256(content).hexdigest(),'size':len(content)})
            archive.writestr('_jarvis_snapshot.json',json.dumps(manifest,ensure_ascii=False,indent=2))
        os.replace(tmp,destination)
    finally:
        try:os.unlink(tmp)
        except FileNotFoundError:pass
    return {'path':str(destination),'count':len(manifest['files'])}
