"""Fast path for a new, self-contained website in an existing workspace."""
import re
import uuid
from pathlib import Path

from jarvis_intent import app_preview_request

PROMPT=(
    'You design polished, responsive standalone websites. Return only a complete HTML document '
    'starting with <!doctype html> and ending with </html>. Include CSS and JavaScript inline. '
    'Use no external assets, libraries, requests or build steps. Make the visual design distinctive '
    'with strong typography, deliberate spacing, accessible contrast and useful interactive controls. '
    'Adapt the content and visual tone to the request. Avoid placeholder text. Keep it under 1800 tokens.'
)

APP_PROMPT=(
    'Build a working standalone browser app as one complete HTML document. Include responsive CSS and '
    'functional JavaScript inline. Implement the requested interactions with native form controls and '
    'descriptive labels. Use compact CSS to create an original layout and style. Avoid optional features, '
    'long comments and repeated markup. Add rows programmatically when needed. '
    'Use no external assets, libraries, requests, browser storage or build steps. '
    'Return only the complete HTML document. Aim for about 1000 tokens so the closing tags fit.'
)


def eligible(task,root,read_only,verify):
    new_app=app_preview_request(task) and re.search(
        r'\b(?:standalone|self-contained|client-side)\s+(?:browser|web)\s+app(?:lication)?\b',task,re.I)
    new_site=re.search(r'\b(make|create|build|design)\b.{0,55}\b(website|web\s*page|landing page|site)\b',task,re.I)
    if read_only or not (new_app or new_site):
        return False
    if re.search(r'\b(existing|update|modify|fix|react|nextjs|next\.js|vue|svelte|backend|database|api|login|auth|deploy|full[- ]?stack|persistent|localStorage|indexedDB|multi[- ]?(?:file|page|service|user))\b|[/\\]|https?:',task,re.I):
        return False
    if re.search(r'\b(?:big|large|complex|production)\s+(?:[\w-]+\s+){0,2}(?:app(?:lication)?|site|website|project|system)\b',task,re.I):
        return False
    root=Path(root)
    if any((root/name).exists() for name in ('index.html','package.json','vite.config.js','next.config.js','app','src')):
        return False
    return not verify or (len(verify)>1 and Path(verify[1]).name=='jarvis_verify.py')


def run(api,ws,task,on_event):
    def emit(kind,data):
        if on_event:on_event(kind,data)
    html=None
    app=app_preview_request(task)
    label='browser app' if app else 'website'
    prompt=APP_PROMPT if app else PROMPT
    for attempt,limit in enumerate((1700,1450) if app else (1900,1100),1):
        emit('model_start',{'turn':attempt})
        emit('phase',{'name':'Building '+label+', draft '+str(attempt)})
        if attempt>1:emit('notice',{'text':'The first draft was incomplete. Generating a shorter page.'})
        api.show_draft=True
        try:
            result=api.request('/v1/chat/completions',{'model':'local-agent','messages':[
                {'role':'system','content':prompt+(' Use a compact layout and finish every tag.' if attempt>1 else '')},
                {'role':'user','content':task}],
                'temperature':.55,'max_tokens':limit,'stream':False,
                'chat_template_kwargs':{'enable_thinking':False}})
        finally:api.show_draft=False
        choice=result['choices'][0];text=choice['message'].get('content') or ''
        match=re.search(r'(?is)(?:<!doctype\s+html[^>]*>\s*)?<html\b.*?</html\s*>',text)
        if match:
            candidate=match.group(0)
            if re.search(r'(?i)<body\b',candidate) and re.search(r'(?i)</body\s*>',candidate):
                html=candidate;break
    if html is None:
        return {'status':'incomplete','answer':'The model could not finish a complete page in two drafts. No files were written.'}
    path=('jarvis-apps/app-' if app else 'jarvis-sites/site-')+uuid.uuid4().hex[:8]+'/index.html'
    emit('tool_start',{'name':'write_file','target':path})
    written=ws.call('write_file',{'path':path,'content':html})
    emit('tool_result',{'name':'write_file','target':path,'result':written})
    if written.startswith('ERROR'):
        return {'status':'incomplete','answer':written}
    status='completed_unverified';details=''
    if ws.verify_argv:
        emit('verify_start',{})
        output=ws.call('verify',{})
        if ws.verified and ws.verified['exit']==0:status='verified';details=' Scoped checks passed.'
        else:status='incomplete';details=' Checks failed: '+str(output)[-800:]
        emit('tool_result',{'name':'verify','target':path,'result':str(output)[-1600:]})
    result={'status':status,'answer':'Created '+path+'.'+details,'changes':ws.changed}
    if app and status in ('verified','completed_unverified') and getattr(ws,'visual_event',None):
        displayed=ws.call('show_visual',{'kind':'document','title':'Generated browser app','path':path})
        if displayed.startswith('Opened floating display:'):
            result['preview_path']=path
    elif not app:
        result['answer']+=' Open the live preview in the task view.'
    return result
