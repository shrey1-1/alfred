# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

from cogs.security.guardian import AntiNukeGuardian
from discord.ext import commands
from discord.ext.commands import CheckFailure, NoPrivateMessage

from cogs.security.modules._header import *
from cogs.security.guardian import invalidate_guild


class MissingAntiNukePermission(CheckFailure):
    def __init__(
        self,
        level: str,
    ) -> None:
        self.level = level
        super().__init__(f"You need **Antinuke {level.title()}** permission to run this command.")


def antinuke_owner():
    """Guild owner OR configured antinuke owner."""

    async def predicate(ctx: Context) -> bool:
        if not ctx.guild:
            raise NoPrivateMessage()
        if ctx.author.id == ctx.guild.owner_id:
            return True
        row = await ctx.bot.db.fetchrow(
            "SELECT owner_id FROM antinuke.config WHERE guild_id = $1",
            ctx.guild.id,
        )
        if row and row["owner_id"] == ctx.author.id:
            return True
        await ctx.error(await ctx.tr("cogs.security.base.antinuke_owner_required"))
        raise MissingAntiNukePermission("owner")

    predicate.permission = "antinuke_owner"
    return commands.check(predicate)


def antinuke_admin():
    """Guild owner, antinuke owner, or antinuke admin."""

    async def predicate(ctx: Context) -> bool:
        if not ctx.guild:
            raise NoPrivateMessage()
        if ctx.author.id == ctx.guild.owner_id:
            return True
        row = await ctx.bot.db.fetchrow(
            "SELECT owner_id FROM antinuke.config WHERE guild_id = $1",
            ctx.guild.id,
        )
        if row and row["owner_id"] == ctx.author.id:
            return True
        is_admin = await ctx.bot.db.fetchval(
            "SELECT 1 FROM antinuke.admins WHERE guild_id = $1 AND user_id = $2",
            ctx.guild.id,
            ctx.author.id,
        )
        if is_admin:
            return True
        await ctx.error(await ctx.tr("cogs.security.base.antinuke_admin_required"))
        raise MissingAntiNukePermission("admin")

    predicate.permission = "antinuke_admin"
    return commands.check(predicate)


class BaseSecurityMixin(MixinMeta):
    """Shared helpers for all security command mixins."""

    @property
    def guardian(self):
        if not hasattr(self, "_guardian"):
            self._guardian = AntiNukeGuardian(self.bot)
        return self._guardian

    async def _ensure_config(
        self,
        ctx: Context,
    ) -> bool:
        exists = await ctx.bot.db.fetchval(
            "SELECT 1 FROM antinuke.config WHERE guild_id = $1",
            ctx.guild.id,
        )
        if not exists:
            await ctx.warn(await ctx.tr("cogs.security.base.not_configured"))
            return False
        return True

    async def _upsert_module(
        self,
        guild_id: int,
        module: str,
        *,
        enabled: bool,
        threshold: int | None = None,
        punishment: str | None = None,
    ) -> None:
        await self.bot.db.execute(
            """
            INSERT INTO antinuke.modules (guild_id, module, enabled, threshold, punishment)
            VALUES ($1, $2, $3, COALESCE($4, 3), $5)
            ON CONFLICT (guild_id, module) DO UPDATE
                SET enabled    = EXCLUDED.enabled,
                    threshold  = COALESCE($4, antinuke.modules.threshold),
                    punishment = COALESCE($5, antinuke.modules.punishment)
            """,
            guild_id,
            module,
            enabled,
            threshold,
            punishment,
        )
        invalidate_guild(guild_id)
