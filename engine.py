"""Start the existing winning engine; never install or download anything."""
import contextlib, os, secrets, socket, subprocess, time
from pathlib import Path
import unified_local_ai as u
from jarvis_acceleration import tuning, disk_options, slot_options, SlotCache, stage_model
ROOT=Path(r'E:\LocalAI')
EXE=Path('runtimes/pascalforge-v013-b13171/llama-server.exe')
MODEL=Path('models/tournament/unsloth--Qwen3.5-4B-MTP-GGUF/Qwen3.5-4B-Q4_0.gguf')
VISION_MODEL=Path('models/ollama/blobs/sha256-a9d0a3e1d8c91732a3812becd31f8d4a8ff57414903f226306069f0437e2ac50')
VISION_PROJECTOR=Path('models/ollama/blobs/sha256-e56a899b1540860385465756dd308c84417410b94dbc1c380adffd20a921ca60')
BASE=dict(u.BASE)

def thermal_mode():
    mode=os.environ.get('LOCALAI_THERMAL_MODE','guarded').strip().lower()
    if mode not in ('guarded','manual'):
        raise ValueError('LOCALAI_THERMAL_MODE must be guarded or manual')
    return mode


def ensure_port(port):
    with socket.socket() as s:
        try: s.bind(('127.0.0.1',port))
        except OSError as e: raise RuntimeError(f'Port {port} is occupied; close other servers first') from e


def available_port(first, attempts=20):
    """Find a local port without disturbing the process using the preferred one."""
    for port in range(first,min(65536,first+attempts)):
        try:
            with socket.socket() as sock:sock.bind(('127.0.0.1',port))
            return port
        except OSError:continue
    raise RuntimeError(f'No free local port near {first}')


