"""Select exact, bounded source excerpts for implicit coding requests."""
import ast
import math
import re
from collections import Counter
from pathlib import PurePosixPath

from repo_index import terms


def _python_spans(source):
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError, RecursionError):
        return []
    spans = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            start = min([node.lineno, *[d.lineno for d in node.decorator_list]])
            if node.end_lineno is not None:
                spans.append((start, node.end_lineno, node.name))
    return spans


def best_window(path, source, query, budget):
    """Return (start, end, numbered text, label), or None.

    Rank live source lines by rare query terms, with a bonus for names of
    Python definitions. Prefer a complete enclosing definition when it fits.
    Never truncate or invent source text, including long lines.
    """
    lines = source.splitlines()
    if not lines or budget < 100:
        return None
    # Filenames are useful for ranking files but not for locating lines.
    filename = PurePosixPath(path).name
    query = re.sub(r'(?<![\w.])'+re.escape(filename)+r'(?![\w.])', '', query, flags=re.I)
    q = set(terms(query)) - set(terms(PurePosixPath(path).suffix))
    if not q:
        return None
    words = [set(terms(line)) & q for line in lines]
    df = Counter(t for group in words for t in group)
    weights = {t: math.log1p(len(lines) / (df[t] + 1)) for t in q}
    def score(matches):
        return sum(weights[t] for t in sorted(matches))
    scores = [score(group) for group in words]
    spans = _python_spans(source) if path.lower().endswith('.py') else []
    for start, _, name in spans:
        match = set(terms(name)) & q
        if match:
            scores[start - 1] += 2 * score(match)
    numbered = [f'{i}: {line}' for i, line in enumerate(lines, 1)]
    # A line longer than the available budget is not an exact editable window.
    candidates = [i for i, s in enumerate(scores, 1)
                  if s > 0 and len(numbered[i - 1]) <= budget]
    if not candidates:
        return None
    anchor = max(candidates, key=lambda i: (scores[i - 1], -i))
    containing = sorted((span for span in spans if span[0] <= anchor <= span[1]),
                        key=lambda s: (s[1] - s[0], s[0], s[2]))
    if containing:
        start, end, name = containing[0]
        if end-start < 60:
            page = '\n'.join(numbered[start - 1:end])
            if len(page) <= budget:
                return start, end, page, f'complete definition {name}'
    # Build a contiguous window around the strongest line, stopping at either
    # budget or a long line. Choose the nearer side first; no omitted lines.
    start = end = anchor
    used = len(numbered[anchor - 1])
    while end-start < 39:
        options = []
        if start > 1:
            options.append((start - 1, end, start - 1))
        if end < len(lines):
            options.append((start, end + 1, end + 1))
        options = [x for x in options if used + 1 + len(numbered[x[2] - 1]) <= budget]
        if not options:
            break
        start, end, added = min(options, key=lambda x: (abs(x[2]-anchor), -scores[x[2]-1], x[2]))
        used += 1 + len(numbered[added - 1])
    return start, end, '\n'.join(numbered[start - 1:end]), 'relevant source window'


def edit_mismatch(source, old, count):
    """Explain an exact-match failure without applying a fuzzy replacement."""
    if count > 1:
        matches = []
        offset = 0
        for _ in range(min(count, 5)):
            offset = source.find(old, offset)
            matches.append(str(source.count('\n', 0, offset) + 1))
            offset += len(old)
        return (f'Target matches {count} times, starting at lines {", ".join(matches)}. '
                'Use the desired line anchor or more unique surrounding exact text.')
    anchors = sorted({line.strip() for line in old.splitlines() if 4 <= len(line.strip()) <= 180},
                     key=lambda line: (-len(line), line))[:3]
    if anchors:
        hits = []
        for i, line in enumerate(source.splitlines(), 1):
            if any(anchor in line for anchor in anchors):
                hits.append(str(i))
                if len(hits) >= 5:
                    break
        if hits:
            return ('Target not found exactly; related text occurs at lines '
                    + ', '.join(hits) + '. Read those lines to check whitespace or changed context.')
    return 'Target not found exactly; reread the current target and use its exact text (including whitespace).'


def column_read(source, start, column, revision):
    """An exact fragment of one line, formatted as bounded JSON."""
    import json
    lines = source.splitlines(keepends=True)
    if type(start) is not int or type(column) is not int or not 1 <= start <= len(lines):
        raise ValueError('Invalid source line')
    line = lines[start - 1]
    if not 1 <= column <= len(line):
        raise ValueError('Column beyond line')
    size = min(1600, len(line) - column + 1)
    while size:
        last = column - 1 + size
        next_position = ({'start': start, 'column': last+1} if last < len(line) else
                         {'start': start+1, 'column': 1} if start < len(lines) else None)
        result = json.dumps({'line':start, 'column':column, 'revision':revision[:12],
                             'text':line[column-1:last], 'next':next_position},
                            ensure_ascii=False)
        if len(result) <= 2600:
            return result
        size //= 2
    raise ValueError('Source fragment exceeds budget')


def exact_replace(source, old, new, line=None):
    """Exact replacement, optionally anchored to a specific start line."""
    if not isinstance(old,str) or not old or not isinstance(new,str):
        raise ValueError('Provide nonempty exact old text and string new text')
    if line is None:
        # Overlapping occurrences are ambiguous too, even if str.count says 1.
        first = source.find(old)
        if first < 0 or source.find(old, first+1) >= 0:
            count = source.count(old)
            if count == 1:
                raise ValueError('Target has overlapping matches; use more surrounding text or an exact line anchor')
            raise ValueError(edit_mismatch(source,old,count))
    else:
        lines = source.splitlines(keepends=True)
        if type(line) is not int or not 1 <= line <= len(lines):
            raise ValueError('Invalid edit line; use the current numbered source')
        offset = sum(map(len,lines[:line-1]))
        end = offset + len(lines[line-1])
        first = source.find(old, offset)
        if not offset <= first < end:
            raise ValueError(f'Target does not match starting on line {line}; read that line again')
        second = source.find(old, first+1)
        if 0 <= second < end:
            raise ValueError(f'Target is ambiguous on line {line}; include more exact text')
    return source[:first] + new + source[first+len(old):]
