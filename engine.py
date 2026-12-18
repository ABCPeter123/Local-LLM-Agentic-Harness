"""Start the existing winning engine; never install or download anything."""
import contextlib, os, secrets, socket, subprocess, time
from pathlib import Path
import unified_local_ai as u
from jarvis_acceleration import tuning, disk_options, slot_options, SlotCache, stage_model
ROOT=Path(r'E:\LocalAI')
EXE=Path('runtimes/pascalforge-v013-b13171/llama-server.exe')
MODEL=Path('models/tournament/unsloth--Qwen3.5-4B-MTP-GGUF/Qwen3.5-4B-Q4_0.gguf')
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

def validate_model(root,model):
    p=Path(model).resolve(strict=True);root=Path(root).resolve(strict=True)
    if not p.is_relative_to(root) or not p.is_file() or p.suffix.lower()!='.gguf':raise ValueError('Fallback must be an existing GGUF under LocalAI root')
    with p.open('rb') as f:
        if f.read(4)!=b'GGUF':raise ValueError('Invalid GGUF signature')
    return p

def command(root,port,helptext,depth=2,config=None,model=None,layers=99,staged_model=None):
    exe=root/EXE; model=validate_model(root,model) if model is not None else root/MODEL
    if staged_model is not None: model=Path(staged_model)
    if not exe.is_file() or not model.is_file(): raise RuntimeError('Winning runtime or model is missing: '+str(exe)+' / '+str(model))
    params={**BASE,**(config or {})}
    flags=u.spec_flags(helptext,'mtp',depth) if depth else u.spec_flags(helptext,'none',0)
    if flags is None: raise RuntimeError('This build lacks requested MTP support')
    cmd=[str(exe),'-m',str(model),'--device',u.device_for(exe,'CUDA'),'--fit','off','--gpu-layers',str(layers),'--parallel','1','--jinja','--host','127.0.0.1','--port',str(port),'--alias','local-agent']
    for k,v in params.items():
        if k not in helptext: raise RuntimeError('Unsupported flag: '+k)
        cmd.extend([k,str(v)])
    return cmd+flags

class ThermalStop(RuntimeError):
    """A measured over-temperature event, eligible for bounded recovery."""


def check_guard(guard):
    if guard.reason.startswith('Temperature reached '): raise ThermalStop(guard.reason)
    if guard.reason: raise RuntimeError(guard.reason)


@contextlib.contextmanager
def server(root,port=8081,limit=85,model=None,layers=99,depth=2,config=None,cooldown_limit=300,
           performance=None,ssd_cache_dir=None,stage=False,thermal=None):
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
    idle=u.gpu()['vram_mib']
    if idle is None or idle>1200: raise RuntimeError('GPU memory telemetry missing or other model servers are active')
    profile=tuning(performance) if performance else None
    cache=Path(ssd_cache_dir).resolve() if ssd_cache_dir else root/'jarvis-cache'
    settings={**(profile['settings'] if profile else {}),**(config or {})}
    source=validate_model(root,model) if model is not None else root/MODEL
    staged=None;storage={'enabled':False,'reason':'performance profile disabled'}
    if stage:
        try:staged=stage_model(source,cache)
        except (OSError,ValueError) as exc:print('Model staging skipped:',exc,flush=True)
    if profile and performance!='baseline':
        extra,storage=disk_options(helptext,cache,source,performance)
    else:extra=[]
    slot_path=None
    if profile and performance!='baseline' and not storage['enabled']:
        slot_flags,slot_path=slot_options(helptext,cache,staged or source,performance,
                                         {**BASE,**settings},exe,layers,depth)
        if slot_path:
            extra+=slot_flags
            storage.update(enabled=True,kind='slot',path=str(slot_path),
                           reason='Single slot saved to disk after tasks',state='ready')
    key=secrets.token_hex(24)
    cmd=command(root,port,helptext,depth=depth,model=model,layers=layers,config=settings,
                staged_model=staged)+extra+['--api-key',key]
    logs=root/'agent-logs'; logs.mkdir(parents=True,exist_ok=True)
    with (logs/(time.strftime('%Y%m%d-%H%M%S')+'-'+secrets.token_hex(3)+'-server.log')).open('w',encoding='utf8') as log:
        proc=subprocess.Popen(cmd,cwd=str(exe.parent),stdout=log,stderr=subprocess.STDOUT)
        try:
            with u.ThermalGuard(proc,None if manual else limit) as guard:
                api=u.API(port,key); api.thermal_guard=guard; api.manual_thermal=manual
                api.profile={'model':str(model or MODEL),'runtime':str(EXE),'gpu_layers_requested':layers,
                             'mtp_depth':depth,'settings':{**BASE,**settings},
                             'acceleration':profile,'disk_cache':storage,'cache_dir':str(cache),'model_staged':bool(staged)}
                try:
                    api.ready(proc)
                    if slot_path:
                        api.slot_cache=SlotCache(api,slot_path,storage)
                        storage['restored']=api.slot_cache.restore()
                    print('Fallback inference server ready.' if model else 'Winning inference server ready.',flush=True)
                    yield api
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

