"""Offline assessment of manually reviewed standalone Python solutions.
No model loading, automatic repair, training or changes to project source.
"""
import argparse
import hashlib
import json
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from coding_curriculum import EVAL


MAX_SOURCE = 100_000
LABEL = re.compile(r'[A-Za-z0-9][A-Za-z0-9_-]{0,59}\Z')
MARKER = 'ASSESSMENT_CHECKS_COMPLETED'
DRIVER = '''import runpy, sys
from pathlib import Path
namespace = runpy.run_path("candidate.py", run_name="candidate")
checks = Path("checks.py").read_text(encoding="utf-8")
exec(compile(checks, "checks.py", "exec"), namespace)
print("ASSESSMENT_CHECKS_COMPLETED", flush=True)
'''


def sha(data):
    return hashlib.sha256(data).hexdigest()


def suite_id():
    # Pin the questions, starter source and checks, not the reference answers.
    payload = [(key, prompt(task, old), checks) for key, task, old, _, checks in EVAL]
    return sha(json.dumps(payload, ensure_ascii=False, separators=(',', ':')).encode('utf8'))


def prompt(task, old):
    return (task + '\n\nReturn the complete corrected Python source. '
            'Use the standard library only. Preserve the specified function signature.\n\n'
            'Original source:\n' + old)


def manifest():
    return {'schema': 1, 'suite_sha256': suite_id(), 'tasks': [
        {'id': key, 'prompt_sha256': sha(prompt(task, old).encode('utf8'))}
        for key, task, old, _, _ in EVAL]}


def write_json(path, obj):
    # Exclusive creation: never overwrite earlier assessment evidence.
    with path.open('x', encoding='utf8', newline='\n') as f:
        json.dump(obj, f, indent=2, ensure_ascii=False)
        f.write('\n')


def prepare(directory):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=False)
    (directory / 'prompts').mkdir()
    (directory / 'answers').mkdir()
    for key, task, old, _, _ in EVAL:
        (directory / 'prompts' / (key + '.txt')).write_bytes(prompt(task, old).encode('utf8'))
    write_json(directory / 'manifest.json', manifest())
    return directory


def plain_file(path):
    info = path.lstat()
    if path.is_symlink() or getattr(info, 'st_file_attributes', 0) & 0x400 or not path.is_file():
        raise ValueError('Not an ordinary file: ' + path.name)
    if info.st_size > MAX_SOURCE:
        raise ValueError('File exceeds size limit: ' + path.name)
    return path.read_bytes()


def check_manifest(directory):
    expected = manifest()
    if json.loads(plain_file(directory / 'manifest.json')) != expected:
        raise ValueError('Assessment manifest does not match current suite; prepare a new directory')
    for row in expected['tasks']:
        p = directory / 'prompts' / (row['id'] + '.txt')
        if sha(plain_file(p)) != row['prompt_sha256']:
            raise ValueError('Prompt changed: ' + row['id'])


def run_checks(raw, checks, timeout):
    """Execute reviewed code using a fresh process and fixed checks. Not a sandbox."""
    start = time.monotonic()
    try:
        compile(raw.decode('utf8'), 'candidate.py', 'exec')
    except (UnicodeError, SyntaxError, ValueError) as exc:
        return {'status': 'invalid', 'test_seconds': 0, 'diagnostic': str(exc)[:1000]}
    with tempfile.TemporaryDirectory(prefix='coding-assessment-') as temp:
        root = Path(temp)
        (root / 'candidate.py').write_bytes(raw)
        (root / 'checks.py').write_text(checks, encoding='utf8')
        (root / 'driver.py').write_text(DRIVER, encoding='utf8')
        with tempfile.TemporaryFile() as output:
            try:
                p = subprocess.run([sys.executable, '-I', '-B', '-X', 'utf8', 'driver.py'],
                                   cwd=root, stdout=output, stderr=subprocess.STDOUT,
                                   timeout=timeout, shell=False)
                status = 'passed' if p.returncode == 0 else 'failed'
                exit_code = p.returncode
            except subprocess.TimeoutExpired:
                status, exit_code = 'timeout', None
            except OSError as exc:
                return {'status': 'error', 'test_seconds': round(time.monotonic()-start, 4),
                        'diagnostic': str(exc)[:1000]}
            output.seek(0, 2); output.seek(max(0, output.tell()-1800))
            text = output.read().decode('utf8', 'replace').strip()
    if status == 'passed' and (not text.splitlines() or text.splitlines()[-1] != MARKER):
        status = 'failed'
        text = 'Process exited before completing the checks.\n' + text
    return {'status': status, 'exit': exit_code, 'test_seconds': round(time.monotonic()-start, 4),
            'diagnostic': '' if status == 'passed' else text[-1800:]}


