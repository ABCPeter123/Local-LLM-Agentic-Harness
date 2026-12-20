"""Create a standalone workspace overview for an unqualified dashboard request."""
from collections import Counter
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import re
import uuid


class DashboardLayoutNeeded(ValueError):
    """The data needs a layout beyond the default chart renderer."""


def matches(task):
    return bool(re.fullmatch(
        r'\s*(?:please\s+)?(?:(?:can|could|would)\s+you\s+)?'
        r'(?:make|create|build|design)\s+(?:me\s+)?(?:a|an|some(?:\s+some)?)\s+'
        r'(?:cool\s+)?dashboard(?:\s+that\s+would\s+be\s+cool)?[.!?\s]*', task, re.I))


def source_request(task):
    """Recognize an explicit dashboard request with a single JSON file."""
    match = re.fullmatch(
        r'\s*(?:please\s+)?(?:make|create|build)\s+(?:me\s+)?a\s+dashboard\s+from\s+'
        r'(?:"([^"\r\n]+\.json)"|`([^`\r\n]+\.json)`|([^\s"`]+\.json))[.!?]?\s*', task, re.I)
    return next(value for value in match.groups() if value is not None) if match else None


def template_request(task):
    parts=re.split(r'\s+using\s+(?:the\s+template\s+)?',task.strip(),maxsplit=1,flags=re.I)
    if len(parts)!=2:
        return None
    source=source_request(parts[0])
    template=parts[1].rstrip('.!?').strip(' `"')
    if source and Path(template).suffix.lower() in ('.html','.htm'):
        return source,template
    return None


