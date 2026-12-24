"""Compare real speculative decoding with and without a local corpus warm-up.

This opt-in Windows experiment never changes the normal JARVIS configuration.
"""
import argparse
import ast
import hashlib
import json
from pathlib import Path
import random
import re
import secrets
import time

import engine
from jarvis_acceleration import tuning
from jarvis_ssd_lookup_probe import probe_server
import unified_local_ai as runtime


CORPUS_FILES = (
    'jarvis-web/floating.jsx', 'jarvis-web/live_dashboard.jsx',
    'jarvis-web/conversations.css', 'jarvis-web/window_layout.js',
    'jarvis_speed_log.py', 'project_cases.py', 'jarvis_voice_activity.py',
    'jarvis_audio_utils.py', 'jarvis_visuals.py', 'jarvis_ui.html',
)
WORKLOADS = {
    'web_app': ('Create a compact standalone HTML tip splitter with bill amount, tip percent, '
                'number of people and a live per-person total. Include accessible labels, '
                'responsive styling and working JavaScript. Return the complete HTML only.'),
    'python': ('Write a Python in-memory task scheduler with add, cancel and pop_due methods. '
               'Use stable ordering for equal timestamps, validate inputs, and include focused '
               'unittest tests. Return only the Python source.'),
    'javascript': ('Write a JavaScript function createUndoHistory with push, undo, redo and reset. '
                   'Handle empty history and discard redo entries after a push. Include concise '
                   'examples demonstrating the behavior. Return only JavaScript.'),
    'explanation': ('Explain database transactions to a beginner using a money transfer example. '
                    'Cover atomicity, isolation and rollback. Write about 180 words in clear prose.'),
}
EDIT_CASES = {
    'window_layout': ('jarvis-web/window_layout.js', '.slice(0,200)', '.slice(0,100)'),
    'speed_log': ('jarvis_speed_log.py', 'profile=profile or {}',
                  'profile={} if profile is None else profile'),
    'command_center_page': ('jarvis_ui.html', '<title>J.A.R.V.I.S. V__JARVIS_VERSION__ | Command Center</title>',
                            '<title>JARVIS Command Center</title>'),
}
DEFAULT = {'--spec-ngram-mod-n-match':24, '--spec-ngram-mod-n-min':48, '--spec-ngram-mod-n-max':64}
SHORT = {'--spec-ngram-mod-n-match':16, '--spec-ngram-mod-n-min':16, '--spec-ngram-mod-n-max':48}
LONG = {'--spec-ngram-mod-n-match':24, '--spec-ngram-mod-n-min':48, '--spec-ngram-mod-n-max':128}
EXTENDED = {'--spec-ngram-mod-n-match':24, '--spec-ngram-mod-n-min':48, '--spec-ngram-mod-n-max':256}
MODES = {'default_cold':(DEFAULT,False), 'default_warm':(DEFAULT,True),
         'short_cold':(SHORT,False), 'short_warm':(SHORT,True),
         'long_cold':(LONG,False), 'extended_cold':(EXTENDED,False)}
DEFAULT_MODES = ('default_cold','default_warm','short_cold','short_warm')
# The server must fit the sampled token and every draft token in one batch.
MODE_BATCH = {'long_cold':{'--batch-size':'256','--ubatch-size':'256'},
              'extended_cold':{'--batch-size':'512','--ubatch-size':'512'}}


def corpus(project):
    parts=[]; manifest=[]
    for name in CORPUS_FILES:
        path=project/name
        if not path.is_file():
            continue
        data=path.read_text(encoding='utf8')
        parts.append('### '+name+'\n'+data)
        manifest.append({'path':name,'sha256':hashlib.sha256(data.encode()).hexdigest()})
    text='\n\n'.join(parts)
    if not text or len(text)>32000:
        raise ValueError('Expected a nonempty corpus of at most 32000 characters')
    return text,manifest


def quality_notes(name, content):
    source=re.sub(r'^\s*```(?:python|javascript|js|html)?\s*|\s*```\s*$', '', content, flags=re.I)
    notes={'characters':len(content)}
    if name=='python':
        try: ast.parse(source); notes['python_parses']=True
        except SyntaxError: notes['python_parses']=False
    if name=='web_app':
        notes['html_has_script']='</script>' in source.lower()
        notes['html_closed']='</html>' in source.lower()
    return notes


