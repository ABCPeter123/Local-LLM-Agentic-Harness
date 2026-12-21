"""Compare local JARVIS speed and correctness on identical real requests."""
import argparse
import json
from pathlib import Path
import random
import re
import secrets
import statistics
import time

import engine
from jarvis_acceleration import tuning
from jarvis_benchmark import TUNE_PROMPT, code_smoke
from jarvis_app_check import run_checks
import unified_local_ai as runtime


MODES = {
    'current': (2, True),
    'mtp_only': (2, False),
    'mtp1': (1, True),
    'mtp3': (3, True),
}
TASKS = {
    'merge': (TUNE_PROMPT, 256),
    'ledger': (
        'Return only JSON. A balance starts at 1250 cents. Apply these transactions in order: '
        '-299, +480, -125, +50 cents. Return {"balances":[the balance after each transaction],'
        '"final":the final balance,"debits":the sum of debit amounts as a positive integer}.', 128),
    'widget': (
        'Build a complete standalone HTML document with an original compact responsive design '
        'and inline JavaScript. Make an addition calculator. Use number inputs #a and #b, '
        'a button #go, and an output #sum. Clicking the button displays the numeric sum, '
        'including negative numbers. Keep CSS concise. Return only the complete HTML.', 1600),
}
WIDGET_CASES = [
    ['positive', [['fill', '#a', '2'], ['fill', '#b', '3'], ['click', '#go'], ['text', '#sum', '5']]],
    ['negative', [['fill', '#a', '-7'], ['fill', '#b', '2'], ['click', '#go'], ['text', '#sum', '-5']]],
    ['zero', [['fill', '#a', '0'], ['fill', '#b', '0'], ['click', '#go'], ['text', '#sum', '0']]],
]


def assess(name, text):
    if name == 'merge':
        return {'passed': code_smoke(text), 'check': 'bounded behavior on six input pairs'}
    if name == 'ledger':
        try:
            value = json.loads(text.strip())
        except ValueError:
            value = None
        return {'passed': value == {'balances': [951, 1431, 1306, 1356], 'final': 1356, 'debits': 424},
                'check': 'exact independently calculated JSON'}
    match = re.search(r'(?is)(?:<!doctype\s+html[^>]*>\s*)?<html\b.*?</html\s*>', text)
    if not match:
        return {'passed': False, 'check': 'complete HTML and browser interactions'}
    report = run_checks(match[0], WIDGET_CASES)
    cases = report.get('cases', [])
    return {'passed': len(cases) == len(WIDGET_CASES) and all(c.get('passed') for c in cases),
            'check': 'complete HTML and browser interactions', 'browser': report}


def sample(api, name, directory, iteration):
    prompt, limit = TASKS[name]
    start = time.monotonic()
    reply = api.request('/v1/chat/completions', {
        'model': 'local-benchmark', 'messages': [{'role': 'user', 'content': prompt}],
        'max_tokens': limit, 'temperature': 0, 'seed': 42, 'stream': False,
        'cache_prompt': False, 'chat_template_kwargs': {'enable_thinking': False},
    }, timeout=180)
    seconds = time.monotonic() - start
    choice = reply['choices'][0]
    text = choice['message'].get('content') or ''
    output = directory / f'{name}-{iteration}.txt'
    output.write_text(text, encoding='utf8')
    start = time.monotonic()
    quality = assess(name, text)
    quality['passed'] = bool(quality['passed'] and choice.get('finish_reason') == 'stop')
    check_seconds = time.monotonic() - start
    return {'task': name, 'iteration': iteration, 'request_seconds': round(seconds, 3),
            'check_seconds': round(check_seconds, 3), 'finish_reason': choice.get('finish_reason'),
            'timings': reply.get('timings') or {}, 'quality': quality, 'output': output.name}


def summarize(rows, modes, runs):
    result = {}
    for mode in modes:
        selected = [r for r in rows if r.get('mode') == mode and 'task' in r]
        tasks = {}
        for name in TASKS:
            group = [r for r in selected if r['task'] == name]
            speeds = [r['timings'].get('predicted_per_second') for r in group]
            speeds = [s for s in speeds if isinstance(s, (int, float)) and s > 0]
            tasks[name] = {'count': len(group), 'passed': sum(r['quality']['passed'] for r in group),
                           'median_seconds': statistics.median(r['request_seconds'] for r in group) if group else None,
                           'median_checked_seconds': statistics.median(
                               r['request_seconds'] + r.get('check_seconds', 0) for r in group) if group else None,
                           'median_decode_tps': statistics.median(speeds) if speeds else None}
        complete=all(t['count'] == runs for t in tasks.values())
        result[mode] = {'complete': complete, 'eligible': complete and all(t['passed'] == runs for t in tasks.values()),
                        'errors': [r['error'] for r in rows if r.get('mode') == mode and 'error' in r],
                        'tasks': tasks}
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=engine.ROOT)
    parser.add_argument('--modes', nargs='+', choices=MODES, default=list(MODES))
    parser.add_argument('--runs', type=int, choices=(1, 2, 3), default=2)
    args = parser.parse_args()
    root = args.root.resolve()
    modes = list(dict.fromkeys(args.modes))
    order = list(modes)
    random.Random(42).shuffle(order)
    settings = {'--ctx-size': '16384', **tuning('auto')['settings']}
    out = root / 'jarvis-state' / ('quality-probe-' + time.strftime('%Y%m%d-%H%M%S') + '-' + secrets.token_hex(3))
    out.mkdir(parents=True)
    (out / 'settings.json').write_text(json.dumps({'settings': settings, 'modes': {m: MODES[m] for m in order},
        'order': order, 'runs': args.runs, 'temperature': 0, 'seed': 42}, indent=2), encoding='utf8')
    print('Logs:', out, flush=True)
    rows = []
    with (out / 'results.jsonl').open('w', encoding='utf8', buffering=1) as log:
        for mode in order:
            depth, lookup = MODES[mode]
            folder = out / mode
            folder.mkdir()
            try:
                runtime.wait_cool(70, 180)
                with engine.server(root, depth=depth, prompt_lookup=lookup, config=settings,
                                   thermal='guarded', limit=85) as api:
                    for iteration in range(1, args.runs + 1):
                        for name in TASKS:
                            runtime.wait_cool(70, 180, getattr(api, 'thermal_guard', None))
                            row = {'mode': mode, **sample(api, name, folder, iteration)}
                            rows.append(row)
                            log.write(json.dumps(row) + '\n')
                            print(mode, name, iteration, 'pass' if row['quality']['passed'] else 'FAIL',
                                  row['timings'].get('predicted_per_second'), 'tok/s',
                                  row['request_seconds'], 's', flush=True)
            except (OSError, RuntimeError, ValueError, KeyError) as exc:
                row = {'mode': mode, 'error': str(exc)}
                rows.append(row)
                log.write(json.dumps(row) + '\n')
                print(mode, 'stopped:', exc, flush=True)
    summary = summarize(rows, modes, args.runs)
    (out / 'summary.json').write_text(json.dumps(summary, indent=2), encoding='utf8')
    print(json.dumps(summary, indent=2), flush=True)
    return 0 if any(row['eligible'] for row in summary.values()) else 1


if __name__ == '__main__':
    raise SystemExit(main())
