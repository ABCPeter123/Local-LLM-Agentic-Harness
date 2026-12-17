"""Small deterministic concept-aware ranking, without an embedding model."""
import math
from collections import Counter
from repo_index import terms

# Curated programming vocabulary, not a learned semantic model.
GROUPS = (
    'clamp bound bounds bounded constrain restrict clip limit limiting',
    'validate validation invalid reject check checking guard',
    'deduplicate dedup duplicate duplicates unique uniqueness',
    'parse parsing deserialize decode decoding',
    'serialize serialization encode encoding',
    'sort sorting order ordering sorted',
    'sum total totals aggregate aggregation summarize summary',
    'cache caching memoize memoization reuse',
    'retry retries recover recovery resume continuation',
    'authenticate authentication auth login',
    'concurrent concurrency parallel parallelism',
    'round rounding precision exact integer arithmetic',
    'dependency dependencies imports import prerequisite',
    'exception exceptions error errors failure failures',
)
CONCEPT = {word: 'concept:'+str(i) for i, group in enumerate(GROUPS) for word in group.split()}


def features(text):
    counts = Counter(terms(text))
    out = {word: 1 + math.log(n) for word,n in counts.items()}
    for word in counts:
        if word in CONCEPT: out[CONCEPT[word]] = .55
    return out


def rank(query, documents):
    """Cosine similarity with bounded concept features and inverse document frequency."""
    q=features(query)
    if not q:return [0.0]*len(documents)
    docs=[features(d) for d in documents]
    # Count presence rather than term weights.
    df=Counter(k for d in docs for k in d)
    idf={k:1+math.log((1+len(docs))/(1+df[k])) for k in q.keys()|df.keys()}
    def norm(d):return math.sqrt(sum((v*idf[k])**2 for k,v in d.items()))
    qn=norm(q);scores=[]
    for d in docs:
        dn=norm(d)
        dot=sum(q[k]*d[k]*idf[k]**2 for k in q.keys()&d.keys())
        scores.append(dot/(qn*dn) if dn and qn else 0.0)
    return scores
