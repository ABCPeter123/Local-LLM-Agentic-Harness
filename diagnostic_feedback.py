"""Optional diagnostic rerun for failed assessment checks. Not a sandbox."""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

from agent import clip
from diagnostic_driver import MARKER

DRIVER=Path(__file__).with_name('diagnostic_driver.py').resolve()


def diagnose(candidate,checks,timeout=5,collect=False):
    """Capture comparison values without changing the authoritative result."""
    with tempfile.TemporaryDirectory(prefix='localai-diagnostic-') as tmp:
        root=Path(tmp)
        (root/'candidate.py').write_bytes(candidate)
        (root/'checks.py').write_text(checks,encoding='utf8')
        with tempfile.TemporaryFile() as output:
            try:
                process=subprocess.run([sys.executable,'-I','-B','-X','utf8',str(DRIVER)]+(['--collect'] if collect else []),
                    cwd=root,stdout=output,stderr=subprocess.STDOUT,timeout=timeout,shell=False)
            except (OSError,subprocess.TimeoutExpired):
                return {}
            if process.returncode:return {}
            output.seek(0,2);output.seek(max(0,output.tell()-12000))
            lines=output.read().decode('utf8','replace').splitlines()
    for line in reversed(lines):
        if line.startswith(MARKER):
            try:
                value=json.loads(line[len(MARKER):])
                return value if isinstance(value,dict) else {}
            except ValueError:return {}
    return {}


def feedback_for(candidate,checks,result,timeout=5,collect=False):
    if result.get('status')=='passed':return ''
    fallback=result.get('diagnostic','') or result.get('status','failed')
    if result.get('status')!='failed':return clip(fallback,1400)
    detail=diagnose(candidate,checks,timeout,collect)
    if not detail or not ('exception' in detail or detail.get('failures')):return clip(fallback,1400)
    return clip('Diagnostic rerun: '+json.dumps(detail,ensure_ascii=False),1400)
