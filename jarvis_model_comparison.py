"""Compare models through JARVIS with independent file, code and browser checks."""
import argparse
import json
from pathlib import Path
import secrets
import subprocess
import sys
import time

import engine
from jarvis import execute_task
from jarvis_app_check import minesweeper_checks, run_checks
from jarvis_app_system_probe import TASK as BILL_TASK, acceptance_cases as bill_cases


MODELS = {
    'qwen': engine.ROOT / engine.MODEL,
    'k2': engine.ROOT / 'models/experiments/IFM--K2-Horizon-3.7B-GGUF/K2-Horizon-4B-Q4_K_M.gguf',
    'k2-lookup': engine.ROOT / 'models/experiments/IFM--K2-Horizon-3.7B-GGUF/K2-Horizon-4B-Q4_K_M.gguf',
}
MINE_TASK = ('Build a standalone browser app with a Minesweeper game and responsive UI. '
             'Use a 9 by 9 board and 10 mines. '
             'Include reveal, flag mode, remaining mine count, reset and win/loss states. '
             'Use .cell elements with data-index, #flag-mode, #mines-left and #reset-game. '
             'Make it responsive and open it in a new tab.')
REPAIR_TASK = ('Fix split_cents in split.py. It must split a nonnegative integer total into '
               'count positive-count shares, distributing extra cents to the earliest shares. '
               'Raise ValueError for a negative total or nonpositive count. Run the tests.')
REPAIR_CHECK = '''
from split import split_cents
assert split_cents(100, 3) == [34, 33, 33]
assert split_cents(0, 4) == [0, 0, 0, 0]
assert split_cents(2, 4) == [1, 1, 0, 0]
assert split_cents(999, 1) == [999]
for total, count in [(-1, 2), (1, 0), (1, -2)]:
    try:
        split_cents(total, count)
    except ValueError:
        pass
    else:
        raise AssertionError((total, count))
print('All split checks passed')
'''
TASKS = ('read', 'repair', 'bill', 'minesweeper')


def save_json(path, data):
    tmp = path.with_suffix(path.suffix + '.tmp')
    tmp.write_text(json.dumps(data, indent=2, default=str), encoding='utf8')
    tmp.replace(path)


def completed_decode_metrics(events_path):
    """Summarize server-reported decode timings from completed requests only."""
    samples=[]
    for line in events_path.read_text(encoding='utf8').splitlines():
        event=json.loads(line)
        if event.get('kind')=='model_metrics':
            data=event.get('data',{})
            if data.get('final') and data.get('predicted_n',0)>0 and data.get('predicted_ms',0)>0:
                samples.append(data)
    tokens=sum(s['predicted_n'] for s in samples)
    milliseconds=sum(s['predicted_ms'] for s in samples)
    return {'completed_requests':len(samples),'decoded_tokens':tokens,
            'decode_tps':round(tokens*1000/milliseconds,2) if milliseconds else None,
            'draft_tokens':sum(s.get('draft_n') or 0 for s in samples),
            'accepted_draft_tokens':sum(s.get('draft_n_accepted') or 0 for s in samples)}


