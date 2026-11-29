# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

from typing import TYPE_CHECKING, Optional

import discord

from cogs.setup.modules.boosterrole.models import _MISSING, BoosterRoleCache

if TYPE_CHECKING:
    from bot.slug.compat import Context
    from bot.slug.compat import Slug


class BoosterRoleHelpers(BoosterRoleCache):
    async def _br_config(self, guild_id: int):
        cached = self.cfg_get(guild_id)
        if cached is not _MISSING:
            return cached
        row = await self.bot.db.fetchrow(
            "SELECT enabled, base_role_id, role_limit, share_enabled, share_limit"
            " FROM boosterrole.config WHERE guild_id = $1",
            guild_id,
        )
        self.cfg_put(guild_id, row)
        return row

    async def _br_is_eligible(self, ctx: Context) -> bool:
        if ctx.author.premium_since:
            return True
        allowed = self.allowed_get(ctx.guild.id)
        if allowed is _MISSING:
            rows = await self.bot.db.fetch(
                "SELECT user_id FROM boosterrole.allowed_users WHERE guild_id = $1",
                ctx.guild.id,
            )
            allowed = frozenset(r["user_id"] for r in rows)
            self.allowed_put(ctx.guild.id, allowed)
        return ctx.author.id in allowed

    async def _br_get_role(self, ctx: Context) -> Optional[discord.Role]:
        cached = self.role_get(ctx.guild.id, ctx.author.id)
        if cached is not _MISSING:
            return ctx.guild.get_role(cached) if cached is not None else None
        row = await self.bot.db.fetchrow(
            "SELECT role_id FROM boosterrole.roles WHERE guild_id = $1 AND user_id = $2",
            ctx.guild.id,
            ctx.author.id,
        )
        role_id: Optional[int] = row["role_id"] if row else None
        self.role_put(ctx.guild.id, ctx.author.id, role_id)
        return ctx.guild.get_role(role_id) if role_id else None

    async def _br_check_words(self, guild_id: int, name: str) -> Optional[str]:
        words = self.words_get(guild_id)
        if words is _MISSING:
            rows = await self.bot.db.fetch(
                "SELECT word FROM boosterrole.blacklisted_words WHERE guild_id = $1",
                guild_id,
            )
            words = [r["word"] for r in rows]
            self.words_put(guild_id, words)
        for word in words:
            if word.lower() in name.lower():
                return word
        return None
