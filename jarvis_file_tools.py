"""Bounded, read-only file discovery and Git inspection."""
import os
from pathlib import Path
import re
import subprocess
import time

from agent import SKIP,SECRET

VERSION_NAME=re.compile(r'(?:^|[_. -])(?:v\d+|old|legacy|backup|archive|bak)(?:[_. -]|$)',re.I)


def git_read(root,args,timeout=4):
    env={**os.environ,'GIT_TERMINAL_PROMPT':'0','GIT_OPTIONAL_LOCKS':'0'}
    return subprocess.run(['git','--no-optional-locks','-C',str(root),*args],
        capture_output=True,timeout=timeout,env=env,check=False)


def find_files(ws,query='',path='.',versions=False,limit=40):
    """Match names once. Never interpret the query as a shell expression."""
    root=ws.path(path);query=str(query).strip().casefold()[:160]
    limit=max(1,min(100,int(limit)));end=time.monotonic()+4
    if root.is_file():names=[root.name]
    else:
        names=None
        try:
            result=git_read(root,['ls-files','--cached','--others','--exclude-standard','-z'])
            if result.returncode==0:
                names=result.stdout.decode('utf8','surrogateescape').split('\0')
        except (OSError,subprocess.TimeoutExpired):pass
        if names is None:
            names=[]
            for folder,dirs,files in os.walk(root,followlinks=False):
                dirs[:]=sorted(d for d in dirs if d.lower() not in SKIP and not SECRET.search(d)
                    and not (Path(folder)/d).is_symlink())
                names.extend(str((Path(folder)/f).relative_to(root)) for f in sorted(files))
                if len(names)>=5000 or time.monotonic()>=end:break
    hits=[]
    for name in names:
        if time.monotonic()>=end:break
        if not name:continue
        p=Path(name)
        if query and query not in p.name.casefold():continue
        if versions and not VERSION_NAME.search(p.name):continue
        try:
            rel=(root/p).relative_to(ws.root).as_posix() if root.is_dir() else root.relative_to(ws.root).as_posix()
            target=ws.path(rel)
            if not target.is_file():continue
        except (OSError,ValueError):continue
        hits.append(rel)
        if len(hits)>=limit:break
    return sorted(set(hits),key=str.casefold)


def file_info(ws,path):
    p=ws.path(path)
    if not p.is_file():raise ValueError('File not found')
    st=p.stat()
    return {'path':p.relative_to(ws.root).as_posix(),'bytes':st.st_size,'modified':st.st_mtime}


def git_history(ws,path='.',count=12):
    p=ws.path(path);count=max(1,min(30,int(count)))
    result=git_read(ws.root,['log',f'-{count}','--date=iso-strict',
        '--format=%h %ad %s','--name-status','--',p.relative_to(ws.root).as_posix()])
    if result.returncode:raise ValueError('Git history is unavailable')
    return result.stdout.decode('utf8','replace')[:8000] or 'No Git history for this path.'


def version_inventory_request(task):
    match=re.fullmatch(
        r'\s*(?:please\s+)?(?:find|list|show|locate)\s+(?:me\s+)?(?:the\s+)?files?\b'
        r'.*?\b(?:old|older|legacy|previous|earlier)\s+(?:versions?\s+(?:of\s+)?)?'
        r'(?:like\s+)?([a-z0-9_-]{2,60})[.!?\s]*',task,re.I)
    return match.group(1) if match else None


def version_inventory(ws,query):
    hits=find_files(ws,query,versions=True,limit=100)
    lines=['Version-labelled files:'] if hits else ['No version-labelled files found.']
    lines.extend('- '+p for p in hits)
    if query.casefold()=='jarvis':
        try:
            _,source=ws.read(ws.path('jarvis_ui.py'))
            for ext in ('js','css'):
                old='jarvis_ui.'+ext;current='jarvis_react.'+ext
                if current in source and ws.path(old).is_file():
                    lines.append('- '+old+' may be a legacy UI asset. The server serves '+current+'.')
        except (OSError,ValueError,UnicodeError):pass
    if hits:lines.append('Version labels alone do not establish that a file is unused.')
    return '\n'.join(lines)
