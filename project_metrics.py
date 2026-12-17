"""Pure task-summary calculations for local project reporting."""
from collections import Counter


def summarize_tasks(rows):
    """Summarize task records without modifying the supplied mapping."""
    statuses = Counter(row['status'] for row in rows.values())
    total = len(rows)
    verified = statuses.get('verified', 0)
    return {
        'total': total,
        'verified': verified,
        'remaining': total - verified,
        'model_calls': sum(row.get('model_calls', 0) for row in rows.values()),
        'tokens': sum(row.get('tokens', 0) for row in rows.values()),
        'statuses': dict(statuses),
    }
