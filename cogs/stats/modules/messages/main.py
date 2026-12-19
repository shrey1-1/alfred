# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from discord.ext.commands import command, group
from bot.slug.compat import FakePerms
from bot.slug.compat import Context
from typing import Optional
import discord
from discord import Embed, Member, Message, TextChannel, Interaction

from datetime import datetime, timezone
from bot.slug.compat import COLORS

_TYPE_LABELS = {
    "text": ("Text", "messages_text"),
    "sticker": ("Sticker", "messages_sticker"),
    "gif": ("GIF", "messages_gif"),
    "emoji": ("Emoji", "messages_emoji"),
}


class MessagesMixin:
    @group(
        aliases=["m", "msg"],
        description="Show a member's message statistics. Without #channel shows a full overview.",
        invoke_without_command=True,
    )
    async def messages(
        self,
        ctx: Context,
        member: Optional[Member] = None,
        channel: Optional[TextChannel] = None,
    ) -> Message:
        member = member or ctx.author

        if channel is not None:
            stats = await self._fetch_channel_message_overview(ctx.guild.id, member.id, channel.id)
            embed = Embed(
                title=f"{member.display_name}'s messages in #{channel.name}",
                description=(
                    f"**All Time** • {stats['all_time']:,} messages\n"
                    f"**Monthly** • {stats['monthly']:,} messages\n"
                    f"**Weekly** • {stats['weekly']:,} messages\n"
                    f"**Today** • {stats['today']:,} messages"
                ),
                timestamp=datetime.now(timezone.utc),
                color=COLORS.NEUTRAL,
            )
            embed.set_author(
                name=ctx.guild.name, icon_url=ctx.guild.icon.url if ctx.guild.icon else None
            )
            embed.set_thumbnail(url=member.display_avatar.url)
            embed.set_footer(
                text=f"Requested by {ctx.author.display_name}",
                icon_url=ctx.author.display_avatar.url,
            )
            return await ctx.send(embed=embed)

        overview = await self._fetch_message_overview(ctx.guild.id, member.id)
        top_channels = await self._fetch_top_message_channels(ctx.guild.id, member.id)

        embed = Embed(
            title=f"{member.display_name}'s Messages",
            timestamp=datetime.now(timezone.utc),
            color=COLORS.NEUTRAL,
        )
        embed.set_author(
            name=ctx.guild.name, icon_url=ctx.guild.icon.url if ctx.guild.icon else None
        )
        embed.set_thumbnail(url=member.display_avatar.url)

        if top_channels:
            lines = [f"• <#{r['channel_id']}>: {int(r['total']):,} messages" for r in top_channels]
            embed.add_field(name="Top Message Channels", value="\n".join(lines), inline=False)

        embed.add_field(
            name="Messages Breakdown",
            value=(
                f"• **All Time**: {overview['all_time']:,}\n"
                f"• **Monthly**: {overview['monthly']:,}\n"
                f"• **Weekly**: {overview['weekly']:,}\n"
                f"• **Today**: {overview['today']:,}"
            ),
            inline=False,
        )

        embed.add_field(
            name="Message Types",
            value=(
                f"• **Text**: {overview['text']:,}\n"
                f"• **Sticker**: {overview['sticker']:,}\n"
                f"• **GIF**: {overview['gif']:,}\n"
                f"• **Emoji**: {overview['emoji']:,}"
            ),
            inline=False,
        )

        embed.set_footer(
            text=f"Requested by {ctx.author.display_name}",
            icon_url=ctx.author.display_avatar.url,
        )
        return await ctx.send(embed=embed)

    @messages.command(
        name="type",
        description="Show a breakdown of a specific message type (text, sticker, gif, emoji) for a member.",
        brief="text @wanderer",
    )
    async def messages_type(
        self,
        ctx: Context,
        kind: str,
        member: Optional[Member] = None,
    ) -> None:
        kind = kind.lower().rstrip("s")
        if kind not in _TYPE_LABELS:
            return await ctx.warn(f"invalid type — use one of: {', '.join(_TYPE_LABELS)}.")

        member = member or ctx.author
        label, column = _TYPE_LABELS[kind]
        stats = await self._fetch_message_type_overview(ctx.guild.id, member.id, column)

        embed = Embed(
            title=f"{member.display_name}'s {label} messages",
            description=(
                f"**All Time** • {stats['all_time']:,}\n"
                f"**Monthly** • {stats['monthly']:,}\n"
                f"**Weekly** • {stats['weekly']:,}\n"
                f"**Today** • {stats['today']:,}"
            ),
            timestamp=datetime.now(timezone.utc),
            color=COLORS.NEUTRAL,
        )
        embed.set_thumbnail(url=member.display_avatar.url)
        embed.set_footer(
            text=f"Requested by {ctx.author.display_name}",
            icon_url=ctx.author.display_avatar.url,
        )
        await ctx.send(embed=embed)

    @messages.command(
        name="leaderboard",
        description="Show the message leaderboard for this server",
        aliases=["lb"],
    )
    async def messages_leaderboard(
        self,
        ctx: Context,
    ) -> None:
        from bot.slug.period import PeriodPaginator

        async def fetcher(
            period: str,
            interaction: discord.Interaction = None,
        ):
            return await self._lb_data_fetcher(ctx, False, period)

        entries, file_factory = await fetcher("1 Month")
        paginator = PeriodPaginator(
            ctx,
            entries=entries,
            file_factory=file_factory,
            data_fetcher=fetcher,
            current_period="1 Month",
        )
        await paginator.start()

    @messages.command(
        name="daily",
        description="Show today's message leaderboard",
        aliases=["d"],
    )
    async def messages_daily(
        self,
        ctx: Context,
    ) -> None:
        from bot.slug.period import PeriodPaginator

        async def fetcher(
            period: str,
            interaction: Interaction = None,
        ):
            return await self._lb_data_fetcher(ctx, False, period)

        entries, file_factory = await fetcher("Today")
        paginator = PeriodPaginator(
            ctx,
            entries=entries,
            file_factory=file_factory,
            data_fetcher=fetcher,
            current_period="Today",
        )
        await paginator.start()

    @messages.command(
        name="add",
        brief="@wanderer 20",
        description="add messages to a user's total (cannot be negative)",
    )
    @FakePerms("manage_messages")
    async def messages_add(
        self,
        ctx: Context,
        member: Member,
        count: int,
    ) -> None:
        today_date = datetime.now(timezone.utc).date()

        await self.bot.db.execute(
            """INSERT INTO statistics.member_activity (guild_id, user_id, date, messages_sent)
            VALUES ($1, $2, $3, $4)
            ON CONFLICT (guild_id, user_id, date) DO UPDATE
            SET messages_sent = statistics.member_activity.messages_sent + $4""",
            ctx.guild.id,
            member.id,
            today_date,
            count,
        )

        await self.bot.db.execute(
            """INSERT INTO statistics.daily (guild_id, date, messages_sent)
            VALUES ($1, CURRENT_DATE, $2)
            ON CONFLICT (guild_id, date) DO UPDATE
            SET messages_sent = statistics.daily.messages_sent + $2""",
            ctx.guild.id,
            count,
        )

        await ctx.approve(
            await ctx.tr("cogs.stats.messages_add.success", count=count, member=member.mention)
        )

    @messages.command(
        name="remove",
        description="remove messages from a user's total (cannot go below 0)",
        brief="@wanderer 5",
    )
    @FakePerms("manage_messages")
    async def messages_remove(
        self,
        ctx: Context,
        member: Member,
        count: int,
    ) -> None:
        current_total = (
            await self.bot.db.fetchval(
                """SELECT SUM(messages_sent) FROM statistics.member_activity WHERE guild_id = $1 AND user_id = $2""",
                ctx.guild.id,
                member.id,
            )
            or 0
        )

        diff = max(0, current_total - count) - current_total
        today_date = datetime.now(timezone.utc).date()

        if diff != 0:
            await self.bot.db.execute(
                """INSERT INTO statistics.member_activity (guild_id, user_id, date, messages_sent)
                VALUES ($1, $2, $3, $4)
                ON CONFLICT (guild_id, user_id, date) DO UPDATE
                SET messages_sent = statistics.member_activity.messages_sent + $4""",
                ctx.guild.id,
                member.id,
                today_date,
                diff,
            )

        await ctx.approve(
            await ctx.tr("cogs.stats.messages_remove.success", count=count, member=member.mention)
        )

    @messages.command(
        name="set",
        brief="@wanderer 100",
        description="set total messages sent for a user",
    )
    @FakePerms("manage_messages")
    async def messages_set(
        self,
        ctx: Context,
        member: Member,
        count: int,
    ) -> None:
        current_total = (
            await self.bot.db.fetchval(
                """SELECT SUM(messages_sent) FROM statistics.member_activity WHERE guild_id = $1 AND user_id = $2""",
                ctx.guild.id,
                member.id,
            )
            or 0
        )

        diff = count - current_total
        today_date = datetime.now(timezone.utc).date()

        if diff != 0:
            await self.bot.db.execute(
                """INSERT INTO statistics.member_activity (guild_id, user_id, date, messages_sent)
                VALUES ($1, $2, $3, $4)
                ON CONFLICT (guild_id, user_id, date) DO UPDATE
                SET messages_sent = statistics.member_activity.messages_sent + $4""",
                ctx.guild.id,
                member.id,
                today_date,
                diff,
            )

        await ctx.approve(
            await ctx.tr("cogs.stats.messages_set.success", member=member.mention, count=count)
        )

    @messages.command(
        name="reset",
        description="reset your messages, or another member's (requires manage messages).",
        brief="@wanderer",
    )
    async def messages_reset(
        self,
        ctx: Context,
        member: Optional[Member] = None,
    ) -> None:
        target = member or ctx.author
        if target.id != ctx.author.id and not ctx.author.guild_permissions.manage_messages:
            return await ctx.error(await ctx.tr("cogs.stats.messages_reset.no_perms"))

        await self.bot.db.execute(
            """DELETE FROM statistics.member_activity
            WHERE guild_id = $1 AND user_id = $2""",
            ctx.guild.id,
            target.id,
        )
        # Alfred: the per-channel and hourly counts the /user dashboard reads, too
        for table in ("member_channel_activity", "member_hourly"):
            await self.bot.db.execute(
                f"DELETE FROM statistics.{table} WHERE guild_id = $1 AND user_id = $2",
                ctx.guild.id,
                target.id,
            )

        await ctx.approve(await ctx.tr("cogs.stats.messages_reset.success", member=target.mention))

    @messages.command(
        name="resetall",
        description="reset every member's messages for this server.",
    )
    @FakePerms("manage_guild")
    async def messages_resetall(
        self,
        ctx: Context,
    ) -> None:
        confirm = await ctx.prompt(
            title=await ctx.tr("cogs.stats.messages_resetall.title"),
            description=await ctx.tr("cogs.stats.messages_resetall.confirm"),
            user=ctx.author,
        )
        if not confirm:
            return await ctx.neutral(await ctx.tr("cogs.stats.messages_resetall.cancelled"))

        await self.bot.db.execute(
            "DELETE FROM statistics.member_activity WHERE guild_id = $1",
            ctx.guild.id,
        )
        await self.bot.db.execute(
            "DELETE FROM statistics.daily WHERE guild_id = $1",
            ctx.guild.id,
        )
        for table in ("member_channel_activity", "member_hourly"):  # Alfred: /user data
            await self.bot.db.execute(
                f"DELETE FROM statistics.{table} WHERE guild_id = $1", ctx.guild.id
            )

        await ctx.approve(await ctx.tr("cogs.stats.messages_resetall.success"))

    @messages.command(
        name="tracking",
        description="Enable or disable message activity tracking for this server.",
    )
    @FakePerms("manage_guild")
    async def messages_tracking(
        self,
        ctx: Context,
        action: str,
    ):
        action = action.lower().strip()
        if action not in ("enable", "disable"):
            return await ctx.warn(await ctx.tr("cogs.stats.messages_tracking.usage"))

        db = self.bot.db
        if action == "disable":
            await db.execute(
                "INSERT INTO statistics.guild_optout (guild_id) VALUES ($1) ON CONFLICT DO NOTHING",
                ctx.guild.id,
            )
            self._optout_guilds.add(ctx.guild.id)
            await ctx.approve(await ctx.tr("cogs.stats.messages_tracking.disabled"))
        else:
            await db.execute(
                "DELETE FROM statistics.guild_optout WHERE guild_id = $1",
                ctx.guild.id,
            )
            self._optout_guilds.discard(ctx.guild.id)
            await ctx.approve(await ctx.tr("cogs.stats.messages_tracking.enabled"))
