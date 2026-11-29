# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

import time
from typing import Any, Optional

_MISSING = object()

_CFG_TTL = 60.0
_ROLE_TTL = 300.0
_WORDS_TTL = 60.0
_ALLOWED_TTL = 120.0


class BoosterRoleCache:
    _cfg: dict[int, tuple[float, Any]] = {}
    _roles: dict[tuple[int, int], tuple[float, Optional[int]]] = {}
    _words: dict[int, tuple[float, list[str]]] = {}
    _allowed: dict[int, tuple[float, frozenset[int]]] = {}

    def cfg_get(self, guild_id: int) -> Any:
        entry = self._cfg.get(guild_id)
        if entry and time.monotonic() - entry[0] < _CFG_TTL:
            return entry[1]
        return _MISSING

    def cfg_put(self, guild_id: int, val: Any) -> None:
        self._cfg[guild_id] = (time.monotonic(), val)

    def cfg_invalidate(self, guild_id: int) -> None:
        self._cfg.pop(guild_id, None)

    def role_get(self, guild_id: int, user_id: int) -> Any:
        entry = self._roles.get((guild_id, user_id))
        if entry and time.monotonic() - entry[0] < _ROLE_TTL:
            return entry[1]
        return _MISSING

    def role_put(self, guild_id: int, user_id: int, role_id: Optional[int]) -> None:
        self._roles[(guild_id, user_id)] = (time.monotonic(), role_id)

    def role_invalidate(self, guild_id: int, user_id: int) -> None:
        self._roles.pop((guild_id, user_id), None)

    def words_get(self, guild_id: int) -> Any:
        entry = self._words.get(guild_id)
        if entry and time.monotonic() - entry[0] < _WORDS_TTL:
            return entry[1]
        return _MISSING

    def words_put(self, guild_id: int, words: list[str]) -> None:
        self._words[guild_id] = (time.monotonic(), words)

    def words_invalidate(self, guild_id: int) -> None:
        self._words.pop(guild_id, None)

    def allowed_get(self, guild_id: int) -> Any:
        entry = self._allowed.get(guild_id)
        if entry and time.monotonic() - entry[0] < _ALLOWED_TTL:
            return entry[1]
        return _MISSING

    def allowed_put(self, guild_id: int, ids: frozenset[int]) -> None:
        self._allowed[guild_id] = (time.monotonic(), ids)

    def allowed_invalidate(self, guild_id: int) -> None:
        self._allowed.pop(guild_id, None)
