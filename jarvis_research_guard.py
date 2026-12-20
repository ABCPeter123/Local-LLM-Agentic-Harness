"""Task-local web evidence reuse and request limits for the local agent."""

import json
import re
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

WEB_TOOLS=('web_search','web_fetch','web_search_many')


_STOP = frozenset('a an the how of on in for and please search find technique techniques'.split())
_ALIASES = {
    'optimization': 'optimize', 'optimisation': 'optimize',
    'optimizations': 'optimize', 'optimisations': 'optimize',
    'optimizing': 'optimize', 'optimising': 'optimize',
    'optimized': 'optimize', 'optimised': 'optimize',
    'faster': 'fast', 'fastest': 'fast',
}
_DIRECTIONAL = frozenset('not no without versus vs from to before after instead replace replaces cause causes affect affects'.split())
_GENERIC = frozenset(('model', 'fast', 'optimize'))


def query_tokens(query):
    """Keep dates, names, negation and topic words when normalizing a query."""
    if not isinstance(query, str) or not query.strip() or len(query) > 300:
        raise ValueError('Search query must contain 1 to 300 characters')
    words = re.findall(r'[^\W_]+(?:[+#]+)?', query.casefold(), re.UNICODE)
    return tuple(_ALIASES.get(word, word) for i, word in enumerate(words)
                 if word not in _STOP and not (word == 'to' and i and words[i-1] == 'how'))


def similar_query(left, right):
    if left == right:
        return True
    a, b = set(left), set(right)
    if min(len(a), len(b)) < 4:
        return False
    # Comparisons and time directions can change meaning when reordered.
    if (a | b) & _DIRECTIONAL:
        return False
    common = a & b
    # Only small changes to generic words are safe to reuse. Different dates,
    # products, technologies and other subtopics must reach the search service.
    return (len(common) >= 4 and (a ^ b) <= _GENERIC
            and len(a ^ b) <= 2 and len(common) / len(a | b) >= .75)


def canonical_url(url):
    if not isinstance(url, str):
        raise ValueError('URL must be a string')
    parts = urlsplit(url.strip())
    if parts.scheme.lower() not in ('http', 'https') or not parts.hostname or parts.username is not None:
        raise ValueError('Use a public HTTP or HTTPS URL without credentials')
    host = parts.hostname.lower()
    if ':' in host:
        host = '[' + host + ']'
    port = parts.port
    if port is not None and (parts.scheme.lower(), port) not in (('http', 80), ('https', 443)):
        host += ':' + str(port)
    query = parts.query
    pairs = parse_qsl(query, keep_blank_values=True)
    filtered = [(key, value) for key, value in pairs
                if not (key.lower().startswith('utm_') or key.lower() in ('gclid', 'fbclid'))]
    if len(filtered) != len(pairs):
        query = urlencode(filtered)
    return urlunsplit((parts.scheme.lower(), host, parts.path or '/', query, ''))