def trial(api, folder, name, budget):
    folder.mkdir(parents=True, exist_ok=False)
    workspace = folder / 'workspace'
    state = folder / 'state'
    workspace.mkdir(); state.mkdir()
    verify = None
    if name == 'read':
        (workspace / 'note.txt').write_text('Access code: ORCHID-4827\n', encoding='utf8')
        task = 'Read note.txt using the file tool and tell me the access code written in it.'
    elif name == 'repair':
        (workspace / 'split.py').write_text('def split_cents(total, count):\n    return [total // count] * count\n', encoding='utf8')
        task = REPAIR_TASK
        verify = [sys.executable, '-B', '-c', REPAIR_CHECK]
    elif name == 'bill':
        task = BILL_TASK
    elif name == 'minesweeper':
        task = MINE_TASK
    else:
        raise ValueError('Unknown task')
    (folder / 'task.txt').write_text(task, encoding='utf8')
    started = time.perf_counter()
    with (folder / 'events.jsonl').open('w', encoding='utf8', buffering=1) as events:
        def emit(kind, data):
            if kind not in ('draft', 'speech_preview'):
                events.write(json.dumps({'kind': kind, 'data': data}, default=str) + '\n')
        try:
            result = execute_task(api, workspace, state, task, [], commands=name != 'read', web=False,
                                  servers={}, read_only=name == 'read', verify=verify,
                                  budget=budget, steps=16, rounds=2, on_event=emit)
            task_seconds = round(time.perf_counter() - started, 3)
            if name == 'read':
                checks = {'correct_code': 'ORCHID-4827' in str(result.get('answer', '')),
                          'used_tool': result.get('tool_calls', 0) > 0}
            elif name == 'repair':
                checked = subprocess.run(verify, cwd=workspace, capture_output=True, text=True, timeout=15)
                checks = {'exit_code': checked.returncode, 'output': (checked.stdout + checked.stderr)[-2000:]}
            else:
                preview = result.get('preview_path')
                if preview:
                    page = (workspace / preview).resolve()
                    if not page.is_relative_to(workspace.resolve()):
                        raise ValueError('Preview outside test workspace')
                    cases = bill_cases() if name == 'bill' else minesweeper_checks(task)
                    checks = run_checks(page.read_text(encoding='utf8'), cases)
                else:
                    checks = {'error': 'No preview returned'}
            if name == 'read':
                passed = all(checks.values()) and result.get('status') in ('completed_unverified', 'verified')
            elif name == 'repair':
                passed = checks['exit_code'] == 0 and result.get('status') == 'verified'
            else:
                cases = checks.get('cases', [])
                expected = len(bill_cases()) if name == 'bill' else 2
                passed = (result.get('status') == 'verified' and len(cases) == expected
                          and all(c.get('passed') for c in cases))
            report = {'task': name, 'passed': bool(passed), 'task_seconds': task_seconds,
                      'checked_seconds': round(time.perf_counter() - started, 3),
                      'result': result, 'checks': checks}
        except Exception as exc:
            report = {'task': name, 'passed': False, 'task_seconds': round(time.perf_counter() - started, 3),
                      'error': type(exc).__name__ + ': ' + str(exc)[:500]}
    report['completed_decode_metrics']=completed_decode_metrics(folder/'events.jsonl')
    save_json(folder / 'report.json', report)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True, help='New output directory outside the workspace')
    parser.add_argument('--rounds', type=int, choices=(1, 2, 3), default=2)
    parser.add_argument('--tasks', nargs='+', choices=TASKS, default=list(TASKS))
    parser.add_argument('--models', nargs='+', choices=MODELS, default=['qwen', 'k2'])
    parser.add_argument('--context', type=int, choices=(4096, 8192, 16384), default=8192)
    parser.add_argument('--k2-layers', type=int, default=99, metavar='0-99')
    parser.add_argument('--budget', type=int, default=150, metavar='SECONDS')
    args = parser.parse_args()
    if not 0 <= args.k2_layers <= 99 or not 30 <= args.budget <= 600:
        parser.error('Use 0–99 GPU layers and a 30–600 second task budget')
    if len(set(args.models)) != len(args.models) or len(set(args.tasks)) != len(args.tasks):
        parser.error('Models and tasks must be unique')
    out = args.output.resolve()
    if out.is_relative_to(Path(__file__).resolve().parent):
        parser.error('Choose an output directory outside the source checkout')
    out.mkdir(parents=True, exist_ok=False)
    rows = []
    settings = {'context': args.context, 'k2_layers': args.k2_layers, 'budget': args.budget,
                'tasks': args.tasks, 'models': args.models, 'rounds': args.rounds}
    save_json(out / 'settings.json', settings)
    for round_number in range(1, args.rounds + 1):
        order = args.models if round_number % 2 else list(reversed(args.models))
        for label in order:
            folder = out / f'round-{round_number}' / label
            folder.mkdir(parents=True)
            try:
                options = dict(depth=2, prompt_lookup=True) if label == 'qwen' else dict(
                    model=MODELS[label], depth=0, layers=args.k2_layers, prompt_lookup=label=='k2-lookup')
                with engine.server(engine.ROOT, config={'--ctx-size': str(args.context)},
                                   performance='auto', ssd_cache_dir=out / 'cache' / label,
                                   thermal='manual', **options) as api:
                    for name in args.tasks:
                        print(f'Round {round_number} {label} {name} started', flush=True)
                        report = trial(api, folder / name, name, args.budget)
                        row = {'round': round_number, 'model': label, 'task': name,
                               'passed': report['passed'], 'task_seconds': report['task_seconds'],
                               'seconds': report['checked_seconds']
                               if 'checked_seconds' in report else report['task_seconds']}
                        rows.append(row); save_json(out / 'summary.json', rows)
                        print(json.dumps(row), flush=True)
            except Exception as exc:
                rows.append({'round': round_number, 'model': label, 'error': type(exc).__name__ + ': ' + str(exc)[:500]})
                save_json(out / 'summary.json', rows)
                print(label, 'failed:', exc, flush=True)
    return 0 if all(r.get('passed') for r in rows) else 1


if __name__ == '__main__':
    raise SystemExit(main())
