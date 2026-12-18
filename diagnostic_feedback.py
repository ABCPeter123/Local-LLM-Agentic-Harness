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
    if collect:
        # Keep the counterexample valid JSON when the full collection is large.
        def encode(value):return json.dumps(value,ensure_ascii=False,separators=(',',':'))
        if len(encode(detail))>1378 and detail.get('failures'):
            kept=[]
            for failure in detail['failures']:
                row={k:v for k,v in failure.items() if k!='context'}
                row={k:(v[:180] if isinstance(v,str) else v) for k,v in row.items()}
                if isinstance(row.get('last_call'),dict):
                    row['last_call']={k:(v[:180] if isinstance(v,str) else v) for k,v in row['last_call'].items()}
                if isinstance(row.get('candidate_frame'),dict):
                    frame=row['candidate_frame']
                    row['candidate_frame']={k:(v[:160] if isinstance(v,str) else v)
                                            for k,v in frame.items() if k!='arguments'}
                    if frame.get('arguments'):
                        row['candidate_frame']['arguments']={k:v[:90] for k,v in list(frame['arguments'].items())[:4]}
                if len(encode({'failures':kept+[row]}))>1378:break
                kept.append(row)
            if kept:detail={'failures':kept}
        payload=encode(detail)
        if len(payload)<=1378:return 'Diagnostic rerun: '+payload
    return clip('Diagnostic rerun: '+json.dumps(detail,ensure_ascii=False),1400)
