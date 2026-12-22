"""Discover usable local executables and run explicitly authorized commands."""
import functools
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


PROBE=("import sys,platform,importlib.util,json;"
       "print(json.dumps({'exe':sys.executable,'version':platform.python_version(),"
       "'compiler':platform.python_compiler(),'pip':importlib.util.find_spec('pip') is not None,"
       "'prefix':sys.prefix,'base_prefix':sys.base_prefix}))")


def probe(argv):
    try:
        r=subprocess.run([*argv,'-c',PROBE],capture_output=True,text=True,timeout=4,check=True)
        return json.loads(r.stdout.strip().splitlines()[-1])
    except (OSError,ValueError,IndexError,subprocess.SubprocessError):return None


@functools.lru_cache(maxsize=32)
def discover_python(workspace):
    root=Path(workspace);candidates=[]
    for env in ('.venv','venv'):
        for suffix in ('Scripts/python.exe','bin/python'):
            p=root/env/suffix
            if p.is_file():candidates.append([str(p)])
    candidates.append([sys.executable])
    if os.name=='nt':
        if shutil.which('py'):
            candidates.extend([['py','-3.11'],['py','-3.12'],['py','-3.13']])
        local=os.environ.get('LOCALAPPDATA')
        if local:
            for version in ('Python311','Python312','Python313','Python314'):
                p=Path(local)/'Programs'/'Python'/version/'python.exe'
                if p.is_file():candidates.append([str(p)])
    rows=[];seen=set()
    for candidate in candidates:
        info=probe(candidate)
        if info and info['exe'].casefold() not in seen:
            seen.add(info['exe'].casefold());rows.append(info)
    # Prefer an existing project venv, then a pip-capable interpreter.
    local=[r for r in rows if Path(r['exe']).is_relative_to(root)]
    usable=[r for r in rows if r['pip'] and (os.name!='nt' or 'MSC' in r['compiler'])]
    choice=next((r for r in local if r['pip']),None) or next(iter(usable),None)
    return rows,choice


def inventory(workspace):
    rows,choice=discover_python(str(Path(workspace).resolve()))
    return {'host_python':sys.executable,'host_version':sys.version.split()[0],
            'interpreters':rows,'recommended_python':choice['exe'] if choice else None,
            'powershell':shutil.which('pwsh') or shutil.which('powershell.exe'),
            'git':shutil.which('git'),'node':shutil.which('node'),
            'pip':shutil.which('pip')}


def resolve_argv(argv,cwd):
    name=argv[0].lower()
    if name not in ('python','python.exe','python3','python3.exe','pip','pip.exe','pip3','pip3.exe'):
        return list(argv)
    _,choice=discover_python(str(Path(cwd).resolve()))
    if not choice:
        raise ValueError('No pip-capable supported Python found for this workspace. Check runtime_inventory or create a project venv with your installed CPython.')
    if name.startswith('pip'):return [choice['exe'],'-m','pip',*argv[1:]]
    return [choice['exe'],*argv[1:]]


def run(argv,cwd,seconds,python_dir=None,cancel=None):
    with tempfile.TemporaryFile() as output:
        try:
            env=os.environ.copy()
            if python_dir:
                env['PATH']=os.pathsep.join((str(python_dir),str(Path(python_dir)/'Scripts'),env.get('PATH','')))
            from jarvis_cancel import run_cancellable
            p=run_cancellable(argv,cancel=cancel,cwd=cwd,stdout=output,stderr=subprocess.STDOUT,
                             timeout=seconds,shell=False,env=env,
                             creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
            code=p.returncode
        except subprocess.TimeoutExpired:code='timeout'
        except InterruptedError:code='cancelled'
        except OSError as exc:code='launch_error';output.write(str(exc).encode('utf8'))
        output.seek(0,2);output.seek(max(0,output.tell()-6500))
        text=output.read().decode('utf8','replace')
    return code,text


def failure_hint(output):
    if "Figure.add_trace() got an unexpected keyword argument 'column'" in output:
        return ('Plotly add_trace uses col, not column. For subplots, create the figure with '
                'make_subplots and pass the matching 1-based row and col.')
    if 'The (row, col) pair sent is out of range' in output:
        return ('Check the Plotly subplot grid with fig.print_grid(). Use a 1-based row and col '
                'that exist in the make_subplots grid.')
    if 'externally-managed-environment' in output or 'PEP 668' in output:
        return 'This Python is externally managed. Use a project virtual environment with a pip-capable CPython.'
    if 'No module named pip' in output or "No module named 'pip'" in output:
        return 'This interpreter has no pip. Use runtime_inventory to select a pip-capable Python.'
    if 'ImportError: cannot import name' in output:
        return 'The imported name does not exist. Read the defining module and use its real exports.'
    if 'ModuleNotFoundError' in output:
        return 'A dependency is missing in this interpreter. Check runtime_inventory and the project environment.'
    return ''
