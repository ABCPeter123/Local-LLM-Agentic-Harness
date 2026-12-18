"""Isolated tool runtime, compatible with native Windows Python and MSYS Python."""
import os
from pathlib import Path
import subprocess
import sys


def tool_python():
    root=os.environ.get('JARVIS_TOOLS_ROOT')
    if root:
        folder=Path(root)/'venv'
    elif os.name=='nt':
        folder=Path(r'E:\LocalAI\jarvis-tools')/'venv'
    else:
        folder=Path.home()/'.jarvis-local'/'tools-venv'
    return folder/('Scripts/python.exe' if os.name=='nt' else 'bin/python')


def ensure_runtime():
    exe=tool_python()
    if exe.is_file():return exe
    if os.name=='nt':
        from install_jarvis_voice import find_python
        python=find_python()
        if not python:
            raise RuntimeError('Install 64-bit CPython 3.11 or 3.12, then rerun the installer.')
    else:python=sys.executable
    exe.parent.parent.parent.mkdir(parents=True,exist_ok=True)
    subprocess.run([str(python),'-m','venv',str(exe.parent.parent)],check=True)
    if not exe.is_file():raise RuntimeError('Tool environment was not created.')
    return exe


def install(packages):
    exe=ensure_runtime()
    subprocess.run([str(exe),'-m','pip','install',*packages],check=True)
