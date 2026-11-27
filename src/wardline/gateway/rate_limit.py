# SPDX-License-Identifier: Apache-2.0
"""Single-process token bucket for the single-tenant gateway deployment."""

import time
from threading import Lock


class TokenBucketLimiter:
    def __init__(self, capacity: int = 60, refill_per_second: float = 1.0) -> None:
        self._capacity = capacity
        self._refill = refill_per_second
        self._buckets: dict[str, tuple[float, float]] = {}
        self._lock = Lock()

    def consume(self, key: str, amount: float = 1.0) -> bool:
        now = time.monotonic()
        with self._lock:
            tokens, updated = self._buckets.get(key, (float(self._capacity), now))
            tokens = min(float(self._capacity), tokens + (now - updated) * self._refill)
            if tokens < amount:
                self._buckets[key] = (tokens, now)
                return False
            self._buckets[key] = (tokens - amount, now)
            return True
