# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from typing import Optional


MAX_CONCURRENT_RESTORES_BOTWIDE = 3
MAX_CONCURRENT_RESTORES_PER_USER = 1
MAX_CONCURRENT_RESTORES_PER_GUILD = 1


@dataclass
class RestoreProgress:
    backup_id: int
    backup_short_id: str
    guild_id: int
    user_id: int
    components: list[str]
    started_at: float = field(default_factory=time.time)

    total_steps: int = 0
    completed_steps: int = 0

    current_phase: str = "queued"
    current_item: str = ""
    next_phase: str = ""

    warnings: list[str] = field(default_factory=list)
    finished: bool = False
    failed: bool = False
    error: Optional[str] = None

    def percent(
        self,
    ) -> float:
        if self.total_steps <= 0:
            return 0.0
        return min(100.0, self.completed_steps * 100.0 / self.total_steps)

    def elapsed(
        self,
    ) -> float:
        return time.time() - self.started_at

    def eta_seconds(
        self,
    ) -> Optional[float]:
        if self.completed_steps <= 0 or self.total_steps <= 0:
            return None
        rate = self.completed_steps / self.elapsed() if self.elapsed() > 0 else 0
        if rate <= 0:
            return None
        remaining = max(0, self.total_steps - self.completed_steps)
        return remaining / rate

    def bump(
        self,
        phase: str,
        item: str = "",
        next_phase: str = "",
    ) -> None:
        self.current_phase = phase
        self.current_item = item
        self.next_phase = next_phase
        self.completed_steps += 1

    def warn(
        self,
        msg: str,
    ) -> None:
        self.warnings.append(msg)


class ActiveRestoreRegistry:
    """Tracks in-flight restores. Enforces per-user / per-guild / bot-wide concurrency caps."""

    def __init__(
        self,
    ) -> None:
        self._by_guild: dict[int, RestoreProgress] = {}
        self._by_user_count: dict[int, int] = {}
        self._lock = asyncio.Lock()

    async def claim(
        self,
        progress: RestoreProgress,
    ) -> Optional[str]:
        """Try to reserve a restore slot. Returns rejection reason or None on success."""
        async with self._lock:
            if progress.guild_id in self._by_guild:
                return "A restore is already running in this server."
            if self._by_user_count.get(progress.user_id, 0) >= MAX_CONCURRENT_RESTORES_PER_USER:
                return "You already have a restore running. Wait for it to finish before starting another."
            if len(self._by_guild) >= MAX_CONCURRENT_RESTORES_BOTWIDE:
                return "Too many restores are running globally right now. Try again in a minute."

            self._by_guild[progress.guild_id] = progress
            self._by_user_count[progress.user_id] = self._by_user_count.get(progress.user_id, 0) + 1
            return None

    async def release(
        self,
        progress: RestoreProgress,
    ) -> None:
        async with self._lock:
            self._by_guild.pop(progress.guild_id, None)
            remaining = self._by_user_count.get(progress.user_id, 0) - 1
            if remaining <= 0:
                self._by_user_count.pop(progress.user_id, None)
            else:
                self._by_user_count[progress.user_id] = remaining

    def get_for_guild(
        self,
        guild_id: int,
    ) -> Optional[RestoreProgress]:
        return self._by_guild.get(guild_id)

    def active_count(
        self,
    ) -> int:
        return len(self._by_guild)

    def all_active(
        self,
    ) -> list[RestoreProgress]:
        return list(self._by_guild.values())
