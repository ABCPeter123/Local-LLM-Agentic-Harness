"""Browse local directories for the workspace selector."""
import os
from pathlib import Path

from jarvis_monitor import allowed,is_link


def drive_roots():
    if os.name=='nt':
        import ctypes
        mask=ctypes.windll.kernel32.GetLogicalDrives()
        return [str(Path(chr(65+i)+':\\')) for i in range(26) if mask & (1<<i)]
    return ['/']


def directories(value=''):
    roots=drive_roots()
    path=Path(value).expanduser() if value else Path.home()
    if not path.is_absolute():raise ValueError('Enter an absolute directory path')
    path=path.resolve(strict=True)
    if not path.is_dir():raise ValueError('Select an existing directory')
    children=[]
    try:
        for p in path.iterdir():
            if not allowed(p.name) or is_link(p):continue
            try:
                if p.is_dir():children.append({'name':p.name,'path':str(p)})
            except OSError:continue
    except PermissionError:raise ValueError('Access to this directory is unavailable')
    children.sort(key=lambda x:x['name'].casefold())
    return {'path':str(path),'parent':str(path.parent) if path.parent!=path else '',
            'roots':roots,'children':children[:300],'truncated':len(children)>300}
