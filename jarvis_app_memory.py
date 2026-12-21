"""Reuse browser-verified standalone apps for identical workspace requests."""
import hashlib
import json
import os
from pathlib import Path
import re
import threading
import time

from agent import atomic
from jarvis_app_check import check_plan


MAX_ENTRIES=8
MAX_HTML=12000
LOCK=threading.Lock()


def enabled():
    return os.environ.get('JARVIS_APP_MEMORY','1').strip().lower() not in ('0','off','false')


def reusable(task):
    return not re.search(r'\b(?:today|latest|current|fresh|another|different|unique|real[- ]time|right now)\b',
                         task,re.I)


def digest(text):
    return hashlib.sha256(text.encode('utf8')).hexdigest()


def valid_html(text):
    return (isinstance(text,str) and 100<=len(text)<=MAX_HTML
            and bool(re.search(r'<html\b',text,re.I))
            and bool(re.search(r'</html\s*>\s*$',text,re.I)))


def valid_entry(row):
    if (not isinstance(row,dict) or not isinstance(row.get('task'),str)
            or not 1<=len(row['task'])<=1600 or not valid_html(row.get('html'))
            or row.get('sha256')!=digest(row['html'])):
        return False
    try:
        check_plan(row.get('cases'))
        return True
    except (ValueError,TypeError,KeyError):
        return False


def load(state):
    try:
        path=Path(state)/'app-reuse.json'
        if path.stat().st_size>1024*1024:return []
        data=json.loads(path.read_text(encoding='utf8'))
        if data.get('version')!=1 or not isinstance(data.get('entries'),list):return []
        return [r for r in data['entries'][:MAX_ENTRIES] if valid_entry(r)]
    except (OSError,ValueError,TypeError,AttributeError):
        return []


def find(state,task):
    if not state or not enabled() or not isinstance(task,str) or not reusable(task):return None
    return next((r for r in load(state) if r['task']==task.strip()),None)


def remember(state,task,html,verification,cases):
    if (not state or not enabled() or not isinstance(task,str) or not reusable(task) or not verification
            or verification.get('error') or not isinstance(verification.get('passed'),int)):
        return False
    row={'task':task.strip(),'html':html,'cases':cases,'time':int(time.time())}
    if not valid_html(html):return False
    row['sha256']=digest(html)
    if not valid_entry(row) or verification['passed']!=len(cases):return False
    try:
        path=Path(state)/'app-reuse.json'
        with LOCK:
            path.parent.mkdir(parents=True,exist_ok=True)
            rows=[r for r in load(state) if r['task']!=row['task']]
            atomic(path,json.dumps({'version':1,'entries':[row,*rows][:MAX_ENTRIES]},
                                   ensure_ascii=False).encode('utf8'))
        return True
    except (OSError,ValueError,TypeError):
        return False