class ResearchGuard:
    """One instance per task. Only successful evidence is reused.

    Non-web work resets the consecutive limit, while task totals remain bounded.
    A failed request can be retried once, subject to the same total limits.
    """

    def __init__(self, *, searches=10, fetches=8, total=16, consecutive=8,
                 stale_limit=3, attempts=2):
        self.limits = {'web_search': searches, 'web_fetch': fetches}
        self.total_limit = total
        self.consecutive_limit = consecutive
        self.stale_limit = stale_limit
        self.attempt_limit = attempts
        self.counts = {'web_search': 0, 'web_fetch': 0}
        self.attempts = {}
        self.searches = []
        self.pages = {}
        self.urls = set()
        self.consecutive = 0
        self.stale = 0
        self.blocked = 0
        self.exhausted = False

    def non_web(self):
        self.consecutive = 0
        self.stale = 0
        self.exhausted = False

    def _stop(self, reason):
        self.blocked += 1
        self.exhausted = True
        return ('Research paused: ' + reason + '. Use the evidence and source URLs '
                'already provided to answer now. State any remaining uncertainty. '
                'Do not repeat searches or fetches.')

    def search_many(self, queries, run):
        """Collect up to four independent searches in one model tool turn."""
        if not isinstance(queries,list) or not 1<=len(queries)<=4:
            raise ValueError('Provide one to four search queries')
        for query in queries:
            if not query_tokens(query):raise ValueError('Search query needs searchable terms')
        rows=[]
        for query in queries:
            try:result=self.execute('web_search',query,lambda:run(query))
            except (OSError,RuntimeError) as exc:
                rows.append({'query':query,'notice':'Search failed: '+str(exc)[:200]})
                continue
            try:data=json.loads(result)
            except (ValueError,TypeError):
                rows.append({'query':query,'notice':result})
                break
            items=[{key:item.get(key) for key in ('title','url','snippet','published_at','provider')}
                   for item in data.get('results',[])[:4]]
            for item in items:
                item['title']=str(item.get('title') or '')[:160]
                item['snippet']=str(item.get('snippet') or '')[:180]
            rows.append({'query':query,'results':items,'failed_providers':data.get('failed_providers',[])})
            if self.exhausted:break
        # Keep the tool response valid JSON inside the model's result budget.
        while len(json.dumps(rows,ensure_ascii=False))>7000:
            candidates=[row for row in rows if row.get('results')]
            if not candidates:break
            max(candidates,key=lambda row:len(row['results']))['results'].pop()
        return json.dumps({'searches':rows},ensure_ascii=False)

    def evidence(self, limit=8):
        """Return a short set of collected, distinct sources for final synthesis."""
        found={}
        for url,page in reversed(list(self.pages.items())):
            found[url]={'url':url,'text':page[:1200]}
            if len(found)>=limit:return list(found.values())
        for _,_,raw in reversed(self.searches):
            for item in json.loads(raw).get('results',[]):
                url=item.get('url')
                if not url:continue
                info={key:item.get(key) for key in ('title','url','snippet','published_at')}
                if url in found:found[url].update(info)
                else:found[url]=info
                if len(found)>=limit:return list(found.values())
        return list(found.values())

    def execute(self, kind, argument, run):
        if kind == 'web_search':
            key = query_tokens(argument)
            if not key:
                raise ValueError('Search query must contain searchable terms')
            cached = next(((q, result) for tokens, q, result in self.searches
                           if similar_query(key, tokens)), None)
        elif kind == 'web_fetch':
            key = canonical_url(argument)
            cached = self.pages.get(key)
        else:
            raise ValueError('Unsupported research tool')

        self.exhausted = False
        # A new page can still add evidence after repeated search results.
        if self.stale >= self.stale_limit and not (kind == 'web_fetch' and cached is None):
            return self._stop('recent research produced no new evidence')
        if cached is not None:
            self.stale += 1
            if kind == 'web_search':
                original, result = cached
                data = json.loads(result)
                data.update(query=argument, reused_from=original,
                            research_hint='Use these existing results; fetch a relevant source or answer.')
                return json.dumps(data, ensure_ascii=False)
            return '[Reused previously fetched page]\n' + cached

        attempt_key = (kind, key)
        if self.attempts.get(attempt_key, 0) >= self.attempt_limit:
            return self._stop('this request already failed on retry')
        if self.counts[kind] >= self.limits[kind] or sum(self.counts.values()) >= self.total_limit:
            return self._stop('the task research budget is exhausted')
        if self.consecutive >= self.consecutive_limit:
            return self._stop('the consecutive research limit was reached')

        self.attempts[attempt_key] = self.attempts.get(attempt_key, 0) + 1
        self.counts[kind] += 1
        self.consecutive += 1
        try:
            result = run()
        except Exception:
            self.stale += 1
            raise
        if kind == 'web_search':
            data = json.loads(result)
            results = data.get('results', [])
            if results:
                self.searches.append((key, argument, result))
                found = set()
                for item in results:
                    try:
                        found.add(canonical_url(item.get('url')))
                    except (ValueError, TypeError):
                        continue
                self.stale = 0 if found - self.urls else self.stale + 1
                self.urls.update(found)
            else:
                self.stale += 1
                # A clean empty response is stable. Provider failures can retry.
                if not data.get('failed_providers'):
                    self.searches.append((key, argument, result))
        elif result and result.strip():
            self.pages[key] = result
            self.urls.add(key)
            self.stale = 0
        else:
            self.stale += 1
        return result
