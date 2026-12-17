"""Static local HTML project report. No server, scripts, or network dependencies."""
import html
import json
from datetime import datetime, timezone
from pathlib import Path
from agent import atomic


def render(project, output):
    p=Path(output).resolve();state=project.state.resolve()
    if p.is_relative_to(project.workspace) or p.suffix.lower()!='.html':raise ValueError('Dashboard must be an HTML file outside the editable workspace')
    # Permit replacing only the project's default report; never overwrite arbitrary files.
    if p.exists() and p!=state/'dashboard.html':raise FileExistsError(p)
    data=project.load();rows=data['tasks'];a=state/'audit.json'
    audit=json.loads(a.read_text(encoding='utf8')) if a.exists() else {}
    esc=lambda x:html.escape(str(x),quote=True)
    verified=sum(r['status']=='verified' for r in rows.values());calls=sum(r.get('model_calls',0) for r in rows.values());tokens=sum(r.get('tokens',0) for r in rows.values())
    tr=[]
    for name,t in project.tasks.items():
        r=rows[name];status=r['status']
        if status=='pending' and audit.get('status') in ('failed','checking'):status='audit-blocked'
        elif status=='pending' and any(rows[d]['status']!='verified' for d in t['depends']):status='blocked'
        tr.append('<tr><td><strong>'+esc(name)+'</strong><p>'+esc(t['objective'])+'</p></td><td>'+esc(', '.join(t['depends']) or 'None')+'</td><td>'+esc(status)+'</td><td>'+esc(r['attempts'])+'</td><td>'+esc(r.get('model_calls',0))+'</td><td>'+esc(r.get('tokens',0))+'</td></tr>')
    audits=''.join('<tr><td>'+esc(r['task'])+'</td><td>'+esc(r['status'])+'</td><td><pre>'+esc(r.get('output',''))+'</pre></td></tr>' for r in audit.get('checks',[]))
    stamp=datetime.fromtimestamp(audit['checked_at'],timezone.utc).isoformat() if audit.get('checked_at') else 'Not yet run'
    page='''<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>LocalAI Project</title><style>
    *{box-sizing:border-box}body{font:15px system-ui,sans-serif;margin:0;background:#10151e;color:#e5eaf2}main{max-width:1200px;margin:auto;padding:30px}h1{font-size:28px}h2{font-size:19px;margin-top:28px}p{color:#aab7c9;overflow-wrap:anywhere}section{display:flex;gap:16px;flex-wrap:wrap}.metric{flex:1;min-width:140px;background:#1a2331;border:1px solid #334155;border-radius:10px;padding:18px}.metric strong{display:block;font-size:30px;margin-top:8px}table{border-collapse:collapse;width:100%;font-size:14px;background:#17202c}td,th{text-align:left;padding:12px;border-bottom:1px solid #334155;vertical-align:top}th{background:#202d3d;color:#b7c5d6}td p{margin:5px 0 0;max-width:520px}pre{white-space:pre-wrap;overflow-wrap:anywhere;margin:0;color:#f4b8ac}.scroll{overflow-x:auto}small{color:#9caec3}</style><main><h1>LocalAI project dashboard</h1>'''
    page+='<p>'+esc(project.workspace)+'</p><section>' + ''.join(f'<div class="metric">{esc(k)}<strong>{esc(v)}</strong></div>' for k,v in [('Historically verified',f'{verified}/{len(rows)}'),('Model calls',calls),('Generated tokens',tokens),('Last audit',audit.get('status','not checked'))])+'</section>'
    page+='<h2>Task backlog</h2><div class="scroll"><table><thead><tr><th>Task / objective</th><th>Depends on</th><th>Status</th><th>Attempts</th><th>Calls</th><th>Tokens</th></tr></thead><tbody>'+''.join(tr)+'</tbody></table></div>'
    page+='<h2>Regression audit</h2><p>'+esc(stamp)+'</p><div class="scroll"><table><thead><tr><th>Task</th><th>Result</th><th>Output</th></tr></thead><tbody>'+audits+'</tbody></table></div><p><small>Historical verification does not guarantee current correctness. Regenerate this report to refresh it. No data leaves the device.</small></p></main></html>'
    repair_path=state/'repair.json'
    if repair_path.exists():
        repair=json.loads(repair_path.read_text(encoding='utf8'))
        section='<h2>Latest regression repair</h2><p>'+esc(repair.get('task',''))+' · '+esc(repair.get('status','unknown'))+' · '+esc(repair.get('model_calls',0))+' calls</p>'
        page=page.replace('</main></html>',section+'</main></html>')
    p.parent.mkdir(parents=True,exist_ok=True);atomic(p,page.encode());return p
