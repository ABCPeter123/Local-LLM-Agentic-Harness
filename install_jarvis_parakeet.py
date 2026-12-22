"""Install the pinned local Parakeet runtime and model without changing upstream."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request

from jarvis_parakeet import FILES, REPOSITORY, REVISION, VERSION, asset_signature, assets_ready, home, model_dir, packages


def digest(path):
    h=hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda:f.read(1024*1024),b''):h.update(block)
    return h.hexdigest()


def install_runtime(root):
    target=packages(root)
    probe="import sys; sys.path.insert(0,sys.argv[1]); import numpy,sherpa_onnx; assert hasattr(sherpa_onnx.OfflineRecognizer,'from_transducer')"
    def valid(path):
        if not path.is_dir():return False
        return subprocess.run([sys.executable,'-B','-c',probe,str(path)],
                              stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL).returncode==0
    if valid(target):return
    if target.exists():
        raise RuntimeError('Parakeet runtime is incomplete. Move this folder aside and retry: '+str(target))
    print('Installing the local Parakeet runtime.',flush=True)
    with tempfile.TemporaryDirectory(prefix='runtime-',dir=root) as temp:
        stage=Path(temp)/'packages'
        env=os.environ.copy()
        env.update(TEMP=temp,TMP=temp,TMPDIR=temp)
        subprocess.run([sys.executable,'-m','pip','install','--disable-pip-version-check',
                        '--no-cache-dir','--retries','2','--timeout','20','--only-binary=:all:','--no-deps',
                        '--no-compile','--target',str(stage),
                        'sherpa-onnx=='+VERSION,'sherpa-onnx-core=='+VERSION],check=True,env=env)
        if not valid(stage):raise RuntimeError('Parakeet runtime import failed after installation.')
        stage.rename(target)


def download(name,folder,source=None):
    size,sha=FILES[name]
    dest=folder/name
    if dest.is_file() and dest.stat().st_size==size and digest(dest)==sha:return
    part=folder/(name+'.part')
    if source:
        shutil.copyfile(Path(source)/name,part)
    else:
        url='https://huggingface.co/'+REPOSITORY+'/resolve/'+REVISION+'/'+name
        offset=part.stat().st_size if part.exists() else 0
        if offset>=size:offset=0
        headers={'User-Agent':'JARVIS-Parakeet-Installer/1.0'}
        if offset:headers['Range']='bytes='+str(offset)+'-'
        request=urllib.request.Request(url,headers=headers)
        print('Downloading '+name,flush=True)
        with urllib.request.urlopen(request,timeout=60) as response:
            resume=bool(offset and response.status==206)
            total=offset if resume else 0
            last=-1
            with part.open('ab' if resume else 'wb') as out:
                while True:
                    block=response.read(1024*1024)
                    if not block:break
                    out.write(block)
                    total+=len(block)
                    percent=min(100,total*100//size)
                    if percent//10!=last:
                        last=percent//10
                        print('  '+str(percent)+'%',flush=True)
    if part.stat().st_size!=size or digest(part)!=sha:
        part.unlink(missing_ok=True)
        raise RuntimeError('Checksum or size mismatch for '+name)
    os.replace(part,dest)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--home',type=Path,default=home())
    parser.add_argument('--model-source',type=Path,help='Copy the four pinned model files from a local folder')
    parser.add_argument('--check',action='store_true',help='Check installed files without downloading')
    args=parser.parse_args()
    root=args.home.resolve()
    if args.check:
        return 0 if assets_ready(root) and packages(root).is_dir() else 1
    root.mkdir(parents=True,exist_ok=True)
    install_runtime(root)
    if not assets_ready(root) or args.model_source:
        folder=model_dir(root)
        folder.mkdir(parents=True,exist_ok=True)
        for name in FILES:download(name,folder,args.model_source)
        signature=asset_signature(root)
        if signature is None:raise RuntimeError('Parakeet model files are incomplete.')
        marker=folder/'verified.json.part'
        marker.write_text(json.dumps(signature,sort_keys=True),encoding='utf8')
        os.replace(marker,folder/'verified.json')
    print('Local Parakeet is ready:',root,flush=True)
    return 0


if __name__=='__main__':
    try:raise SystemExit(main())
    except (OSError,RuntimeError,subprocess.CalledProcessError,urllib.error.URLError) as exc:
        print('Parakeet setup failed:',exc,file=sys.stderr)
        raise SystemExit(2)
