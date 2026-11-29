# SPDX-License-Identifier: Apache-2.0
"""Small bounded in-memory TTL cache; keys and telemetry never retain source text."""

import hashlib
import json
import time
from collections import OrderedDict
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True, slots=True)
class CacheStats:
    hits: int
    misses: int
    evictions: int
    tokens_saved: int


class TTLCache:
    def __init__(self, ttl_seconds: float = 3600, max_entries: int = 2048) -> None:
        if ttl_seconds <= 0 or max_entries < 1:
            raise ValueError("Cache TTL and capacity must be positive")
        self.ttl_seconds = ttl_seconds
        self.max_entries = max_entries
        self._values: OrderedDict[str, tuple[float, Any]] = OrderedDict()
        self._hits = self._misses = self._evictions = self._tokens_saved = 0

    @staticmethod
    def key(*parts: Any) -> str:
        encoded = json.dumps(parts, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
        return hashlib.sha256(encoded.encode("utf-8")).hexdigest()

    def get(self, key: str) -> Any | None:
        entry = self._values.get(key)
        if entry is None:
            self._misses += 1
            return None
        expires, value = entry
        if expires <= time.monotonic():
            del self._values[key]
            self._misses += 1
            return None
        self._values.move_to_end(key)
        self._hits += 1
        if isinstance(value, int):
            self._tokens_saved += value
        return value

    def set(self, key: str, value: Any, *, ttl_seconds: float | None = None) -> None:
        self._values[key] = (time.monotonic() + (ttl_seconds or self.ttl_seconds), value)
        self._values.move_to_end(key)
        while len(self._values) > self.max_entries:
            self._values.popitem(last=False)
            self._evictions += 1

    def clear(self) -> None:
        self._values.clear()

    @property
    def stats(self) -> CacheStats:
        return CacheStats(self._hits, self._misses, self._evictions, self._tokens_saved)