def vision_gpu_layers(max_layers):
    """Leave room for the display and vision context on a shared GPU."""
    try:
        result=subprocess.run(['nvidia-smi','--query-gpu=name,memory.free','--format=csv,noheader,nounits'],
                            capture_output=True,text=True,timeout=8,check=True)
        row=next(line.rsplit(',',1) for line in result.stdout.splitlines() if '1050 ti' in line.lower())
        free=int(row[1].strip())
        return min(max_layers,max(0,(free-450)//100))
    except (OSError,ValueError,StopIteration,subprocess.SubprocessError):return 0

def validate_model(root,model):
    p=Path(model).resolve(strict=True);root=Path(root).resolve(strict=True)
    if not p.is_relative_to(root) or not p.is_file() or p.suffix.lower()!='.gguf':raise ValueError('Fallback must be an existing GGUF under LocalAI root')
    with p.open('rb') as f:
        if f.read(4)!=b'GGUF':raise ValueError('Invalid GGUF signature')
    return p

def command(root,port,helptext,depth=2,config=None,model=None,layers=99,staged_model=None,*,prompt_lookup=False):
    exe=root/EXE; model=validate_model(root,model) if model is not None else root/MODEL
    if staged_model is not None: model=Path(staged_model)
    if not exe.is_file() or not model.is_file(): raise RuntimeError('Winning runtime or model is missing: '+str(exe)+' / '+str(model))
    params={**BASE,**(config or {})}
    flags=u.spec_flags(helptext,'mtp',depth) if depth else u.spec_flags(helptext,'none',0)
    if flags is None: raise RuntimeError('This build lacks requested MTP support')
    if prompt_lookup:
        lookup=u.spec_flags(helptext,'ngram-mod',0)
        if lookup is None: raise RuntimeError('This build lacks ngram-mod prompt lookup')
        if depth:flags[1]+=','+lookup[1]
        else:flags=lookup
    device=u.device_for(exe,'CUDA') if layers else 'none'
    cmd=[str(exe),'-m',str(model),'--device',device,'--fit','off','--gpu-layers',str(layers),'--parallel','1','--jinja','--host','127.0.0.1','--port',str(port),'--alias','local-agent']
    for k,v in params.items():
        if k not in helptext: raise RuntimeError('Unsupported flag: '+k)
        cmd.extend([k,str(v)])
    return cmd+flags

class ThermalStop(RuntimeError):
    """A measured over-temperature event, eligible for bounded recovery."""


class ContextMemoryError(RuntimeError):
    """The runtime could not allocate memory during startup."""


def memory_failure(log_tail):
    return any(text in log_tail.lower() for text in (
        'out of memory', 'cuda_error_out_of_memory', 'cuda error 2',
        'failed to allocate', 'unable to allocate', 'allocation failed',
        'not enough memory', 'cudamalloc failed'))


@contextlib.contextmanager
def context_server(root, port=8081, *, context_size='auto', factory=None, **options):
    """Try a larger context and retry once on a verified allocation failure."""
    sizes = (16384, 8192) if context_size == 'auto' else (int(context_size),)
    if options.get('vision'):
        sizes=tuple(dict.fromkeys((*(max(4096,n) for n in sizes),
                                  *(max(4096,min(8192,n//2)) for n in sizes if n>4096))))
    with contextlib.ExitStack() as stack:
        layers=[options.get('layers',99)]
        if options.get('vision'):
            initial=vision_gpu_layers(layers[0])
            layers=list(dict.fromkeys((initial,initial//2,0)))
            print(f'Freefall Qwen will try {initial} GPU layers.',flush=True)
        for size in sizes:
            settings = {**(options.get('config') or {}), '--ctx-size': str(size)}
            for count in layers:
                try:
                    layer_options={'layers':count} if options.get('vision') else {}
                    api = stack.enter_context((factory or server)(root, port, **{**options, **layer_options,'config':settings}))
                except ContextMemoryError:
                    if count!=layers[-1]:
                        print('GPU allocation failed. Retrying with fewer layers.',flush=True)
                        continue
                    if size!=sizes[-1]:
                        print('Context allocation failed. Retrying with '+str(sizes[-1])+' tokens.',flush=True)
                        continue
                    raise
                yield api
                return


def check_guard(guard):
    if guard.reason.startswith('Temperature reached '): raise ThermalStop(guard.reason)
    if guard.reason: raise RuntimeError(guard.reason)


@contextlib.contextmanager
def server(root,port=8081,limit=85,model=None,layers=99,depth=2,config=None,cooldown_limit=300,
           performance=None,ssd_cache_dir=None,stage=False,thermal=None,prompt_lookup=False,vision=False):
    root=Path(root).resolve(); ensure_port(port)
    exe=root/EXE
    helptext=u.inspect(exe,'--help')
    if '--api-key' not in helptext: raise RuntimeError('Authenticated server support required')
    mode=thermal or thermal_mode()
    if mode not in ('manual','guarded'):raise ValueError('Invalid thermal mode')
    manual=mode=='manual'
    if manual:
        print('Manual thermal mode: application temperature cutoff and cooldown disabled; native GPU protection unchanged.',flush=True)
    else:
        u.wait_cool(75,cooldown_limit)
    if not vision:
        idle=u.gpu()['vram_mib']
        if idle is None or idle>1200:
            raise RuntimeError('GPU memory telemetry missing or other model servers are active')
    profile=tuning(performance) if performance else None
    cache=Path(ssd_cache_dir).resolve() if ssd_cache_dir else root/'jarvis-cache'
    settings={**(profile['settings'] if profile else {}),**(config or {})}
    if vision:settings['--cache-ram']='256'
    source=validate_model(root,model) if model is not None else root/MODEL
    if vision:
        if model is not None or stage or depth or prompt_lookup:
            raise ValueError('Freefall vision requires the bundled Qwen profile without staging or speculative decoding')
        source=root/VISION_MODEL
        projector=root/VISION_PROJECTOR
        for path in (source,projector):
            if not path.is_file():raise RuntimeError('Missing Freefall vision asset: '+str(path))
            with path.open('rb') as f:
                if f.read(4)!=b'GGUF':raise RuntimeError('Invalid Freefall vision asset: '+str(path))
    staged=None;storage={'enabled':False,'reason':'performance profile disabled'}
    if stage:
        try:staged=stage_model(source,cache)
        except (OSError,ValueError) as exc:print('Model staging skipped:',exc,flush=True)
    if profile and performance!='baseline':
        extra,storage=disk_options(helptext,cache,source,performance)
    else:extra=[]
    slot_path=None
    if profile and performance!='baseline' and not storage['enabled']:
        slot_settings={**BASE,**settings}
        if prompt_lookup:slot_settings['prompt_lookup']='ngram-mod'
        slot_flags,slot_path=slot_options(helptext,cache,staged or source,performance,
                                         slot_settings,exe,layers,depth)
        if slot_path:
            extra+=slot_flags
            storage.update(enabled=True,kind='slot',path=str(slot_path),
                           reason='Single slot saved to disk after tasks',state='ready')
    key=secrets.token_hex(24)
    cmd=command(root,port,helptext,depth=depth,model=model,layers=layers,config=settings,
                staged_model=source if vision else staged,prompt_lookup=prompt_lookup)+extra+['--api-key',key]
    if vision:
        if '--mmproj' not in helptext or '--no-mmproj-offload' not in helptext:
            raise RuntimeError('This runtime does not support the Freefall vision projector')
        cmd+=['--mmproj',str(projector),'--no-mmproj-offload']
        if '--reasoning-budget' in helptext:cmd+=['--reasoning-budget','0']
    logs=Path(os.environ.get('JARVIS_DATA_DIR',str(root)))/'agent-logs'; logs.mkdir(parents=True,exist_ok=True)
    log_path=logs/(time.strftime('%Y%m%d-%H%M%S')+'-'+secrets.token_hex(3)+'-server.log')
    with log_path.open('w',encoding='utf8') as log:
        proc=subprocess.Popen(cmd,cwd=str(exe.parent),stdout=log,stderr=subprocess.STDOUT)
        try:
            with u.ThermalGuard(proc,None if manual else limit) as guard:
                api=u.API(port,key); api.thermal_guard=guard; api.manual_thermal=manual
                api.profile={'model':str(VISION_MODEL if vision else model or MODEL),'vision':vision,'runtime':str(EXE),'gpu_layers_requested':layers,
                             'mtp_depth':depth,'prompt_lookup':prompt_lookup,'settings':{**BASE,**settings},
                             'acceleration':profile,'disk_cache':storage,'cache_dir':str(cache),'model_staged':bool(staged)}
                try:
                    try:api.ready(proc)
                    except (OSError,RuntimeError) as exc:
                        log.flush()
                        try:tail=log_path.read_bytes()[-32768:].decode('utf8','replace')
                        except OSError:tail=''
                        if not guard.reason and memory_failure(tail):
                            raise ContextMemoryError('Runtime memory allocation failed. See '+str(log_path)) from exc
                        raise
                    if slot_path:
                        api.slot_cache=SlotCache(api,slot_path,storage)
                        storage['restored']=api.slot_cache.restore()
                    print('Fallback inference server ready.' if model else 'Winning inference server ready.',flush=True)
                    from jarvis_inference import SharedModelAPI
                    yield SharedModelAPI(api)
                except Exception:
                    check_guard(guard)
                    raise
                check_guard(guard)
        finally:
            slots=getattr(locals().get('api'),'slot_cache',None)
            if slots:slots.close()
            if proc.poll() is None:
                proc.terminate()
                try: proc.wait(timeout=15)
                except subprocess.TimeoutExpired: proc.kill(); proc.wait()

