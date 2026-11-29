# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import discord

from cogs.setup.modules._header import *


def _fmt_interval(td: timedelta) -> str:
    total = int(td.total_seconds())
    days, rem = divmod(total, 86400)
    hours, rem = divmod(rem, 3600)
    minutes = rem // 60
    parts = []
    if days:
        parts.append(f"{days}d")
    if hours:
        parts.append(f"{hours}h")
    if minutes:
        parts.append(f"{minutes}m")
    return " ".join(parts) or "0m"


_INTERVAL = Duration(min=timedelta(minutes=5), max=timedelta(days=30))


class TimerMixin(MixinMeta):
    @group(
        name="timer",
        aliases=["timers"],
        description="Manage recurring scheduled messages.",
        brief="",
        invoke_without_command=True,
    )
    async def timer(
        self,
        ctx: Context,
    ) -> None:
        await ctx.send_help(ctx.command)

    @timer.command(
        name="add",
        description="Schedule a recurring message in a channel.",
        brief="#announcements 12h Good morning!",
    )
    @FakePerms("manage_guild")
    async def timer_add(
        self,
        ctx: Context,
        channel: discord.TextChannel,
        interval: str,
        *,
        message: str,
    ) -> None:
        td: timedelta = await _INTERVAL.convert(ctx, interval)
        count = (
            await self.bot.db.fetchval(
                "SELECT COUNT(*) FROM public.timers WHERE guild_id = $1",
                ctx.guild.id,
            )
            or 0
        )
        if count >= 10:
            return await ctx.warn(await ctx.tr("config.timer.max_reached"))
        now = datetime.now(timezone.utc)
        await self.bot.db.execute(
            """
            INSERT INTO public.timers (guild_id, channel_id, interval, message, next_run)
            VALUES ($1, $2, $3, $4, $5)
            """,
            ctx.guild.id,
            channel.id,
            int(td.total_seconds()),
            message,
            now + td,
        )
        await ctx.approve(
            await ctx.tr("config.timer.added", channel=channel.mention, interval=_fmt_interval(td))
        )

    @timer.command(
        name="list",
        description="View all active timers and their next scheduled run time.",
        brief="",
    )
    @FakePerms("manage_guild")
    async def timer_list(
        self,
        ctx: Context,
    ) -> None:
        rows = await self.bot.db.fetch(
            "SELECT id, channel_id, interval, next_run FROM public.timers WHERE guild_id = $1 ORDER BY id",
            ctx.guild.id,
        )
        if not rows:
            return await ctx.neutral(await ctx.tr("config.timer.list_empty"))
        every_label = await ctx.tr("config.timer.every_label")
        next_label = await ctx.tr("config.timer.next_label")
        lines = [
            f"`{i}.` <#{row['channel_id']}> — {every_label} **{_fmt_interval(timedelta(seconds=row['interval']))}** "
            f"({next_label} {discord.utils.format_dt(row['next_run'], 'R')})"
            for i, row in enumerate(rows, 1)
        ]
        title = await ctx.tr("config.timer.list_title")
        embeds = [
            discord.Embed(
                title=title,
                description="\n".join(chunk),
                color=COLORS.NEUTRAL,
            )
            for chunk in discord.utils.as_chunks(lines, 10)
        ]
        await Paginator(ctx, entries=embeds).start()

    @timer.command(
        name="remove",
        description="Remove a timer by its index from the list.",
        brief="1",
    )
    @FakePerms("manage_guild")
    async def timer_remove(
        self,
        ctx: Context,
        index: int,
    ) -> None:
        rows = await self.bot.db.fetch(
            "SELECT id FROM public.timers WHERE guild_id = $1 ORDER BY id",
            ctx.guild.id,
        )
        if not rows:
            return await ctx.warn(await ctx.tr("config.timer.list_empty"))
        if not 1 <= index <= len(rows):
            return await ctx.warn(await ctx.tr("config.timer.invalid_index", max=len(rows)))
        await self.bot.db.execute(
            "DELETE FROM public.timers WHERE id = $1",
            rows[index - 1]["id"],
        )
        await ctx.approve(await ctx.tr("config.timer.removed", index=index))
