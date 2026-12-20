"""Bounded, content-free voice diagnostics stored with the workspace state."""
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path

LIMIT = 256 * 1024
ENUMS = {
    'mode': {'wake', 'command', 'followup'},
    'endpoint': {'settled', 'limit', 'manual'},
    'outcome': {'recognized', 'empty', 'decode_error', 'candidate'},
    'status': {'connected', 'reconnecting', 'unavailable', 'wake_rejected'},
}
NUMBERS = {'seconds', 'voiced_seconds', 'floor', 'peak', 'resumes', 'decode_seconds'}


def record(path, kind, data, limit=LIMIT):
    """Write only known measurements. Never store transcripts or audio."""
    if kind not in ('capture', 'health'):
        return
    row = {'time': datetime.now(timezone.utc).isoformat(), 'kind': kind}
    for key, allowed in ENUMS.items():
        value = data.get(key)
        if isinstance(value, str) and value in allowed:
            row[key] = value
    for key in NUMBERS:
        value = data.get(key)
        if type(value) in (int, float) and 0 <= value <= 3600 and math.isfinite(value):
            row[key] = value
    path = Path(path)
    try:
        if path.exists() and path.stat().st_size >= limit:
            os.replace(path, path.with_suffix(path.suffix + '.1'))
        with path.open('a', encoding='utf8') as output:
            output.write(json.dumps(row, sort_keys=True) + '\n')
    except OSError:
        pass
