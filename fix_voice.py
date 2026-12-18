"""Check the local voice setup without editing source files."""
import subprocess
import sys
from pathlib import Path

if __name__=='__main__':
    raise SystemExit(subprocess.call([sys.executable,str(Path(__file__).with_name('jarvis.py')),
                                      '--check-voice']))
