"""Small hand-reviewed seed corpus for supervised, offline ordinary Python coding.
No model loading, training, execution of model output, or installation.
"""
import argparse
import json
from pathlib import Path

# (id, task, original source, reference source, independent example checks).
TRAIN = [
    ('iterator', 'Compute the mean of a finite iterable; return None if empty. Consume one-shot iterators only once.',
     'def mean(xs):\n    return sum(xs) / len(xs)\n',
     'def mean(xs):\n    total = count = 0\n    for x in xs:\n        total += x\n        count += 1\n    return total / count if count else None\n',
     'assert mean(iter([2, 4])) == 3\nassert mean(iter([])) is None'),
    ('default', 'Return a new list with value appended. Never mutate the input or share default state.',
     'def add(value, values=[]):\n    values.append(value)\n    return values\n',
     'def add(value, values=None):\n    return ([] if values is None else list(values)) + [value]\n',
     'a = [1]\nassert add(2, a) == [1, 2] and a == [1]\nassert add(3) == [3] and add(4) == [4]'),
    ('bounds', 'Clamp a number to inclusive bounds; reject reversed bounds.',
     'def clamp(x, lo, hi):\n    return max(lo, x)\n',
     'def clamp(x, lo, hi):\n    if lo > hi:\n        raise ValueError("reversed bounds")\n    return min(hi, max(lo, x))\n',
     'assert clamp(9, 1, 5) == 5 and clamp(-1, 1, 5) == 1 and clamp(3, 1, 5) == 3\ntry:\n    clamp(2, 5, 1)\nexcept ValueError:\n    pass\nelse:\n    raise AssertionError("expected ValueError")'),
    ('sorting', 'Sort rows by descending score, preserving input order for ties; leave input unchanged.',
     'def rank(rows):\n    rows.sort(key=lambda r: r[1])\n    return rows\n',
     'def rank(rows):\n    return sorted(rows, key=lambda r: r[1], reverse=True)\n',
     'rows = [("a", 2), ("b", 3), ("c", 2)]\nassert rank(rows) == [("b", 3), ("a", 2), ("c", 2)]\nassert rows[0] == ("a", 2)'),
    ('alias', 'Build n independent rows of width m filled with zero.',
     'def grid(n, m):\n    return [[0] * m] * n\n',
     'def grid(n, m):\n    return [[0] * m for _ in range(n)]\n',
     'g = grid(2, 2)\ng[0][0] = 7\nassert g == [[7, 0], [0, 0]]\nassert grid(0, 2) == []'),
    ('truthiness', 'Return the specified value unless it is None; preserve false, zero and empty strings.',
     'def fallback(value, default):\n    return value or default\n',
     'def fallback(value, default):\n    return default if value is None else value\n',
     'assert fallback(None, 9) == 9 and fallback(0, 9) == 0\nassert fallback(False, 9) is False and fallback("", 9) == ""'),
    ('unicode', 'Count case-insensitive matches using Unicode case folding.',
     'def count_matches(words, target):\n    return sum(w.lower() == target.lower() for w in words)\n',
     'def count_matches(words, target):\n    target = target.casefold()\n    return sum(w.casefold() == target for w in words)\n',
     'assert count_matches(["Straße", "STRASSE", "other"], "strasse") == 2\nassert count_matches([], "x") == 0'),
    ('escape', 'Render an HTML paragraph with escaped text, including ampersands, angle brackets and quotes.',
     'def paragraph(text):\n    return "<p>" + text + "</p>"\n',
     'from html import escape\n\ndef paragraph(text):\n    return "<p>" + escape(text, quote=True) + "</p>"\n',
     'assert paragraph("<x>&") == "<p>&lt;x&gt;&amp;</p>"\nassert paragraph(chr(34)) == "<p>&quot;</p>"'),
]
# Separate problem families; never export their answers to training records.
EVAL = [
    ('interval', 'Merge sorted or unsorted half-open intervals, merging overlaps but not merely touching ranges.',
     'def merge(ranges):\n    return sorted(ranges)\n',
     'def merge(ranges):\n    out = []\n    for lo, hi in sorted(ranges):\n        if out and lo < out[-1][1]:\n            out[-1] = (out[-1][0], max(hi, out[-1][1]))\n        else:\n            out.append((lo, hi))\n    return out\n',
     'assert merge([(3,5),(1,4),(5,6)]) == [(1,5),(5,6)]\nassert merge([]) == []'),
    ('binary_search', 'Return the index of the first element >= target in an ascending sequence, or len(seq).',
     'def lower_bound(seq, target):\n    return seq.index(target)\n',
     'def lower_bound(seq, target):\n    lo, hi = 0, len(seq)\n    while lo < hi:\n        mid = (lo + hi) // 2\n        if seq[mid] < target:\n            lo = mid + 1\n        else:\n            hi = mid\n    return lo\n',
     'assert lower_bound([1,2,2,4],2) == 1\nassert lower_bound([1,2,4],3) == 2\nassert lower_bound([],4) == 0'),
    ('rounding', 'Convert integer cents to a decimal string, including a minus sign for negative values and two decimal places.',
     'def money(cents):\n    return str(cents / 100)\n',
     'def money(cents):\n    sign = "-" if cents < 0 else ""\n    major, minor = divmod(abs(cents), 100)\n    return f"{sign}{major}.{minor:02d}"\n',
     'assert money(-1) == "-0.01" and money(100) == "1.00"\nassert money(1234567890123456789) == "12345678901234567.89"'),
    ('topology', 'Return a dependency-first order for an acyclic mapping; raise ValueError on cycles or missing dependencies.',
     'def order(deps):\n    return sorted(deps)\n',
     'def order(deps):\n    result = []\n    remaining = set(deps)\n    while remaining:\n        ready = sorted(k for k in remaining if set(deps[k]) <= set(result))\n        if not ready:\n            raise ValueError("cycle or missing dependency")\n        result.extend(ready)\n        remaining.difference_update(ready)\n    return result\n',
     'assert order({"a":["z"],"z":[]}) == ["z","a"]\ntry:\n    order({"x":["x"]})\nexcept ValueError:\n    pass\nelse:\n    raise AssertionError("expected ValueError")'),
]