TEMPLATE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Workspace dashboard</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#110d0a;color:#f6e4d0;font:15px/1.5 system-ui,sans-serif}
main{max-width:1100px;margin:auto;padding:clamp(18px,4vw,48px)}header{border-bottom:1px solid #694126;padding-bottom:20px}
.eyebrow,small{color:#c4936d;font-size:11px;letter-spacing:.11em;text-transform:uppercase}
h1{margin:5px 0;font-size:clamp(28px,5vw,46px);line-height:1.15}p{color:#c6a78d;margin:6px 0}
.metrics{display:grid;grid-template-columns:repeat(auto-fit,minmax(125px,1fr));gap:12px;margin:20px 0}
article,section{border:1px solid #694126;border-radius:14px;background:linear-gradient(135deg,#2a1a10,#1c120c)}
article{padding:16px}article strong{display:block;color:#ffb16b;font-size:clamp(22px,4vw,34px)}
.grid{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1.8fr);gap:14px}
section{padding:17px;min-width:0}h2{font-size:19px;margin:0 0 12px}
.barrow{margin:10px 0}.barlabel{display:flex;justify-content:space-between;gap:8px;font-size:13px}
.track{height:7px;border-radius:8px;background:#49301e;margin-top:4px;overflow:hidden}.fill{height:100%;background:linear-gradient(90deg,#b9551e,#ffac55);border-radius:8px}
input,select{background:#1b110b;color:#f4d8bc;border:1px solid #785033;border-radius:8px;padding:8px;min-width:0}
.controls{display:flex;gap:8px;margin-bottom:10px;flex-wrap:wrap}.controls input{flex:1}
table{width:100%;border-collapse:collapse;font-size:13px;table-layout:fixed}td,th{text-align:left;padding:9px 4px;border-bottom:1px solid #51331f;overflow-wrap:anywhere}
td:last-child,th:last-child{text-align:right;width:75px}th{color:#c4936d;font-size:11px;text-transform:uppercase}
@media(max-width:680px){.grid{grid-template-columns:1fr}}
</style></head><body><main><header><div class="eyebrow">J.A.R.V.I.S. / Workspace</div>
<h1>Workspace dashboard</h1><p id="root"></p><small id="stamp"></small></header>
<div class="metrics"><article><small>Files scanned</small><strong id="count"></strong></article>
<article><small>Total size</small><strong id="size"></strong></article>
<article><small>File types</small><strong id="types"></strong></article></div>
<div class="grid"><section><h2>File types</h2><div id="bars"></div></section>
<section><h2>Recent files</h2><div class="controls"><input id="filter" placeholder="Filter file names" aria-label="Filter file names">
<select id="sort" aria-label="Sort files"><option value="time">Newest</option><option value="name">Name</option><option value="size">Largest</option></select></div>
<table><thead><tr><th>Path</th><th>Size</th></tr></thead><tbody id="rows"></tbody></table></section></div>
<p id="limit"></p></main><script type="application/json" id="data">__DATA__</script>
<script>
const d=JSON.parse(document.getElementById('data').textContent),el=id=>document.getElementById(id);
const size=n=>n<1024?n+' B':n<1048576?(n/1024).toFixed(1)+' KB':(n/1048576).toFixed(1)+' MB';
el('root').textContent=d.root;el('stamp').textContent='Snapshot '+new Date(d.time).toLocaleString();
el('count').textContent=d.count.toLocaleString();el('size').textContent=size(d.size);el('types').textContent=Object.keys(d.types).length;
el('limit').textContent=d.limited?'Scan limit reached. This snapshot covers the first 3,500 files.':'Snapshot of accessible workspace files. Reload the dashboard task to refresh.';
const types=Object.entries(d.types).sort((a,b)=>b[1]-a[1]).slice(0,12),max=types[0]?.[1]||1;
for(const [name,n] of types){const row=document.createElement('div');row.className='barrow';
 const label=document.createElement('div');label.className='barlabel';const a=document.createElement('span'),b=document.createElement('span');
 a.textContent=name;b.textContent=n;label.append(a,b);const track=document.createElement('div'),fill=document.createElement('div');
 track.className='track';fill.className='fill';fill.style.width=(100*n/max)+'%';track.append(fill);row.append(label,track);el('bars').append(row);}
function render(){const q=el('filter').value.toLowerCase(),sort=el('sort').value;
 const files=d.recent.filter(f=>f.path.toLowerCase().includes(q)).sort((a,b)=>sort==='name'?a.path.localeCompare(b.path):sort==='size'?b.size-a.size:b.time-a.time);
 el('rows').replaceChildren();for(const f of files){const tr=document.createElement('tr'),a=document.createElement('td'),b=document.createElement('td');
 a.textContent=f.path;b.textContent=size(f.size);tr.append(a,b);el('rows').append(tr);}}
el('filter').addEventListener('input',render);el('sort').addEventListener('change',render);render();
</script></body></html>"""


def build(ws):
    types, recent, total, count = Counter(), [], 0, 0
    for p in ws.files(ws.root):
        try:
            stat = p.stat()
            rel = p.relative_to(ws.root).as_posix()
        except (OSError, ValueError):
            continue
        count += 1
        total += stat.st_size
        types[p.suffix.lower() or '(none)'] += 1
        recent.append({'path': rel, 'size': stat.st_size, 'time': stat.st_mtime})
    recent.sort(key=lambda row: row['time'], reverse=True)
    data = json.dumps({'root': str(ws.root), 'time': datetime.now(timezone.utc).isoformat(),
                       'count': count, 'size': total, 'types': dict(types),
                       'recent': recent[:100], 'limited': count >= 3500}, ensure_ascii=True)
    data = data.replace('<', '\\u003c').replace('>', '\\u003e').replace('&', '\\u0026')
    return 'jarvis-dashboards/workspace-status-' + uuid.uuid4().hex[:12] + '.html', TEMPLATE.replace('__DATA__', data)


def render_series(title, raw):
    """Render chart data with the shared dashboard layout."""
    if not isinstance(raw, str) or len(raw) > 64_000:
        raise ValueError('Dashboard JSON must be at most 64000 characters')
    data = json.loads(raw)
    charts = data.get('charts') if isinstance(data, dict) else None
    if charts is None and isinstance(data,(dict,list)):
        raise DashboardLayoutNeeded('Use a custom template for data without a charts array')
    if not isinstance(charts, list) or not 1 <= len(charts) <= 6:
        raise ValueError('Dashboard JSON must contain one to six charts')
    clean = []
    for entry in charts:
        if not isinstance(entry, dict):
            raise ValueError('Each chart must be an object')
        name, labels, values = (entry.get(key) for key in ('title', 'labels', 'values'))
        kind, unit = entry.get('kind', 'line'), entry.get('unit', '')
        if not isinstance(name, str) or not name.strip() or len(name) > 100:
            raise ValueError('Each chart needs a title of up to 100 characters')
        if kind not in ('line', 'bar') or not isinstance(unit, str) or len(unit) > 24:
            raise ValueError('Use a line or bar chart and a unit of up to 24 characters')
        if not isinstance(labels, list) or not isinstance(values, list) or not 1 <= len(labels) == len(values) <= 180:
            raise ValueError('Each chart needs one to 180 matching labels and values')
        if any(not isinstance(label, str) or len(label) > 70 for label in labels):
            raise ValueError('Chart labels must be strings of up to 70 characters')
        if any(type(value) not in (int, float) or abs(value) > 1e15 or not math.isfinite(value) for value in values):
            raise ValueError('Chart values must be finite numbers up to 1e15 in magnitude')
        clean.append(dict(title=name.strip(), labels=labels, values=values, kind=kind, unit=unit))
    source = data.get('source', '')
    if not isinstance(source, str) or len(source) > 240:
        raise ValueError('Dashboard source must be text of up to 240 characters')
    payload = json.dumps(dict(title=title, charts=clean, source=source), ensure_ascii=True)
    payload = payload.replace('<', '\\u003c').replace('>', '\\u003e').replace('&', '\\u0026')
    template = Path(__file__).with_name('jarvis_dashboard_template.html').read_text(encoding='utf8')
    return template.replace('__DATA__', payload)


def build_series(ws, title, raw='', source='', template=''):
    if source:
        if raw:
            raise ValueError('Use data_json or a JSON file path')
        path = ws.path(source)
        if path.suffix.lower() != '.json':
            raise ValueError('Select a workspace JSON file')
        with path.open(encoding='utf-8-sig') as reader:
            raw = reader.read(64_001)
    if template:
        path = ws.path(template)
        if path.suffix.lower() not in ('.html','.htm'):
            raise ValueError('Select a workspace HTML template')
        with path.open(encoding='utf-8-sig') as reader:
            layout = reader.read(256_001)
        slot = '<script type="application/json" id="dashboard-data">__JARVIS_DASHBOARD_DATA__</script>'
        if len(layout)>256_000 or layout.count(slot)!=1 or layout.count('__JARVIS_DASHBOARD_DATA__')!=1:
            raise ValueError('Template must include one dashboard data slot: '+slot)
        if not isinstance(raw,str) or len(raw)>64_000:
            raise ValueError('Dashboard JSON must be at most 64000 characters')
        payload=json.dumps(json.loads(raw),ensure_ascii=True,allow_nan=False)
        payload=payload.replace('<','\\u003c').replace('>','\\u003e').replace('&','\\u0026')
        html=layout.replace('__JARVIS_DASHBOARD_DATA__',payload)
    else:
        html = render_series(title, raw)
    return 'jarvis-dashboards/report-' + uuid.uuid4().hex[:12] + '.html', html
