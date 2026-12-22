"""Run project-local Python tools through the explicitly enabled command capability."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile


def registry(ws):
    manifest=ws.path('.jarvis-tools.json')
    if not manifest.exists():return {}
    if not manifest.is_file() or manifest.stat().st_size>65536:
        raise ValueError('Invalid workspace tool manifest')
    entries=json.loads(manifest.read_text(encoding='utf8'))
    if not isinstance(entries,dict) or len(entries)>50:
        raise ValueError('Manifest must map up to 50 tool names to definitions')
    result={}
    for name,item in entries.items():
        if not isinstance(name,str) or not name.isidentifier() or not isinstance(item,dict):
            raise ValueError('Invalid workspace tool definition')
        script=item.get('script');description=item.get('description','')
        if not isinstance(script,str) or not isinstance(description,str):
            raise ValueError('Tool definitions require a script and description')
        path=ws.path(script)
        if path.suffix.lower()!='.py' or not path.is_file():
            raise ValueError('Tool script must be an existing workspace Python file: '+name)
        result[name]={'script':path.relative_to(ws.root).as_posix(),'description':description[:300]}
    return result


def call(ws,name,arguments):
    if not ws.commands:raise ValueError('Command execution is disabled')
    if not isinstance(arguments,str) or len(arguments)>16000:
        raise ValueError('Arguments must be a JSON object of at most 16000 characters')
    args=json.loads(arguments)
    if not isinstance(args,dict):raise ValueError('Arguments must be a JSON object')
    tools=registry(ws)
    if name not in tools:raise ValueError('Unknown workspace tool')
    script=ws.path(tools[name]['script'])
    with tempfile.TemporaryFile(dir=ws.state) as output:
        try:
            from jarvis_cancel import run_cancellable
            proc=run_cancellable([sys.executable,'-B',str(script)],cancel=getattr(ws,'cancel',None),cwd=ws.root,
                                input=json.dumps(args).encode('utf8'),stdout=output,
                                stderr=subprocess.STDOUT,timeout=60,shell=False)
        finally:
            ws.command_used=True;ws.read_hash.clear();ws.verified=None
            ws.epoch+=1;ws.index_dirty=True
        output.seek(0,2);size=output.tell();output.seek(max(0,size-8000))
        text=output.read().decode('utf8','replace')
    return f'exit={proc.returncode}\n'+('[earlier output omitted]\n' if size>8000 else '')+text
