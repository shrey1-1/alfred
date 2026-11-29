"""In-memory stand-ins for slug's Redis client and rate limiter.

Alfred is one process, so a dict does the job Redis did for slug: short-lived
caches, locks, counters, and the anti-nuke undo buffers. Values are lost on
restart, which slug's callers already tolerate (they fall back to the database
when a key is missing, and undo buffers only matter for a few minutes).
Covers exactly the commands slug's ported code uses (strings, sets, lists,
expiry, scan, pipelines). Values are stored as strings, like Redis with
decode_responses=True.
ponytail: single process only; swap for real Redis if Alfred ever shards.
"""

import fnmatch
import random
import time
from collections import deque


class MemoryRedis:
    def __init__(self):
        self._data: dict[str, object] = {}  # str | set[str] | list[str]
        self._exp: dict[str, float] = {}

    # --- internals ---------------------------------------------------------

    def _alive(self, key: str) -> bool:
        exp = self._exp.get(key)
        if exp is not None and time.monotonic() >= exp:
            self._data.pop(key, None)
            self._exp.pop(key, None)
        return key in self._data

    def _get(self, key: str, kind: type):
        if not self._alive(key):
            return None
        value = self._data[key]
        if not isinstance(value, kind):
            raise TypeError(f"WRONGTYPE {key}")
        return value

    def _bound(self) -> None:
        if len(self._data) > 50_000:  # drop expired keys now and then
            for k in list(self._data):
                self._alive(k)

    # --- strings -----------------------------------------------------------

    async def get(self, key: str):
        return self._get(key, str)

    async def set(self, key: str, value, ex: float | None = None, nx: bool = False, **_):
        if nx and self._alive(key):
            return None
        self._data[key] = str(value)
        if ex:
            self._exp[key] = time.monotonic() + ex
        else:
            self._exp.pop(key, None)
        self._bound()
        return True

    async def getdel(self, key: str):
        value = self._get(key, str)
        await self.delete(key)
        return value

    async def incr(self, key: str, amount: int = 1) -> int:
        value = int(self._get(key, str) or 0) + amount
        self._data[key] = str(value)  # keeps any expiry, like Redis
        return value

    async def decr(self, key: str, amount: int = 1) -> int:
        return await self.incr(key, -amount)

    # --- keys --------------------------------------------------------------

    async def delete(self, *keys: str) -> int:
        n = 0
        for k in keys:
            if self._alive(k):
                n += 1
            self._data.pop(k, None)
            self._exp.pop(k, None)
        return n

    async def exists(self, *keys: str) -> int:
        return sum(self._alive(k) for k in keys)

    async def expire(self, key: str, seconds: float, nx: bool = False, **_) -> bool:
        if not self._alive(key) or (nx and key in self._exp):
            return False
        self._exp[key] = time.monotonic() + seconds
        return True

    async def ttl(self, key: str) -> int:
        if not self._alive(key):
            return -2
        exp = self._exp.get(key)
        return -1 if exp is None else max(0, int(exp - time.monotonic()))

    async def scan(self, cursor: int = 0, match: str = "*", count: int = 10):
        keys = [k for k in list(self._data) if self._alive(k) and fnmatch.fnmatchcase(k, match)]
        return 0, keys  # everything in one pass

    # --- sets --------------------------------------------------------------

    def _set(self, key: str) -> set:
        value = self._get(key, set)
        if value is None:
            value = self._data[key] = set()
        return value

    async def sadd(self, key: str, *members) -> int:
        s = self._set(key)
        before = len(s)
        s.update(str(m) for m in members)
        self._bound()
        return len(s) - before

    async def srem(self, key: str, *members) -> int:
        s = self._get(key, set) or set()
        before = len(s)
        s.difference_update(str(m) for m in members)
        return before - len(s)

    async def sismember(self, key: str, member) -> bool:
        return str(member) in (self._get(key, set) or ())

    async def smembers(self, key: str) -> set:
        return set(self._get(key, set) or ())

    async def spop(self, key: str, count: int | None = None):
        s = self._get(key, set)
        if not s:
            return [] if count is not None else None
        picked = random.sample(sorted(s), min(count or 1, len(s)))
        s.difference_update(picked)
        return picked if count is not None else picked[0]

    # --- lists -------------------------------------------------------------

    async def rpush(self, key: str, *values) -> int:
        lst = self._get(key, list)
        if lst is None:
            lst = self._data[key] = []
        lst.extend(str(v) for v in values)
        self._bound()
        return len(lst)

    async def lrange(self, key: str, start: int, end: int) -> list:
        lst = self._get(key, list) or []
        end = len(lst) if end == -1 else end + 1
        return lst[start:end]

    # --- pipelines -----------------------------------------------------------

    def pipeline(self, *_, **__) -> "_Pipeline":
        return _Pipeline(self)


class _Pipeline:
    """Queues commands and runs them in order on execute(), like redis-py."""

    def __init__(self, redis: MemoryRedis):
        self._redis, self._calls = redis, []

    def __getattr__(self, name):
        method = getattr(self._redis, name)

        def queue(*args, **kwargs):
            self._calls.append((method, args, kwargs))
            return self

        return queue

    async def execute(self) -> list:
        calls, self._calls = self._calls, []
        return [await m(*a, **k) for m, a, k in calls]

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        self._calls.clear()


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
