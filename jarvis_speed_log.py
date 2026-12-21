"""Append completed request timings without storing prompts or responses."""
from datetime import datetime, timezone
import json
import math
from pathlib import Path, PureWindowsPath


def append_completed(path, metrics, profile=None):
    if not path or not metrics.get('final'):
        return False
    profile=profile or {}
    numbers=('tokens','seconds','decode_tps','prefill_tps','request_tps',
             'prompt_n','cache_n','predicted_n','prompt_ms','predicted_ms','draft_n','draft_n_accepted')
    row={'time':datetime.now(timezone.utc).isoformat(),
         'decode_estimated':bool(metrics.get('decode_estimated',True))}
    for key in numbers:
        value=metrics.get(key)
        if type(value) in (int,float) and math.isfinite(value) and value>=0:
            row[key]=value
    if isinstance(profile.get('model'),str):
        row['model']=PureWindowsPath(profile['model']).name
    for key in ('mtp_depth','prompt_lookup'):
        if type(profile.get(key)) in (int,bool):row[key]=profile[key]
    try:
        with Path(path).open('a',encoding='utf8') as log:
            log.write(json.dumps(row,allow_nan=False)+'\n')
        return True
    except (OSError,ValueError):
        return False
