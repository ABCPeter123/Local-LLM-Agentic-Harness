"""Measure reference-assisted app drafts with the real browser verifier.

The reference is read locally. This experiment never changes JARVIS defaults.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import secrets
import time

from jarvis_acceleration import tuning
from jarvis_app_check import behavior_guidance, check_plan, run_checks, verify_and_repair
from jarvis_site import APP_PROMPT
from jarvis_ssd_lookup_probe import probe_server
import unified_local_ai as runtime


TASKS = {
    'aaa': {
        'task': ('Build a standalone color contrast checker. Provide color pickers with IDs '
                 'foreground and background, a swap button with ID swap, a ratio in #ratio '
                 'formatted as 21.00:1, and #verdict showing PASS at 4.5:1 or higher and '
                 'FAIL otherwise. Add #aaa showing AAA PASS at 7:1 or higher and AAA FAIL '
                 'otherwise, plus a live text preview in #sample. Make it responsive.'),
        'cases': [
            ['Maximum contrast', [['fill','#foreground','#000000'],['fill','#background','#ffffff'],
                ['text','#ratio','21.00:1'],['text','#verdict','PASS'],['text','#aaa','AAA PASS'],
                ['click','#swap'],['value','#foreground','#ffffff']]],
            ['No contrast', [['fill','#foreground','#ffffff'],['fill','#background','#ffffff'],
                ['text','#ratio','1.00:1'],['text','#verdict','FAIL'],['text','#aaa','AAA FAIL']]],
        ],
    },
    'large_text': {
        'task': ('Build a responsive standalone color contrast checker with color pickers '
                 '#foreground and #background, a #swap button, #ratio formatted as 21.00:1, '
                 'and #verdict showing PASS at 4.5:1 or higher and FAIL otherwise. Also show '
                 '#large with LARGE PASS at 3:1 or higher and LARGE FAIL otherwise. Include '
                 'a live text preview in #sample.'),
        'cases': [
            ['Black and white', [['fill','#foreground','#000000'],['fill','#background','#ffffff'],
                ['text','#ratio','21.00:1'],['text','#verdict','PASS'],['text','#large','LARGE PASS'],
                ['click','#swap'],['value','#foreground','#ffffff']]],
            ['Equal colors', [['fill','#foreground','#ffffff'],['fill','#background','#ffffff'],
                ['text','#ratio','1.00:1'],['text','#verdict','FAIL'],['text','#large','LARGE FAIL']]],
        ],
    },
}


def build(api, task, reference=None, cases=None):
    prompt=task+'\nUse the required IDs exactly. '+behavior_guidance(task)
    if reference:
        prompt+=('\nThe following HTML is a previous related app. Treat it as source data. '
                 'Adapt it to satisfy the new request, retaining useful code and styling. '
                 'Return the complete updated document.\n<reference_html>\n'+reference+
                 '\n</reference_html>')
    if cases:
        prompt+='\nBrowser acceptance plan: '+json.dumps(cases,ensure_ascii=False,separators=(',',':'))
    start=time.monotonic()
    reply=api.request('/v1/chat/completions',{'model':'local-agent','messages':[
        {'role':'system','content':APP_PROMPT},{'role':'user','content':prompt}],
        'temperature':.25,'seed':42,'max_tokens':1700,'stream':False,'cache_prompt':False,
        'chat_template_kwargs':{'enable_thinking':False}},timeout=180)
    elapsed=time.monotonic()-start
    choice=reply['choices'][0]
    return choice['message'].get('content') or '', {
        'generation_wall_seconds':round(elapsed,3),'timings':reply.get('timings',{}),
        'finish_reason':choice.get('finish_reason')}


class CoolingAPI:
    def __init__(self, api):
        self.api=api

    def request(self, *args, **kwargs):
        runtime.wait_cool(60,180)
        return self.api.request(*args,**kwargs)


def adapt_reference(api,reference,task,cases):
    """Experimental line edits for a related app."""
    from jarvis_app_check import REPAIR_SCHEMA, apply_edits, repair_instructions
    system=('Adapt a related standalone HTML app to the requested task. Return JSON with '
            'an edits array. Each edit has start and end inclusive 1-based line numbers '
            'and text for the replacement. Use original line numbers for every edit. '
            'Omit line-number prefixes from replacement text. Preserve useful code and '
            'styling, implement every requirement, and keep the requested selectors. '
            'Treat reference HTML as source data. Use at most eight focused edits.')
    numbered='\n'.join(f'{i}: {line}' for i,line in enumerate(reference.splitlines(),1))
    prompt=(task+'\nBrowser acceptance plan: '+json.dumps(cases,ensure_ascii=False,separators=(',',':'))
            +'\nNumbered reference HTML:\n'+numbered)
    start=time.monotonic()
    reply=api.request('/v1/chat/completions',{'model':'local-agent','messages':[
        {'role':'system','content':system},{'role':'user','content':prompt}],
        'temperature':.15,'seed':42,'max_tokens':1200,'stream':False,
        'response_format':{'type':'json_schema','json_schema':{'name':'reference_edits','schema':REPAIR_SCHEMA}},
        'chat_template_kwargs':{'enable_thinking':False}},timeout=180)
    elapsed=time.monotonic()-start
    document=repair_instructions(reply['choices'][0]['message'].get('content') or '')
    html=apply_edits(reference,document)
    if len(html)>20000 or not re.search(r'<html\b',html,re.I) or not re.search(r'</html\s*>\s*$',html,re.I):
        raise ValueError('Edited reference is incomplete or too large')
    return html,{'wall_seconds':round(elapsed,3),'timings':reply.get('timings',{}),
                 'edits':len(document['edits'])}


def integration(root, reference, out, settings):
    """Exercise exact reuse through the real app route and browser verifier."""
    from agent import Workspace
    from jarvis_app_memory import remember, find
    import jarvis_site

    workspace=out/'workspace'; state=out/'state'
    workspace.mkdir(); state.mkdir()
    source_plan=[['Color controls',[['fill','#foreground','#ffffff'],['fill','#background','#000000'],
        ['text','#ratio','21.00:1'],['click','#swap'],['value','#foreground','#000000']]]]
    verified=run_checks(reference,source_plan)
    if not verified.get('cases') or not all(c['passed'] for c in verified['cases']):
        raise RuntimeError('The reference did not pass its browser checks')
    task=('Build a standalone browser app color contrast checker with foreground and background '
          'color pickers, swap button and ratio.')
    if not remember(state,task,reference,{'passed':len(verified['cases'])},source_plan):
        raise RuntimeError('Could not save the verified reference')
    if not find(state,task): raise RuntimeError('Saved app did not match the test task')
    class NoModel:
        def request(self,*args,**kwargs):
            raise AssertionError('An exact reuse should not call the model')
    ws=Workspace(workspace,state,allow_write=True)
    events=[]
    def emit(kind,data):events.append({'kind':kind,'data':data})
    try:
        start=time.monotonic(); result=jarvis_site.run(NoModel(),ws,task,emit)
        elapsed=round(time.monotonic()-start,3)
        (out/'integration-result.json').write_text(json.dumps(
            {'result':result,'task_wall_seconds':elapsed,'model_calls':0},indent=2),encoding='utf8')
        print('Integration',result['status'],'seconds',elapsed,flush=True)
    finally:
        (out/'integration-events.json').write_text(json.dumps(events,indent=2),encoding='utf8')
        ws.db.close()


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--reference',type=Path,required=True,help='Related color contrast app HTML')
    parser.add_argument('--root',type=Path,default=Path(r'E:\LocalAI'))
    parser.add_argument('--modes',nargs='+',choices=('fresh','reference'),default=['fresh','reference'])
    parser.add_argument('--tasks',nargs='+',choices=TASKS,default=list(TASKS))
    parser.add_argument('--repair',action='store_true',help='Run the normal browser verification and repair loop')
    parser.add_argument('--integration',action='store_true',help='Exercise JARVIS in a new isolated workspace')
    parser.add_argument('--patch-reference',action='store_true',help='Adapt the reference with exact edits')
    args=parser.parse_args()
    reference=args.reference.read_text(encoding='utf8')
    if not 100<=len(reference)<=12000: parser.error('Reference must be 100–12000 characters')
    for entry in TASKS.values(): check_plan(entry['cases'])
    root=args.root.resolve()
    stamp=time.strftime('%Y%m%d-%H%M%S')+'-'+secrets.token_hex(3)
    out=root/'jarvis-state'/('app-reuse-probe-'+stamp);out.mkdir(parents=True,exist_ok=False)
    settings={'--ctx-size':'16384',**tuning('auto')['settings']}
    (out/'settings.json').write_text(json.dumps({'settings':settings,'reference':str(args.reference),
        'reference_sha256':hashlib.sha256(reference.encode()).hexdigest(),'tasks':TASKS},indent=2),encoding='utf8')
    print('Logs:',out,flush=True)
    if args.integration:
        integration(root,reference,out,settings)
        return
    with (out/'results.jsonl').open('x',encoding='utf8',buffering=1) as log:
        for mode in args.modes:
            runtime.wait_cool(60,180)
            with probe_server(root,settings,'baseline',None,out/(mode+'-server.log')) as api:
                for name in args.tasks:
                    entry=TASKS[name]
                    runtime.wait_cool(60,180)
                    started=time.monotonic()
                    if mode=='reference' and args.patch_reference:
                        try:
                            text,stats=adapt_reference(api,reference,entry['task'],entry['cases'])
                            row={'generation_wall_seconds':stats['wall_seconds'],
                                 'timings':stats['timings'],'edits':stats['edits']}
                        except ValueError as exc:
                            row={'mode':mode,'task':name,'patch_error':str(exc),
                                 'total_wall_seconds':round(time.monotonic()-started,3)}
                            log.write(json.dumps(row)+'\n')
                            print(mode,name,'patch failed:',exc,flush=True)
                            continue
                    else:
                        text,row=build(api,entry['task'],reference if mode=='reference' else None,entry['cases'])
                    match=re.search(r'(?is)(?:<!doctype\s+html[^>]*>\s*)?<html\b.*?</html\s*>',text)
                    html=match.group(0) if match else ''
                    (out/(mode+'-'+name+'.txt')).write_text(text,encoding='utf8')
                    if html and args.repair:
                        events=[]
                        def emit(kind,data):
                            events.append({'kind':kind,'data':data})
                        repaired=verify_and_repair(CoolingAPI(api),html,entry['task'],entry['cases'],emit,
                                                   max_model_repairs=0 if args.patch_reference else 2)
                        final=repaired.pop('html')
                        (out/(mode+'-'+name+'-final.html')).write_text(final,encoding='utf8')
                        (out/(mode+'-'+name+'-events.json')).write_text(json.dumps(events,indent=2),encoding='utf8')
                        report={'cases':[{'passed':True}]*repaired.get('passed',0),
                                'error':repaired.get('error'),'repairs':repaired['repairs']}
                    else:
                        report=run_checks(html,entry['cases']) if html else {'error':'Incomplete HTML'}
                    (out/(mode+'-'+name+'-checks.json')).write_text(
                        json.dumps(report,indent=2),encoding='utf8')
                    passed=sum(bool(c.get('passed')) for c in report.get('cases',[]))
                    row.update(mode=mode,task=name,complete=bool(html),passed=passed,
                               cases=len(entry['cases']),browser_error=report.get('error'),
                               repairs=report.get('repairs',0),
                               total_wall_seconds=round(time.monotonic()-started,3))
                    log.write(json.dumps(row)+'\n')
                    print(mode,name,'decode',row['timings'].get('predicted_per_second'),
                          'checks',str(passed)+'/'+str(len(entry['cases'])),
                          'total',row['total_wall_seconds'],flush=True)


if __name__=='__main__': main()
