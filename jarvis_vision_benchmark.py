"""Measure local Qwen screen prefill and compare short text tasks with K2.

Uses generated images only. No desktop input or screen capture is performed.
Close JARVIS first so the benchmark can use the GPU exclusively.
"""
import argparse
import base64
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time

from PIL import Image, ImageDraw, ImageFont

import engine


def test_image(edge):
    image=Image.new('RGB',(1280,720),'#f4f5f6')
    draw=ImageDraw.Draw(image)
    draw.rectangle((80,100,380,400),fill='#d52332')
    draw.ellipse((610,110,900,400),fill='#265dd8')
    font=ImageFont.truetype(r'C:\Windows\Fonts\arial.ttf',32)
    draw.text((80,450),'Invoice total: 42 dollars',fill='#151515',font=font)
    image=image.resize((edge,round(720*edge/1280)),Image.Resampling.LANCZOS)
    data=io.BytesIO()
    image.save(data,'JPEG',quality=85)
    return 'data:image/jpeg;base64,'+base64.b64encode(data.getvalue()).decode()


TEXT_CASES=[
    ('arithmetic','Return only JSON with key "answer". What is 17 * 23?',{'answer':391}),
    ('sorting','Return only JSON with key "items". Sort [9, 2, 5] ascending.',{'items':[2,5,9]}),
    ('logic','Return only JSON with key "answer". All A are B, and no B are C. '
     'Can an A be C? Use a boolean.',{'answer':False}),
    ('code','Return only JSON with key "result". What does Python sum([2, 4, 7]) return?',{'result':13}),
]


def sample(api,messages,tokens=96):
    start=time.perf_counter()
    result=api.chat(messages,tokens=tokens,cache=False)
    timings=result['timings']
    return {'seconds':round(time.perf_counter()-start,3),
            'prompt_tokens':timings.get('prompt_n'),
            'prefill_ms':timings.get('prompt_ms'),
            'decode_tps':timings.get('predicted_per_second'),
            'text':(result['message'].get('content') or '').strip()}


def worker_smoke(api,out):
    """Run the real Freefall worker on a generated screen with input disabled."""
    env=os.environ.copy()
    env['JARVIS_FREEFALL_STATE']=str(out/'worker-state')
    env.pop('JARVIS_FREEFALL_CHECKOUT',None)
    events=[]
    started=time.perf_counter()
    script=Path(__file__).with_name('test_jarvis_freefall_upstream.py')
    with (out/'worker-stderr.log').open('w',encoding='utf8') as errors:
        proc=subprocess.Popen([sys.executable,'-B','-u',str(script),'--worker'],stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,stderr=errors,text=True,encoding='utf8',env=env)
        def read():
            for line in proc.stdout:
                try:events.append(json.loads(line))
                except ValueError:pass
        reader=threading.Thread(target=read,daemon=True);reader.start()
        try:
            request={'port':api.port,'api_key':api.key,'live':False,'max_edge':768,
                'text':'What color is the rectangle? Answer in one short sentence.','history':[]}
            proc.stdin.write(json.dumps(request)+'\n');proc.stdin.flush()
            try:proc.wait(timeout=150)
            except subprocess.TimeoutExpired:
                proc.stdin.write('{"kind":"cancel"}\n');proc.stdin.flush()
                try:proc.wait(timeout=3)
                except subprocess.TimeoutExpired:proc.terminate();proc.wait(timeout=10)
            reader.join(timeout=3)
        finally:
            if proc.poll() is None:proc.kill();proc.wait()
            proc.stdin.close();proc.stdout.close()
    # No prompt, API key, or screenshot is written to the report.
    return {'seconds':round(time.perf_counter()-started,3),'exit_code':proc.returncode,
        'correct':any(e.get('kind') in ('reply','summary') and 'red' in str(e.get('text','')).lower()
                      for e in events),
        'events':[e for e in events if e.get('kind') in ('status','error','outcome','finished','reply','summary')]}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True,help='New directory outside this repository')
    parser.add_argument('--edges',type=int,nargs='+',default=[512,768,1280])
    parser.add_argument('--compare-k2',action='store_true')
    parser.add_argument('--worker-only',action='store_true',help='Run the real worker against a synthetic screen')
    args=parser.parse_args()
    if any(not 512<=edge<=1280 for edge in args.edges):parser.error('Edges must be 512–1280')
    out=args.output.resolve()
    if out.is_relative_to(Path(__file__).resolve().parent):parser.error('Use an output directory outside the repository')
    out.mkdir(parents=True,exist_ok=False)
    previous=os.environ.get('JARVIS_DATA_DIR')
    os.environ['JARVIS_DATA_DIR']=str(out)
    report={'images':[],'text':{}}
    def save():
        (out/'summary.json').write_text(json.dumps(report,indent=2),encoding='utf8')
    try:
        models=[('qwen',{})]
        if args.compare_k2:
            model=engine.ROOT/'models/experiments/IFM--K2-Horizon-3.7B-GGUF/K2-Horizon-4B-Q4_K_M.gguf'
            models.append(('k2',{'model':model,'depth':0}))
        for label,options in models:
            print('Starting '+label,flush=True)
            with engine.server(engine.ROOT,config={'--ctx-size':'16384'},layers=99,
                    performance='auto',ssd_cache_dir=out/'cache'/label,thermal='manual',
                    prompt_lookup=True,vision=label=='qwen',**options) as api:
                if label=='qwen':
                    if args.worker_only:
                        report['worker']=worker_smoke(api,out);save()
                        print('Worker '+json.dumps(report['worker']),flush=True)
                        continue
                    for edge in args.edges:
                        messages=[{'role':'user','content':[
                            {'type':'image_url','image_url':{'url':test_image(edge)}},
                            {'type':'text','text':'What color is the square? Answer with one color.'}]}]
                        row=sample(api,messages,32)
                        row.update(edge=edge,correct='red' in row['text'].lower())
                        report['images'].append(row);save()
                        print('Image '+json.dumps(row),flush=True)
                report['text'][label]=[]
                for name,prompt,expected in TEXT_CASES:
                    row=sample(api,[{'role':'user','content':prompt}])
                    try:correct=json.loads(row['text'])==expected
                    except (ValueError,TypeError):correct=False
                    row.update(case=name,correct=correct)
                    report['text'][label].append(row);save()
                    print(label+' '+json.dumps(row),flush=True)
        print('Results: '+str(out/'summary.json'),flush=True)
    finally:
        if previous is None:os.environ.pop('JARVIS_DATA_DIR',None)
        else:os.environ['JARVIS_DATA_DIR']=previous
        save()


if __name__=='__main__':main()
