"""Validate declarative charts and workspace documents for the local display."""
import json
import math

DOCUMENTS={'.pdf','.html','.htm','.png','.jpg','.jpeg','.webp','.gif','.svg'}
PREVIEW_CSP=("default-src 'none'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
             "img-src 'self' data: blob:; font-src 'self' data:; connect-src 'none'; frame-src 'none'; "
             "object-src 'none'; base-uri 'none'; form-action 'none'; sandbox allow-scripts allow-forms")


def document_limit(suffix):
    suffix=suffix.lower()
    if suffix=='.pdf':return 30*1024*1024
    if suffix in ('.html','.htm','.js'):return 8*1024*1024
    return 3_000_000


def document_stamp(path):
    try:
        stat=path.stat()
        return stat.st_mtime_ns,stat.st_size
    except FileNotFoundError:
        return None


def html_snapshot(ws):
    files={}
    for path in ws.files(ws.root):
        if path.suffix.lower() not in ('.html','.htm'):continue
        try:
            stat=path.stat()
            files[path.relative_to(ws.root).as_posix()]=(stat.st_mtime_ns,stat.st_size)
        except OSError:pass
    return files


def generated_html(ws,before):
    changed=[(stamp[0],path) for path,stamp in html_snapshot(ws).items() if before.get(path)!=stamp]
    return max(changed)[1] if changed else ''


def visual(ws,kind,title,data_json='',path=''):
    title=str(title or 'Visualization').strip()[:100]
    if kind in ('bar','line'):
        if not isinstance(data_json,str) or len(data_json)>12000:raise ValueError('Invalid chart data')
        data=json.loads(data_json)
        if not isinstance(data,dict):raise ValueError('Use an object with labels and values')
        labels=data.get('labels');values=data.get('values')
        if (not isinstance(labels,list) or not isinstance(values,list) or not 1<=len(labels)<=40 or
                len(labels)!=len(values) or any(not isinstance(x,str) or len(x)>70 for x in labels) or
                any(type(x) not in (int,float) or not math.isfinite(x) or abs(x)>1e15 for x in values)):
            raise ValueError('Provide up to 40 matching labels and finite numeric values')
        return {'kind':kind,'title':title,'labels':labels,'values':values}
    if kind=='document':
        file=ws.path(path)
        if not file.is_file() or file.suffix.lower() not in DOCUMENTS:
            raise ValueError('Select a supported workspace document or image')
        limit=document_limit(file.suffix)
        if file.stat().st_size>limit:raise ValueError('Document exceeds the display size limit')
        return {'kind':'document','title':title,'path':file.relative_to(ws.root).as_posix(),
                'extension':file.suffix.lower()}
    raise ValueError('Choose bar, line, or document')
