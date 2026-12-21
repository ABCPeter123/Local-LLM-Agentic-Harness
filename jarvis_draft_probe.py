"""Compare the installed MTP setup with a local external draft model."""
import argparse
import hashlib
import json
from pathlib import Path
import secrets
import time

from jarvis_acceleration import tuning
from jarvis_lookup_tuning_probe import WORKLOADS, run_sample
from jarvis_ssd_lookup_probe import probe_server
import unified_local_ai as runtime


PINNED_SHA256='bd258782e35f7f458f8aced1adc053e6e92e89bc735ba3be89d38a06121dc517'


def sha256(path):
    h=hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda:f.read(1024*1024),b''):h.update(block)
    return h.hexdigest()


def main():
    p=argparse.ArgumentParser()
    p.add_argument('--root',type=Path,default=Path(r'E:\LocalAI'))
    p.add_argument('--draft',type=Path)
    p.add_argument('--modes',nargs='+',choices=('baseline','gpu','cpu'),default=['baseline','gpu','cpu'])
    p.add_argument('--depth',type=int,default=4,choices=(2,4,6,8))
    args=p.parse_args()
    root=args.root.resolve()
    draft=(args.draft or root/'models'/'speculative-draft'/'Qwen3.5-0.8B-Q4_K_M.gguf').resolve(strict=True)
    fingerprint=sha256(draft)
    if args.draft is None and fingerprint!=PINNED_SHA256:
        raise RuntimeError('The default draft model failed its SHA-256 check')
    stamp=time.strftime('%Y%m%d-%H%M%S')+'-'+secrets.token_hex(3)
    out=root/'jarvis-state'/('draft-probe-'+stamp);out.mkdir(parents=True,exist_ok=False)
    settings={'--ctx-size':'8192',**tuning('auto')['settings']}
    (out/'settings.json').write_text(json.dumps({'settings':settings,'draft':str(draft),
        'sha256':fingerprint,'depth':args.depth,'modes':args.modes},indent=2),encoding='utf8')
    print('Logs:',out,flush=True)
    with (out/'results.jsonl').open('x',encoding='utf8',buffering=1) as log:
        for mode in args.modes:
            config=None if mode=='baseline' else {
                'model':draft,'depth':args.depth,'layers':99 if mode=='gpu' else 0}
            try:
                runtime.wait_cool(60,180)
                with probe_server(root,settings,'baseline',None,out/(mode+'-server.log'),draft=config) as api:
                    for name in ('web_app','python','explanation'):
                        runtime.wait_cool(60,180)
                        row={'mode':mode,'workload':name,**run_sample(
                            api,name,WORKLOADS[name],384,out/(mode+'-'+name+'.txt'))}
                        log.write(json.dumps(row)+'\n')
                        print(mode,name,'decode',row['timings'].get('predicted_per_second'),
                              'wall',row['wall_seconds'],flush=True)
            except (OSError,ValueError,RuntimeError) as exc:
                log.write(json.dumps({'mode':mode,'error':str(exc)})+'\n')
                print(mode,'stopped:',exc,flush=True)


if __name__=='__main__':
    main()