from coding_examples import MORE_TRAIN, MORE_EVAL

TRAIN += MORE_TRAIN
EVAL += MORE_EVAL


def training_records():
    return [{'id': key, 'messages': [{'role': 'user', 'content': task + '\n\nOriginal source:\n' + old},
                                    {'role': 'assistant', 'content': new}]} for key, task, old, new, _ in TRAIN]


def patch_training_records():
    # Match the actual compact executor's chat protocol. Only TRAIN is used.
    from patch_first import patch_payload
    records=[]
    for key,task,old,new,_ in TRAIN:
        lines=old.splitlines()
        source=f'candidate.py lines 1-{len(lines)} of {len(lines)}:\n'+'\n'.join(f'{i}: {line}' for i,line in enumerate(lines,1))
        messages=patch_payload(task+' Preserve the function signature; standard library only.',source)['messages']
        messages.append({'role':'assistant','content':json.dumps({'edits':[{'path':'candidate.py','start':1,'end':len(lines),'replacement':new}]},ensure_ascii=False,separators=(',',':'))})
        records.append({'id':key,'messages':messages})
    return records


def evaluation_records():
    return [{'id': key, 'task': task, 'source': old} for key, task, old, _, _ in EVAL]


def export(directory, patch_format=False):
    path = Path(directory)
    path.mkdir(parents=True, exist_ok=False)
    for name, records in [('train.jsonl', patch_training_records() if patch_format else training_records()), ('evaluation_prompts.jsonl', evaluation_records()),
                          ('evaluation_checks.jsonl', [{'id': key, 'checks': checks} for key, _, _, _, checks in EVAL])]:
        with (path / name).open('x', encoding='utf-8') as out:
            for row in records:
                out.write(json.dumps(row, ensure_ascii=False) + '\n')


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--export', required=True, type=Path)
    p.add_argument('--patch-format',action='store_true',help='Export supervised targets using the live patch-first JSON protocol')
    args = p.parse_args(); export(args.export,args.patch_format)
    print(f'Exported {len(TRAIN)} training examples and {len(EVAL)} separate evaluation prompts; no training performed.')

