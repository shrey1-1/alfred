"""In-memory stand-ins for slug's Redis client and rate limiter.

Alfred is one process, so a dict does the job Redis did for slug: short-lived
caches, locks and counters. Values are lost on restart, which slug's callers
already tolerate (they fall back to the database when a key is missing).
ponytail: single process only; swap for real Redis if Alfred ever shards.
"""

import time
from collections import deque


class MemoryRedis:
    """The subset of redis.asyncio's API slug uses, with decoded string values."""

    def __init__(self):
        self._data: dict[str, tuple[str, float | None]] = {}

    def _live(self, key: str):
        item = self._data.get(key)
        if item is None:
            return None
        value, expires = item
        if expires is not None and time.monotonic() >= expires:
            del self._data[key]
            return None
        return value

    async def get(self, key: str):
        return self._live(key)

    async def set(self, key: str, value, ex: float | None = None, nx: bool = False, **_):
        if nx and self._live(key) is not None:
            return None
        expires = time.monotonic() + ex if ex else None
        self._data[key] = (str(value), expires)
        if len(self._data) > 50_000:  # keep it bounded: drop expired keys
            for k in [k for k in self._data if self._live(k) is None]:
                self._data.pop(k, None)
        return True

    async def delete(self, *keys: str) -> int:
        return sum(self._data.pop(k, None) is not None for k in keys)

    async def getdel(self, key: str):
        value = self._live(key)
        self._data.pop(key, None)
        return value

    async def incr(self, key: str, amount: int = 1) -> int:
        _, expires = self._data.get(key, (None, None))
        value = int(self._live(key) or 0) + amount
        self._data[key] = (str(value), expires)
        return value

    async def decr(self, key: str, amount: int = 1) -> int:
        return await self.incr(key, -amount)

    async def expire(self, key: str, seconds: float) -> bool:
        value = self._live(key)
        if value is None:
            return False
        self._data[key] = (value, time.monotonic() + seconds)
        return True


class RateLimiter:
    """Sliding window: at most `limit` hits per `window` seconds per key."""

    def __init__(self):
        self._hits: dict[str, deque] = {}

    async def is_rate_limited(self, key: str, limit: int, window: float) -> bool:
        now = time.monotonic()
        hits = self._hits.setdefault(key, deque())
        while hits and now - hits[0] >= window:
            hits.popleft()
        if len(hits) >= limit:
            return True
        hits.append(now)
        if len(self._hits) > 50_000:
            for k in [k for k, v in self._hits.items() if not v or now - v[-1] >= 3600]:
                del self._hits[k]
        return False