def warm(api, text):
    start=time.monotonic()
    reply=api.request('/v1/chat/completions',{
        'model':'local-benchmark','messages':[{'role':'user','content':
        'Local reference source for lookup initialization. Reply OK.\n\n'+text}],
        'max_tokens':1,'temperature':0,'seed':42,'stream':False,'cache_prompt':False,
        'chat_template_kwargs':{'enable_thinking':False}},timeout=180)
    return {'wall_seconds':round(time.monotonic()-start,3),'timings':reply.get('timings',{})}


def run_sample(api, name, prompt, tokens, output):
    start=time.monotonic()
    reply=api.request('/v1/chat/completions',{
        'model':'local-benchmark','messages':[{'role':'user','content':prompt}],
        'max_tokens':tokens,'temperature':0,'seed':42,'stream':False,'cache_prompt':False,
        'chat_template_kwargs':{'enable_thinking':False}},timeout=180)
    elapsed=time.monotonic()-start
    choice=reply['choices'][0]; content=choice['message'].get('content') or ''
    output.write_text(content,encoding='utf8')
    return {'wall_seconds':round(elapsed,3),'timings':reply.get('timings') or {},
            'finish_reason':choice.get('finish_reason'),
            'content_sha256':hashlib.sha256(content.encode()).hexdigest(),
            'quality_checks':quality_notes(name,content)}


def edit_workloads(project):
    prompts={}; expected={}
    for name,(path,old,new) in EDIT_CASES.items():
        source=(project/path).read_text(encoding='utf8')
        if source.count(old)!=1:
            raise ValueError('Expected one replacement in '+path)
        expected[name]=source.replace(old,new,1)
        prompts[name]=('Edit the file below by replacing the exact text '+json.dumps(old)+
            ' with '+json.dumps(new)+'. Preserve every other character. Return the entire '
            'modified file only, without markdown fences or commentary.\n\n'+source)
    return prompts,expected


def matches_edit(content,expected):
    content=content.strip()
    if content.startswith('```') and content.endswith('```'):
        content=content.split('\n',1)[1][:-3].rstrip()
    return content==expected.strip()


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--root',type=Path,default=Path(r'E:\LocalAI'))
    parser.add_argument('--tokens',type=int)
    parser.add_argument('--suite',choices=('general','edits'),default='general')
    parser.add_argument('--modes',nargs='+',choices=MODES,default=list(DEFAULT_MODES))
    args=parser.parse_args()
    if args.tokens is None: args.tokens=1536 if args.suite=='edits' else 512
    if not 64<=args.tokens<=2048: parser.error('--tokens must be between 64 and 2048')
    root=args.root.resolve(); project=Path(__file__).resolve().parent
    text,manifest=corpus(project)
    workloads,expected=edit_workloads(project) if args.suite=='edits' else (WORKLOADS,{})
    stamp=time.strftime('%Y%m%d-%H%M%S')+'-'+secrets.token_hex(3)
    out=root/'jarvis-state'/('lookup-tuning-'+stamp); out.mkdir(parents=True,exist_ok=False)
    settings={'--ctx-size':'16384',**tuning('auto')['settings']}
    order=list(args.modes); random.Random(42).shuffle(order)
    (out/'settings.json').write_text(json.dumps({'settings':settings,'tokens':args.tokens,
        'modes':{m:MODES[m] for m in order},'mode_batch':{m:MODE_BATCH.get(m,{}) for m in order},
        'order':order,'corpus':manifest,
        'corpus_characters':len(text),'suite':args.suite,'workloads':list(workloads)},indent=2),encoding='utf8')
    print('Logs:',out,flush=True)
    with (out/'results.jsonl').open('x',encoding='utf8',buffering=1) as log:
        for mode in order:
            options,prewarm=MODES[mode]
            print('Starting',mode,flush=True)
            mode_settings={**settings,**MODE_BATCH.get(mode,{})}
            with probe_server(root,mode_settings,'baseline',None,out/(mode+'-server.log'),options) as api:
                if prewarm:
                    runtime.wait_cool(70,120)
                    row={'mode':mode,'workload':'warmup',**warm(api,text)}
                    log.write(json.dumps(row)+'\n'); print(mode,'warmup',row['wall_seconds'],flush=True)
                for name,prompt in workloads.items():
                    runtime.wait_cool(70,120)
                    output=out/(mode+'-'+name+'.txt')
                    row={'mode':mode,'workload':name,
                         **run_sample(api,name,prompt,args.tokens,output)}
                    if name in expected:
                        row['quality_checks']['exact_edit_match']=matches_edit(
                            output.read_text(encoding='utf8'),expected[name])
                    log.write(json.dumps(row)+'\n')
                    print(mode,name,'decode',row['timings'].get('predicted_per_second'),
                          'wall',row['wall_seconds'],flush=True)


if __name__=='__main__':
    main()
