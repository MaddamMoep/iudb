"""A small rate limit on Django's cache: at most n hits per key and minute.

With the default local-memory cache the count is per server process, which is enough to stop a
runaway script; it is not meant as a hard quota.
"""

import time

from django.core.cache import cache


def over_limit(key: str, per_minute: int) -> bool:
    """Count one hit for ``key`` and tell whether it is more than ``per_minute`` this minute."""
    bucket = f"iudb-rate:{key}:{int(time.time() // 60)}"
    cache.add(bucket, 0, timeout=120)
    try:
        count = cache.incr(bucket)
    except ValueError:  # expired between add and incr
        cache.set(bucket, 1, timeout=120)
        count = 1
    return count > per_minute