def score(directory, label, *, reviewed=False, timeout=5):
    if reviewed is not True:
        raise ValueError('Review all answer files before explicitly authorizing execution; not an OS sandbox')
    if not isinstance(label, str) or not LABEL.fullmatch(label):
        raise ValueError('Label must be 1-60 letters, digits, underscores or hyphens')
    if type(timeout) is not int or not 1 <= timeout <= 30:
        raise ValueError('Timeout must be 1-30 seconds per answer')
    directory = Path(directory).resolve(strict=True)
    check_manifest(directory)
    answers = directory / 'answers'
    if answers.is_symlink() or not answers.is_dir() or getattr(answers.lstat(), 'st_file_attributes', 0) & 0x400:
        raise ValueError('Expected an ordinary answers directory')
    report_path = directory / ('result-' + label + '.json')
    if report_path.exists() or report_path.is_symlink():
        raise FileExistsError('Result label already used')
    # Capture reviewed bytes before starting any tests. Only fixed task names are scored.
    submissions = {}
    rows = []
    for key, _, _, _, _ in EVAL:
        p = answers / (key + '.py')
        if p.exists() or p.is_symlink():
            submissions[key] = plain_file(p)
    for key, _, _, _, checks in EVAL:
        if key not in submissions:
            rows.append({'id': key, 'status': 'missing', 'test_seconds': 0})
            continue
        raw = submissions[key]
        rows.append({'id': key, 'answer_sha256': sha(raw), **run_checks(raw, checks, timeout)})
    passed = sum(row['status'] == 'passed' for row in rows)
    report = {'schema': 1, 'suite_sha256': suite_id(), 'label': label,
              'total': len(rows), 'submitted': len(submissions), 'passed': passed,
              'pass_rate': passed / len(rows), 'rows': rows,
              'measurement': 'Reviewed solution correctness; test_seconds excludes model inference.'}
    write_json(report_path, report)
    return report


def compare(before, after):
    a, b = (json.loads(Path(p).read_text(encoding='utf8')) for p in (before, after))
    if a['suite_sha256'] != b['suite_sha256']:
        raise ValueError('Reports use different assessment suites')
    left, right = ({r['id']: r['status'] for r in report['rows']} for report in (a,b))
    if not left or set(left) != set(right) or len(left)!=len(a['rows']) or len(right)!=len(b['rows']):
        raise ValueError('Reports have different task sets or duplicate tasks')
    n=len(left)
    p0=sum(v=='passed' for v in left.values());p1=sum(v=='passed' for v in right.values())
    return {'suite_sha256': a['suite_sha256'], 'before': {'label':a['label'],'passed':p0,'total':n},
            'after': {'label':b['label'],'passed':p1,'total':n},
            'change_percentage_points': round((p1-p0)/n*100,2),
            'newly_passed': sorted(k for k in left if left[k]!='passed' and right[k]=='passed'),
            'no_longer_passed': sorted(k for k in left if left[k]=='passed' and right[k]!='passed')}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub=p.add_subparsers(dest='action',required=True)
    prep=sub.add_parser('prepare'); prep.add_argument('--directory', type=Path, required=True)
    run=sub.add_parser('score'); run.add_argument('--directory', type=Path, required=True)
    run.add_argument('--label', required=True); run.add_argument('--timeout', type=int, default=5)
    run.add_argument('--reviewed', action='store_true', help='Authorize execution of manually reviewed standalone answer files (not sandboxed)')
    cmp=sub.add_parser('compare'); cmp.add_argument('before', type=Path); cmp.add_argument('after', type=Path)
    a=p.parse_args()
    if a.action=='prepare':
        out=prepare(a.directory)
        print(f'{len(EVAL)} prompts saved under {out}/prompts. Copy reviewed answers into answers/<task_id>.py.')
    elif a.action=='score':
        if not a.reviewed:p.error('Review the submitted Python files before passing --reviewed')
        result=score(a.directory,a.label,reviewed=True,timeout=a.timeout)
        print(json.dumps(result,indent=2,ensure_ascii=True))
    else:print(json.dumps(compare(a.before,a.after),indent=2))


if __name__=='__main__':
    main()
