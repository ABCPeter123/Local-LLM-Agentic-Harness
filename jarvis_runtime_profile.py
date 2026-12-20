"""Validated, explicit runtime profiles produced by the local benchmark."""
import json
import os
from pathlib import Path
import tempfile

from jarvis_acceleration import MODES


def validate_configuration(cfg):
    required={'name','mode','depth','layers','threads','batch_threads','batch_size',
              'checkpoint_step','kv_type','cache_reuse'}
    if not isinstance(cfg,dict) or set(cfg)!=required:raise ValueError('Invalid runtime configuration fields')
    if not isinstance(cfg['name'],str) or cfg['mode'] not in MODES or cfg['kv_type'] not in ('q8_0','f16','q4_0'):
        raise ValueError('Invalid runtime profile mode or KV type')
    limits={'depth':(0,8),'layers':(0,99),'threads':(1,os.cpu_count() or 1),
            'batch_threads':(1,os.cpu_count() or 1),'batch_size':(64,8192),
            'checkpoint_step':(1,8192),'cache_reuse':(0,8192)}
    for key,(low,high) in limits.items():
        value=cfg[key]
        if value is None and key in ('threads','batch_threads','checkpoint_step','cache_reuse'):continue
        if type(value) is not int or not low<=value<=high:raise ValueError('Invalid runtime profile '+key)
    return dict(cfg)


def launch_settings(candidate):
    settings={}
    for key,flags in {'threads':('--threads',),'batch_threads':('--threads-batch',),
                      'batch_size':('--batch-size',),'checkpoint_step':('--checkpoint-min-step',),
                      'kv_type':('--cache-type-k','--cache-type-v'),'cache_reuse':('--cache-reuse',)}.items():
        if candidate[key] is not None:
            for flag in flags:settings[flag]=str(candidate[key])
    return settings


def fingerprint(root):
    from engine import EXE,MODEL
    root=Path(root)
    return {str(rel):[p.stat().st_size,p.stat().st_mtime_ns]
            for rel in (EXE,MODEL) for p in (root/rel,)}


def save_profile(path,cfg,root):
    data={'schema':1,'configuration':validate_configuration(cfg),'runtime_files':fingerprint(root)}
    path=Path(path).resolve()
    with tempfile.NamedTemporaryFile(mode='w',encoding='utf8',dir=path.parent,delete=False) as out:
        tmp=Path(out.name);json.dump(data,out,indent=2);out.write('\n')
    try:os.replace(tmp,path)
    finally:tmp.unlink(missing_ok=True)


def load_profile(path,root):
    raw=Path(path).read_bytes()
    if len(raw)>65536:raise ValueError('Runtime profile is too large')
    data=json.loads(raw.decode('utf-8-sig'))
    if not isinstance(data,dict) or data.get('schema')!=1:raise ValueError('Unsupported runtime profile')
    if data.get('runtime_files')!=fingerprint(root):
        raise ValueError('Model or runtime changed. Run the benchmark again.')
    return validate_configuration(data.get('configuration'))
