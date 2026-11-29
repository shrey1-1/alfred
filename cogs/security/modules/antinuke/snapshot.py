# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

import asyncio
import json

import discord

from bot.slug.compat import resolve_locale, tr
from cogs.security.modules._base.main import antinuke_admin
from cogs.security.modules._header import *  # noqa: F401,F403


class RoleSnapshotMixin(MixinMeta):
    """Freezes the role order.

    Reordering is the one role change the audit log reports without naming what
    moved, so the other antinuke role modules cannot cover it. A saved snapshot
    of every position lets an unauthorised reorder be put back exactly.
    """

    _snapshot_locks: dict[int, asyncio.Lock] = {}

    def _snapshot_lock(
        self,
        guild_id: int,
    ) -> asyncio.Lock:
        return self._snapshot_locks.setdefault(guild_id, asyncio.Lock())

    async def _snapshot_row(
        self,
        guild_id: int,
    ):
        return await self.bot.db.fetchrow(
            "SELECT * FROM antinuke.role_snapshots WHERE guild_id = $1",
            guild_id,
        )

    async def _store_snapshot(
        self,
        guild: discord.Guild,
        saved_by: int,
    ) -> int:
        positions = {str(role.id): role.position for role in guild.roles if not role.is_default()}
        await self.bot.db.execute(
            """
            INSERT INTO antinuke.role_snapshots (guild_id, positions, saved_by, saved_at)
            VALUES ($1, $2::jsonb, $3, NOW())
            ON CONFLICT (guild_id) DO UPDATE
                SET positions = EXCLUDED.positions,
                    saved_by = EXCLUDED.saved_by,
                    saved_at = NOW()
            """,
            guild.id,
            json.dumps(positions),
            saved_by,
        )
        return len(positions)

    async def _snapshot_log(
        self,
        guild: discord.Guild,
        row,
        actor: discord.abc.User | None,
        moved: list[str],
        restored: bool,
    ) -> None:
        channel_id = row.get("log_channel_id") if row else None
        if not channel_id:
            return
        channel = guild.get_channel(channel_id)
        if not isinstance(channel, discord.TextChannel):
            return

        locale = await resolve_locale(self.bot, guild_id=guild.id)

        key = "log_reverted" if restored else "log_changed"
        unknown = await tr(f"cogs.security.snapshot.log_unknown", locale=locale)
        embed = discord.Embed(
            title=await tr(f"cogs.security.snapshot.{key}", locale=locale),
            color=COLORS.WARN if restored else COLORS.NEUTRAL,
            timestamp=discord.utils.utcnow(),
        )
        actor_line = f"{actor.mention} (`{actor.id}`)" if actor else unknown
        action_key = "log_action_restored" if restored else "log_action_allowed"
        embed.description = "\n".join(
            [
                await tr("cogs.security.snapshot.log_actor", locale=locale, actor=actor_line),
                await tr(
                    "cogs.security.snapshot.log_moved",
                    locale=locale,
                    roles=", ".join(moved[:10]) or unknown,
                ),
                await tr(f"cogs.security.snapshot.{action_key}", locale=locale),
            ]
        )
        with suppress(discord.HTTPException):
            await channel.send(embed=embed)

    async def handle_role_position_change(
        self,
        before: discord.Role,
        after: discord.Role,
    ) -> None:
        if before.position == after.position:
            return

        guild = after.guild
        row = await self._snapshot_row(guild.id)
        if not row or not row["enabled"] or not row["positions"]:
            return

        lock = self._snapshot_lock(guild.id)
        if lock.locked():
            return

        async with lock:
            await asyncio.sleep(1.5)

            actor = None
            with suppress(discord.HTTPException, discord.Forbidden):
                async for entry in guild.audit_logs(
                    limit=5, action=discord.AuditLogAction.role_update
                ):
                    if entry.target and entry.target.id == after.id:
                        actor = entry.user
                        break

            if actor and actor.id in (guild.owner_id, self.bot.user.id):
                return

            if actor:
                member = guild.get_member(actor.id)
                role_ids = [r.id for r in member.roles] if member else []
                (
                    is_whitelisted,
                    _,
                    is_admin,
                ) = await self.guardian.an_cache.actor_check(  # Alfred: slug referenced a bot.an_cache that never existed
                    guild.id,
                    actor.id,
                    role_ids,
                    db=self.bot.db,
                    module="roleposition",
                )
                if is_whitelisted or is_admin:
                    await self._snapshot_log(guild, row, actor, [after.name], restored=False)
                    return

            positions = row["positions"]
            if isinstance(positions, str):
                positions = json.loads(positions)

            wanted: dict[discord.Role, int] = {}
            moved: list[str] = []
            for raw_id, position in positions.items():
                role = guild.get_role(int(raw_id))
                if role is None or role.is_default() or role >= guild.me.top_role:
                    continue
                if role.position != position:
                    wanted[role] = position
                    moved.append(role.mention)

            if not wanted:
                return

            try:
                await guild.edit_role_positions(
                    positions=wanted,
                    reason="Antinuke: restoring the saved role order",
                )
            except discord.HTTPException as exc:
                log.warning("[snapshot] restore failed in %s: %s", guild.id, exc)
                return

            await self._snapshot_log(guild, row, actor, moved, restored=True)

    @group(
        name="snapshot",
        description="Freeze the role order so only permitted members can reorder roles.",
        invoke_without_command=True,
    )
    @antinuke_admin()
    async def snapshot(
        self,
        ctx: Context,
    ) -> None:
        await ctx.send_help(ctx.command)

    @snapshot.command(
        name="status",
        description="Show the saved role snapshot and who can reorder roles.",
    )
    @antinuke_admin()
    async def snapshot_status(
        self,
        ctx: Context,
    ) -> None:
        row = await self._snapshot_row(ctx.guild.id)
        if not row:
            return await ctx.warn(
                await ctx.tr("cogs.security.snapshot.not_saved", prefix=ctx.clean_prefix)
            )

        positions = row["positions"]
        if isinstance(positions, str):
            positions = json.loads(positions)

        channel = ctx.guild.get_channel(row["log_channel_id"]) if row["log_channel_id"] else None
        saved_by = ctx.guild.get_member(row["saved_by"]) if row["saved_by"] else None
        toggled_by = ctx.guild.get_member(row["toggled_by"]) if row["toggled_by"] else None

        state = await ctx.tr(
            "cogs.security.snapshot.status_enabled"
            if row["enabled"]
            else "cogs.security.snapshot.status_disabled"
        )
        none_text = await ctx.tr("cogs.security.snapshot.status_none")

        embed = Embed(
            color=COLORS.NEUTRAL,
            title=await ctx.tr("cogs.security.snapshot.status_title"),
        )
        lines = [
            await ctx.tr("cogs.security.snapshot.status_state", state=f"**{state}**"),
            await ctx.tr(
                "cogs.security.snapshot.status_log_channel",
                channel=channel.mention if channel else none_text,
            ),
            await ctx.tr("cogs.security.snapshot.status_roles", count=len(positions)),
        ]
        if saved_by and row["saved_at"]:
            lines.append(
                await ctx.tr(
                    "cogs.security.snapshot.status_saved_by",
                    user=saved_by.mention,
                    when=format_dt(row["saved_at"], style="R"),
                )
            )
        if toggled_by and row["toggled_at"]:
            lines.append(
                await ctx.tr(
                    "cogs.security.snapshot.status_toggled_by",
                    user=toggled_by.mention,
                    when=format_dt(row["toggled_at"], style="R"),
                )
            )

        embed.description = "\n".join(lines)
        embed.add_field(
            name=await ctx.tr("cogs.security.snapshot.status_restriction"),
            value=await ctx.tr(
                "cogs.security.snapshot.status_restriction_value",
                owner=ctx.guild.owner.mention if ctx.guild.owner else none_text,
            ),
            inline=False,
        )
        await ctx.send(embed=embed)

    @snapshot.command(
        name="save",
        description="Save the current role order as the snapshot to restore to.",
    )
    @antinuke_admin()
    async def snapshot_save(
        self,
        ctx: Context,
    ) -> None:
        saved = await self._store_snapshot(ctx.guild, ctx.author.id)
        await ctx.approve(await ctx.tr("cogs.security.snapshot.saved", count=f"**{saved}**"))

    @snapshot.command(
        name="enable",
        description="Start reverting role reorders that are not permitted.",
        aliases=["on"],
    )
    @antinuke_admin()
    async def snapshot_enable(
        self,
        ctx: Context,
    ) -> None:
        row = await self._snapshot_row(ctx.guild.id)
        if not row or not row["positions"] or row["positions"] == {}:
            await self._store_snapshot(ctx.guild, ctx.author.id)

        await self.bot.db.execute(
            """
            INSERT INTO antinuke.role_snapshots (guild_id, enabled, toggled_by, toggled_at)
            VALUES ($1, TRUE, $2, NOW())
            ON CONFLICT (guild_id) DO UPDATE
                SET enabled = TRUE, toggled_by = EXCLUDED.toggled_by, toggled_at = NOW()
            """,
            ctx.guild.id,
            ctx.author.id,
        )
        await ctx.approve(await ctx.tr("cogs.security.snapshot.enabled"))

    @snapshot.command(
        name="disable",
        description="Stop reverting role reorders.",
        aliases=["off"],
    )
    @antinuke_admin()
    async def snapshot_disable(
        self,
        ctx: Context,
    ) -> None:
        await self.bot.db.execute(
            """
            INSERT INTO antinuke.role_snapshots (guild_id, enabled, toggled_by, toggled_at)
            VALUES ($1, FALSE, $2, NOW())
            ON CONFLICT (guild_id) DO UPDATE
                SET enabled = FALSE, toggled_by = EXCLUDED.toggled_by, toggled_at = NOW()
            """,
            ctx.guild.id,
            ctx.author.id,
        )
        await ctx.approve(await ctx.tr("cogs.security.snapshot.disabled"))

    @snapshot.command(
        name="logs",
        description="Send snapshot activity to a channel. Run without a channel to disable.",
        brief="#snap-logs",
    )
    @antinuke_admin()
    async def snapshot_logs(
        self,
        ctx: Context,
        *,
        channel: Optional[discord.TextChannel] = None,
    ) -> None:
        await self.bot.db.execute(
            """
            INSERT INTO antinuke.role_snapshots (guild_id, log_channel_id)
            VALUES ($1, $2)
            ON CONFLICT (guild_id) DO UPDATE SET log_channel_id = EXCLUDED.log_channel_id
            """,
            ctx.guild.id,
            channel.id if channel else None,
        )
        if channel is None:
            return await ctx.approve(await ctx.tr("cogs.security.snapshot.logs_removed"))
        await ctx.approve(await ctx.tr("cogs.security.snapshot.logs_set", channel=channel.mention))
