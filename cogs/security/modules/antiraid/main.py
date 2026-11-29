# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

from typing import Optional

from cogs.security.modules._header import *  # noqa: F401,F403
from cogs.security.modules._base.main import (
    antinuke_admin,
    antinuke_owner,
)
from cogs.security.modules.antiraid.helpers import AntiRaidHelpers
from cogs.security.modules.antiraid.models import (
    AdvertNameFlags,
    AgeCheckFlags,
    MassJoinFlags,
    NoAvatarFlags,
    UnverifiedBotFlags,
    UsernameFilterFlags,
)

_MODULE_LABELS: dict[str, str] = {
    "massjoin": "Mass Bot Raids",
    "noavatar": "Punish Default PFPs",
    "age": "Punish New Accounts",
}


class AntiRaidMixin(AntiRaidHelpers):
    @group(
        name="antiraid",
        aliases=[
            "joingate",
            "raidmode",
        ],
        description="View the antiraid configuration for this server.",
        brief="",
        invoke_without_command=True,
    )
    @antinuke_admin()
    async def antiraid(self, ctx: Context) -> None:
        await ctx.invoke(self.antiraid_config)

    @antiraid.command(
        name="setup",
        description="Enable the antiraid system on your server.",
        brief="",
    )
    @antinuke_owner()
    async def antiraid_setup(self, ctx: Context) -> None:
        await self.bot.db.execute(
            """
            INSERT INTO antiraid.config (guild_id, enabled)
            VALUES ($1, TRUE)
            ON CONFLICT (guild_id) DO UPDATE
                SET enabled = TRUE
            """,
            ctx.guild.id,
        )
        self._ar_invalidate(ctx.guild.id)
        await ctx.approve(await ctx.tr("cogs.security.antiraid.enabled"))

    @antiraid.command(
        name="disable",
        description="Disable the antiraid system on your server.",
        brief="",
    )
    @antinuke_owner()
    async def antiraid_disable(self, ctx: Context) -> None:
        await self.bot.db.execute(
            "UPDATE antiraid.config SET enabled = FALSE WHERE guild_id = $1",
            ctx.guild.id,
        )
        self._ar_invalidate(ctx.guild.id)
        self._ar_active.discard(ctx.guild.id)
        await ctx.approve(await ctx.tr("cogs.security.antiraid.disabled"))

    @antiraid.command(
        name="massjoin",
        description="Configure mass join detection.",
        brief="on --threshold 5 --do kick --lock false --punish true",
    )
    @antinuke_admin()
    async def antiraid_massjoin(
        self,
        ctx: Context,
        toggle: Literal["on", "off"],
        *,
        flags: MassJoinFlags,
    ) -> None:
        await self._ar_upsert_module(
            ctx,
            "massjoin",
            toggle,
            threshold=flags.threshold,
            action=flags.do,
            lock_guild=flags.lock,
            punish=flags.punish,
        )

    @antiraid.command(
        name="noavatar",
        description="Kick or ban members with no profile picture.",
        brief="on --do kick --punish true",
    )
    @antinuke_admin()
    async def antiraid_noavatar(
        self,
        ctx: Context,
        toggle: Literal["on", "off"],
        *,
        flags: NoAvatarFlags,
    ) -> None:
        await self._ar_upsert_module(
            ctx,
            "noavatar",
            toggle,
            action=flags.do,
            punish=flags.punish,
        )

    @antiraid.command(
        name="age",
        description="Kick or ban accounts that are too new.",
        brief="on --threshold 7 --do kick --punish true",
    )
    @antinuke_admin()
    async def antiraid_age(
        self,
        ctx: Context,
        toggle: Literal["on", "off"],
        *,
        flags: AgeCheckFlags,
    ) -> None:
        await self._ar_upsert_module(
            ctx,
            "age",
            toggle,
            threshold=flags.threshold,
            action=flags.do,
            punish=flags.punish,
        )

    @antiraid.command(
        name="advertname",
        description="Kick/ban members with Discord invite links in their username.",
    )
    @antinuke_admin()
    async def antiraid_advertname(
        self, ctx: Context, toggle: Literal["on", "off"], *, flags: AdvertNameFlags
    ) -> None:
        enabled = toggle == "on"
        await self.bot.db.execute(
            "INSERT INTO antiraid.join_filters (guild_id, type, enabled, action) VALUES ($1, 'advert_name', $2, COALESCE($3, 'kick')) "
            "ON CONFLICT (guild_id, type) DO UPDATE SET enabled=EXCLUDED.enabled, action=COALESCE($3, antiraid.join_filters.action)",
            ctx.guild.id,
            enabled,
            flags.do,
        )
        self._ar_invalidate(ctx.guild.id)
        status = "enabled" if enabled else "disabled"
        await ctx.approve(f"Advertising username filter {status}.")

    @antiraid.command(
        name="unverifiedbot", description="Kick/ban unverified bots that join the server."
    )
    @antinuke_admin()
    async def antiraid_unverifiedbot(
        self, ctx: Context, toggle: Literal["on", "off"], *, flags: UnverifiedBotFlags
    ) -> None:
        enabled = toggle == "on"
        await self.bot.db.execute(
            "INSERT INTO antiraid.join_filters (guild_id, type, enabled, action) VALUES ($1, 'unverified_bot', $2, COALESCE($3, 'kick')) "
            "ON CONFLICT (guild_id, type) DO UPDATE SET enabled=EXCLUDED.enabled, action=COALESCE($3, antiraid.join_filters.action)",
            ctx.guild.id,
            enabled,
            flags.do,
        )
        status = "enabled" if enabled else "disabled"
        await ctx.approve(f"Unverified bot filter {status}.")

    @antiraid.command(
        name="usernamefilter", description="Filter members by username patterns on join."
    )
    @antinuke_admin()
    async def antiraid_usernamefilter(
        self, ctx: Context, toggle: Literal["on", "off"], *, flags: UsernameFilterFlags
    ) -> None:
        enabled = toggle == "on"
        existing = (
            await self.bot.db.fetchval(
                "SELECT patterns FROM antiraid.join_filters WHERE guild_id = $1 AND type = 'username_filter'",
                ctx.guild.id,
            )
            or []
        )
        patterns = list(existing)
        if flags.add:
            parts = flags.add.split(":", 1)
            pat = parts[0].strip()
            typ = parts[1].strip() if len(parts) > 1 else "contains"
            if not any(e["pattern"] == pat for e in patterns):
                patterns.append({"pattern": pat, "type": typ})
        if flags.remove:
            patterns = [e for e in patterns if e["pattern"] != flags.remove]
        await self.bot.db.execute(
            "INSERT INTO antiraid.join_filters (guild_id, type, enabled, action, patterns) VALUES ($1, 'username_filter', $2, COALESCE($3, 'kick'), $4::jsonb) "
            "ON CONFLICT (guild_id, type) DO UPDATE SET enabled=EXCLUDED.enabled, action=COALESCE($3, antiraid.join_filters.action), patterns=EXCLUDED.patterns",
            ctx.guild.id,
            enabled,
            flags.do,
            patterns,
        )
        status = "enabled" if enabled else "disabled"
        await ctx.approve(f"Username filter {status}. {len(patterns)} pattern(s) configured.")

    @antiraid.command(
        name="config",
        description="View the antiraid configuration.",
        brief="",
    )
    @antinuke_admin()
    async def antiraid_config(self, ctx: Context) -> None:
        cfg = await self._ar_get_cfg(ctx.guild.id)
        mods = await self._ar_get_mods(ctx.guild.id)

        if not cfg:
            return await ctx.neutral(await ctx.tr("cogs.security.antiraid.not_configured"))

        raid_state = (
            await ctx.tr("cogs.security.antiraid.raid_active", emoji=EMOJIS.CONTEXT.APPROVE)
            if ctx.guild.id in self._ar_active
            else await ctx.tr("cogs.security.antiraid.raid_safe", emoji=EMOJIS.CONTEXT.APPROVE)
        )

        mod_lines = []
        for key, label in _MODULE_LABELS.items():
            mod = mods.get(key)
            emoji = EMOJIS.CONTEXT.APPROVE if (mod and mod["enabled"]) else EMOJIS.CONTEXT.DENY
            mod_lines.append(f"{emoji} **{label}**")

        embed = Embed(color=COLORS.NEUTRAL)
        embed.set_author(
            name="Antiraid settings",
            icon_url=ctx.guild.icon.url if ctx.guild.icon else None,
        )
        embed.description = await ctx.tr("cogs.security.antiraid.raid_state", state=raid_state)
        embed.add_field(
            name=await ctx.tr("cogs.security.antiraid.modules_field"),
            value="\n".join(mod_lines),
            inline=False,
        )
        await ctx.send(embed=embed)

    async def _ar_upsert_module(
        self,
        ctx: Context,
        module: str,
        toggle: str,
        *,
        threshold: Optional[int] = None,
        action: Optional[str] = None,
        lock_guild: Optional[bool] = None,
        punish: Optional[bool] = None,
    ) -> None:
        cfg = await self._ar_get_cfg(ctx.guild.id)
        if not cfg:
            return await ctx.warn(await ctx.tr("cogs.security.antiraid.setup_required"))

        enabled = toggle == "on"
        await self.bot.db.execute(
            """
            INSERT INTO antiraid.modules
                (guild_id, module, enabled, threshold, action, lock_guild, punish)
            VALUES ($1, $2, $3,
                COALESCE($4, 5),
                COALESCE($5, 'kick'),
                COALESCE($6, FALSE),
                COALESCE($7, TRUE))
            ON CONFLICT (guild_id, module) DO UPDATE
                SET enabled    = EXCLUDED.enabled,
                    threshold  = COALESCE($4, antiraid.modules.threshold),
                    action     = COALESCE($5, antiraid.modules.action),
                    lock_guild = COALESCE($6, antiraid.modules.lock_guild),
                    punish     = COALESCE($7, antiraid.modules.punish)
            """,
            ctx.guild.id,
            module,
            enabled,
            threshold,
            action,
            lock_guild,
            punish,
        )
        self._ar_invalidate(ctx.guild.id)

        label = _MODULE_LABELS[module]
        state = "enabled" if enabled else "disabled"
        await ctx.approve(
            await ctx.tr("cogs.security.antiraid.protection_toggle", label=label, state=state)
        )
