"""A few numbers about this process, shown by /health. Nothing is stored."""

import threading
from collections import Counter, deque

_lock = threading.Lock()
_counts = Counter()
_order_ms = deque(maxlen=1000)


def count(name):
    with _lock:
        _counts[name] += 1


def order_took(milliseconds):
    with _lock:
        _counts["orders"] += 1
        _order_ms.append(milliseconds)


def snapshot():
    with _lock:
        recent, counts = sorted(_order_ms), Counter(_counts)
    p95 = round(recent[-(-len(recent) * 95 // 100) - 1], 1) if recent else None
    return {"orders": counts["orders"], "order_p95_ms": p95,
            "deadlock_or_timeout_retries": counts["retries"],
            "server_errors": counts["server_errors"]}
