# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

import asyncio
import time
from datetime import timedelta
from typing import Optional

from cogs.security.modules._header import *
from cogs.security.modules._base import BaseSecurityMixin

_CFG_TTL = 30.0
_MISSING = object()


class AntiRaidHelpers(BaseSecurityMixin):
    _ar_cfg: dict[int, tuple[float, object]] = {}
    _ar_mods: dict[int, tuple[float, object]] = {}
    _ar_joins: dict[int, list[float]] = {}
    _ar_active: set[int] = set()
    _ar_locks: dict[int, asyncio.Lock] = {}

    def _ar_guild_lock(self, guild_id: int) -> asyncio.Lock:
        if guild_id not in self._ar_locks:
            self._ar_locks[guild_id] = asyncio.Lock()
        return self._ar_locks[guild_id]

    def _ar_invalidate(self, guild_id: int) -> None:
        self._ar_cfg.pop(guild_id, None)
        self._ar_mods.pop(guild_id, None)

    async def _ar_get_cfg(self, guild_id: int) -> Optional[dict]:
        cached = self._ar_cfg.get(guild_id, _MISSING)
        if cached is not _MISSING:
            ts, data = cached
            if time.monotonic() - ts < _CFG_TTL:
                return data
        row = await self.bot.db.fetchrow(
            "SELECT * FROM antiraid.config WHERE guild_id = $1",
            guild_id,
        )
        result = dict(row) if row else None
        self._ar_cfg[guild_id] = (time.monotonic(), result)
        return result

    async def _ar_get_mods(self, guild_id: int) -> dict[str, dict]:
        cached = self._ar_mods.get(guild_id, _MISSING)
        if cached is not _MISSING:
            ts, data = cached
            if time.monotonic() - ts < _CFG_TTL:
                return data
        rows = await self.bot.db.fetch(
            "SELECT * FROM antiraid.modules WHERE guild_id = $1",
            guild_id,
        )
        result = {r["module"]: dict(r) for r in rows}
        self._ar_mods[guild_id] = (time.monotonic(), result)
        return result

    async def _ar_punish(self, member: Member, action: str) -> None:
        with suppress(HTTPException):
            if action == "ban":
                await member.ban(reason="antiraid: automated action")
            elif action == "kick":
                await member.kick(reason="antiraid: automated action")
            elif action == "mute":
                await member.timeout(
                    timedelta(hours=1),
                    reason="antiraid: automated action",
                )

    async def _ar_lock_guild(self, guild: Guild) -> None:
        perms = guild.default_role.permissions
        perms.update(send_messages=False)
        with suppress(HTTPException):
            await guild.default_role.edit(
                permissions=perms,
                reason="antiraid: raid lock",
            )

    async def _ar_check_massjoin(
        self,
        member: Member,
        mod: Optional[dict],
    ) -> None:
        if not mod or not mod["enabled"]:
            return

        guild_id = member.guild.id
        threshold = mod["threshold"]
        window = 5.0

        now = time.monotonic()
        joins = self._ar_joins.get(guild_id, [])
        joins = [t for t in joins if now - t < window]
        joins.append(now)
        self._ar_joins[guild_id] = joins

        if len(joins) < threshold:
            return

        was_active = guild_id in self._ar_active
        self._ar_active.add(guild_id)

        if mod["punish"]:
            await self._ar_punish(member, mod["action"])
        if mod["lock_guild"] and not was_active:
            await self._ar_lock_guild(member.guild)

    async def _ar_check_noavatar(
        self,
        member: Member,
        mod: Optional[dict],
    ) -> None:
        if not mod or not mod["enabled"]:
            return
        if member.avatar is not None:
            return
        if mod["punish"]:
            await self._ar_punish(member, mod["action"])

    async def _ar_check_age(
        self,
        member: Member,
        mod: Optional[dict],
    ) -> None:
        if not mod or not mod["enabled"]:
            return
        age_days = (utcnow() - member.created_at).days
        threshold = mod["threshold"]
        if age_days < threshold and mod["punish"]:
            await self._ar_punish(member, mod["action"])

    async def _ar_get_join_filter(self, guild_id: int, type_: str) -> Optional[dict]:
        row = await self.bot.db.fetchrow(
            "SELECT * FROM antiraid.join_filters WHERE guild_id = $1 AND type = $2",
            guild_id,
            type_,
        )
        return dict(row) if row else None

    async def _ar_check_advert_name(self, member: Member, mod: Optional[dict]) -> None:
        if not mod or not mod["enabled"]:
            return
        import re

        INVITE_PATTERN = re.compile(r"discord\.gg/|discord\.com/invite/", re.IGNORECASE)
        if INVITE_PATTERN.search(member.name) or INVITE_PATTERN.search(member.display_name):
            await self._ar_punish(member, mod["action"])

    async def _ar_check_username_filter(self, member: Member, mod: Optional[dict]) -> None:
        if not mod or not mod["enabled"]:
            return
        patterns = mod.get("patterns") or []
        name = member.name.lower()
        display = member.display_name.lower()
        for entry in patterns:
            if isinstance(entry, dict):
                p = str(entry.get("pattern", "")).lower()
                t = str(entry.get("type", "contains"))
            elif isinstance(entry, str):
                p = entry.lower()
                t = "contains"
            else:
                continue

            if not p:
                continue

            matched = False
            if t == "exact":
                matched = name == p or display == p
            elif t == "startswith":
                matched = name.startswith(p) or display.startswith(p)
            elif t == "endswith":
                matched = name.endswith(p) or display.endswith(p)
            else:
                matched = p in name or p in display
            if matched:
                await self._ar_punish(member, mod["action"])
                return

    async def _ar_check_unverified_bot(self, member: Member, mod: Optional[dict]) -> None:
        if not mod or not mod["enabled"]:
            return
        if not member.bot:
            return
        if not member.public_flags.verified_bot:
            await self._ar_punish(member, mod["action"])
