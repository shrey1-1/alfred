# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

import asyncio
from collections import defaultdict
from typing import Any, Awaitable, Callable, Hashable, List


class LogBuffer:
    """
    Buffers log entries keyed by an arbitrary hashable.

    The first push for a key starts a `window_seconds` timer; further pushes
    for the same key accumulate into the same bucket. When the window
    elapses, `flush(key, entries)` is awaited with the accumulated list.

    Use this to collapse bursts (e.g. filter/antinuke triggers, event-log
    fan-out from a single nuke) into a single combined embed instead of
    spamming one message per event.
    """

    def __init__(
        self,
        flush: Callable[[Hashable, List[Any]], Awaitable[None]],
        *,
        window_seconds: float = 3.0,
    ) -> None:
        self._flush = flush
        self._window = window_seconds
        self._buffers: dict[Hashable, list] = defaultdict(list)
        self._tasks: dict[Hashable, asyncio.Task] = {}

    def push(self, key: Hashable, entry: Any) -> None:
        self._buffers[key].append(entry)
        existing = self._tasks.get(key)
        if existing is None or existing.done():
            self._tasks[key] = asyncio.create_task(self._wait_and_flush(key))

    async def _wait_and_flush(self, key: Hashable) -> None:
        try:
            await asyncio.sleep(self._window)
            entries = self._buffers.pop(key, [])
            self._tasks.pop(key, None)
            if not entries:
                return
            await self._flush(key, entries)
        except asyncio.CancelledError:
            self._buffers.pop(key, None)
            self._tasks.pop(key, None)
            raise
        except Exception:
            pass
