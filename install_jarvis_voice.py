"""Install isolated Windows speech dependencies and download pinned local models."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys

CHECK=("import sys,sysconfig,platform,struct;"
       "assert sys.platform=='win32' and sys.version_info[:2] in ((3,11),(3,12)) "
       "and platform.python_compiler().startswith('MSC') and struct.calcsize('P')==8 "
       "and sysconfig.get_platform()=='win-amd64';print(sys.executable)")


def find_python():
    candidates=[[sys.executable],['py','-3.11'],['py','-3.12']]
    local=os.environ.get('LOCALAPPDATA')
    if local:
        candidates += [[str(Path(local)/'Programs'/'Python'/v/'python.exe')] for v in ('Python311','Python312')]
    for cmd in candidates:
        try:
            r=subprocess.run([*cmd,'-c',CHECK],capture_output=True,text=True,timeout=10)
            if r.returncode==0:return r.stdout.strip().splitlines()[-1]
        except (OSError,subprocess.TimeoutExpired,IndexError):pass
    return None


def run(args):
    subprocess.run([str(x) for x in args],check=True)


def main():
    p=argparse.ArgumentParser();p.add_argument('--root',type=Path,required=True);a=p.parse_args()
    if os.name!='nt':p.error('The voice installer currently supports Windows x64')
    python=find_python()
    if not python:
        winget=shutil.which('winget')
        if not winget:raise RuntimeError('Install 64-bit CPython 3.11 from python.org, then rerun this installer.')
        print('Installing user-scoped Python 3.11 with winget.',flush=True)
        run([winget,'install','--id','Python.Python.3.11','--exact','--scope','user',
             '--accept-package-agreements','--accept-source-agreements'])
        python=find_python()
        if not python:raise RuntimeError('Python was installed but is not visible. Restart PowerShell and rerun.')
    assets=a.root.resolve()/'jarvis-voice';assets.mkdir(parents=True,exist_ok=True)
    venv=assets/'venv';exe=venv/'Scripts'/'python.exe'
    if not exe.is_file():run([python,'-m','venv',venv])
    run([exe,'-m','pip','install','--only-binary=:all:','faster-whisper==1.2.1',
         'piper-tts==1.9.2','sounddevice==0.5.6'])
    from jarvis_voice_assets import installed
    if not installed(assets):
        run([exe,str(Path(__file__).with_name('jarvis_voice_assets.py')),'--assets',assets])
    # Vosk has a pure Python dependency distributed as source.
    run([exe,'-m','pip','install','kokoro-onnx==0.6.1','vosk==0.3.45'])
    run([exe,str(Path(__file__).with_name('jarvis_voice_v2.py')),'--assets',assets])
    print('Voice installation complete.',flush=True)


if __name__=='__main__':
    try:main()
    except (OSError,RuntimeError,subprocess.CalledProcessError) as exc:
        print('Voice installation failed:',exc,file=sys.stderr);raise SystemExit(2)
