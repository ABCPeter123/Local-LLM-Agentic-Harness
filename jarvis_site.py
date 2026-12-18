"""Fast path for a new, self-contained website in an existing workspace."""
import re
import uuid
from pathlib import Path

PROMPT=(
    'You design polished, responsive standalone websites. Return only a complete HTML document '
    'starting with <!doctype html> and ending with </html>. Include CSS and JavaScript inline. '
    'Use no external assets, libraries, requests or build steps. Make the visual design distinctive '
    'with strong typography, deliberate spacing, accessible contrast and useful interactive controls. '
    'Adapt the content and visual tone to the request. Avoid placeholder text. Keep it under 1800 tokens.'
)


def eligible(task,root,read_only,verify):
    if read_only or not re.search(r'\b(make|create|build|design)\b.{0,55}\b(website|web\s*page|landing page|site)\b',task,re.I):
        return False
    if re.search(r'\b(existing|update|modify|fix|react|nextjs|next\.js|vue|svelte|backend|database|api|login|auth|deploy|full.stack)\b|[/\\]|https?:',task,re.I):
        return False
    root=Path(root)
    if any((root/name).exists() for name in ('index.html','package.json','vite.config.js','next.config.js','app','src')):
        return False
    return not verify or (len(verify)>1 and Path(verify[1]).name=='jarvis_verify.py')


def run(api,ws,task,on_event):
    def emit(kind,data):
        if on_event:on_event(kind,data)
    html=None
    for attempt,limit in enumerate((1900,1100),1):
        emit('model_start',{'turn':attempt})
        emit('phase',{'name':'Designing website, draft '+str(attempt)})
        if attempt>1:emit('notice',{'text':'The first draft was incomplete. Generating a shorter page.'})
        api.show_draft=True
        try:
            result=api.request('/v1/chat/completions',{'model':'local-agent','messages':[
                {'role':'system','content':PROMPT+(' Use a compact layout and finish every tag.' if attempt>1 else '')},
                {'role':'user','content':task}],
                'temperature':.55,'max_tokens':limit,'stream':False,
                'chat_template_kwargs':{'enable_thinking':False}})
        finally:api.show_draft=False
        choice=result['choices'][0];text=choice['message'].get('content') or ''
        match=re.search(r'(?is)(?:<!doctype\s+html[^>]*>\s*)?<html\b.*?</html\s*>',text)
        if match and choice.get('finish_reason')!='length':
            candidate=match.group(0)
            if re.search(r'(?i)<body\b',candidate) and re.search(r'(?i)</body\s*>',candidate):
                html=candidate;break
    if html is None:
        return {'status':'incomplete','answer':'The model could not finish a complete page in two drafts. No files were written.'}
    path='jarvis-sites/site-'+uuid.uuid4().hex[:8]+'/index.html'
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
    return {'status':status,'answer':'Created '+path+'.'+details+' Open the live preview in the task view.',
            'changes':ws.changed}
