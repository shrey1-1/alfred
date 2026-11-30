# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from discord import Embed
from bot.slug.compat import Paginator
from bot.slug.compat import COLORS
from discord.ext.commands import command, group
from bot.slug.compat import FakePerms
from bot.slug.compat import Context
from typing import List, Union, Optional
import discord
from discord import Embed, StageChannel, File, Member, Message, TextChannel, VoiceChannel

from datetime import datetime, timezone, timedelta


def format_k(num):
    if num >= 1_000_000:
        return f"{num / 1_000_000:.1f}M".replace(".0M", "M")
    elif num >= 1_000:
        return f"{num / 1_000:.1f}K".replace(".0K", "K")
    return str(int(num))


class ActivityMixin:
    @group(
        name="info",
        description="Show overall server statistics, including message and voice activity. Updated in real-time as you send messages or join/leave voice channels.",
        invoke_without_command=True,
    )
    async def info(
        self,
        ctx: Context,
    ) -> Message:
        stats = await self.bot.db.fetchrow(
            """
            SELECT
                (SELECT COALESCE(SUM(messages_sent), 0) FROM statistics.daily WHERE guild_id = $1 AND date >= (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date) as messages_1d,
                (SELECT COALESCE(SUM(messages_sent), 0) FROM statistics.daily WHERE guild_id = $1 AND date >= (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date - INTERVAL '6 days') as messages_7d,
                (SELECT COALESCE(SUM(messages_sent), 0) FROM statistics.daily WHERE guild_id = $1 AND date >= (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date - INTERVAL '13 days') as messages_14d,
                (SELECT COALESCE(SUM(voice_seconds), 0) FROM statistics.daily WHERE guild_id = $1 AND date >= (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date) as voice_1d_seconds,
                (SELECT COALESCE(SUM(voice_seconds), 0) FROM statistics.daily WHERE guild_id = $1 AND date >= (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date - INTERVAL '6 days') as voice_7d_seconds,
                (SELECT COALESCE(SUM(voice_seconds), 0) FROM statistics.daily WHERE guild_id = $1 AND date >= (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date - INTERVAL '13 days') as voice_14d_seconds,
                (
                    SELECT array_agg(COALESCE(messages_sent, 0) ORDER BY d.date)
                    FROM (SELECT (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date - i as date FROM generate_series(6, 0, -1) i) d
                    LEFT JOIN statistics.daily s ON s.date = d.date AND s.guild_id = $1
                ) as messages_7d_series,
                (
                    SELECT array_agg(COALESCE(voice_seconds, 0) ORDER BY d.date)
                    FROM (SELECT (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date - i as date FROM generate_series(6, 0, -1) i) d
                    LEFT JOIN statistics.daily s ON s.date = d.date AND s.guild_id = $1
                ) as voice_7d_seconds_series
            """,
            ctx.guild.id,
        )

        top_message_member = await self.bot.db.fetchrow(
            """
            SELECT m.user_id, COALESCE(mem.global_name, 'Unknown') as username, SUM(m.messages_sent) as total_messages
            FROM statistics.member_activity m
            LEFT JOIN public.members mem ON m.user_id = mem.user_id
            WHERE m.guild_id = $1
            GROUP BY m.user_id, mem.global_name
            ORDER BY total_messages DESC
            LIMIT 1
            """,
            ctx.guild.id,
        )

        top_voice_member = await self.bot.db.fetchrow(
            """
            SELECT m.user_id, COALESCE(mem.global_name, 'Unknown') as username, SUM(m.voice_seconds) as total_voice
            FROM statistics.member_activity m
            LEFT JOIN public.members mem ON m.user_id = mem.user_id
            WHERE m.guild_id = $1
            GROUP BY m.user_id, mem.global_name
            ORDER BY total_voice DESC
            LIMIT 1
            """,
            ctx.guild.id,
        )

        contributors = await self.bot.db.fetchrow(
            """
            SELECT
                COUNT(DISTINCT CASE WHEN date >= (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date THEN user_id END) as c_1d,
                COUNT(DISTINCT CASE WHEN date >= (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date - INTERVAL '6 days' THEN user_id END) as c_7d,
                COUNT(DISTINCT CASE WHEN date >= (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date - INTERVAL '13 days' THEN user_id END) as c_14d
            FROM statistics.member_activity
            WHERE guild_id = $1
            """,
            ctx.guild.id,
        )

        stats_dict = dict(stats)
        msg_1d = int(stats_dict.get("messages_1d") or 0)
        msg_7d = int(stats_dict.get("messages_7d") or 0)
        msg_14d = int(stats_dict.get("messages_14d") or 0)
        msg_series = [int(x or 0) for x in (stats_dict.get("messages_7d_series") or [])]

        v_1d = self._safe_convert_to_float(stats_dict["voice_1d_seconds"]) / 3600.0
        v_7d = self._safe_convert_to_float(stats_dict["voice_7d_seconds"]) / 3600.0
        v_14d = self._safe_convert_to_float(stats_dict["voice_14d_seconds"]) / 3600.0
        v_series = [
            self._safe_convert_to_float(x) / 3600.0
            for x in (stats_dict.get("voice_7d_seconds_series") or [])
        ]

        from bot.slug.compat import humanize
        import aiohttp
        import io

        payload = {
            "guild_name": ctx.guild.name,
            "guild_icon": ctx.guild.icon.url
            if ctx.guild.icon
            else "https://cdn.discordapp.com/embed/avatars/0.png",
            "created_on": ctx.guild.created_at.strftime("%b %d, %Y"),
            "invited_on": ctx.guild.me.joined_at.strftime("%b %d, %Y")
            if ctx.guild.me and ctx.guild.me.joined_at
            else "Unknown",
            "messages": {"d1": format_k(msg_1d), "d7": format_k(msg_7d), "d14": format_k(msg_14d)},
            "voice": {"d1": f"{v_1d:.1f}h", "d7": f"{v_7d:.1f}h", "d14": f"{v_14d:.1f}h"},
            "contributors": {
                "d1": format_k(contributors["c_1d"] if contributors else 0),
                "d7": format_k(contributors["c_7d"] if contributors else 0),
                "d14": format_k(contributors["c_14d"] if contributors else 0),
            },
            "message_chart": msg_series,
            "voice_chart": v_series,
            "dates": [
                (datetime.now() - timedelta(days=i)).strftime("%m/%d") for i in range(6, -1, -1)
            ],
            "top_members": [
                {
                    "name": top_message_member["username"] if top_message_member else "N/A",
                    "value": f"{format_k(top_message_member['total_messages'])} msgs"
                    if top_message_member
                    else "0 msgs",
                    "is_voice": False,
                },
                {
                    "name": top_voice_member["username"] if top_voice_member else "N/A",
                    "value": f"{self._safe_convert_to_float(top_voice_member['total_voice']) / 3600.0:.1f} hrs"
                    if top_voice_member
                    else "0 hrs",
                    "is_voice": True,
                },
            ],
        }

        async with aiohttp.ClientSession() as session:
            async with session.post(
                "https://api.slug.lat/api/v1/render/activity/server", json=payload
            ) as resp:
                if resp.status == 200:
                    data = await resp.read()
                    return await ctx.send(
                        file=File(fp=io.BytesIO(data), filename="server_activity.png")
                    )
                else:
                    return await ctx.send("Failed to render server activity.")

    @info.command(
        name="user",
        description="Show your message and voice activity. Updated in real-time as you send messages or join/leave voice channels.",
    )
    async def info_user(
        self,
        ctx: Context,
        user: Optional[Member] = None,
    ) -> Message:
        user = user or ctx.author

        ranks = await self.bot.db.fetchrow(
            """WITH member_stats AS (
                SELECT user_id,
                       SUM(messages_sent) as total_messages,
                       SUM(voice_seconds) as total_voice
                FROM statistics.member_activity
                WHERE guild_id = $1
                GROUP BY user_id
            ),
            ranked_stats AS (
                SELECT user_id,
                       RANK() OVER(ORDER BY total_messages DESC) as msg_rank,
                       RANK() OVER(ORDER BY total_voice DESC) as voice_rank
                FROM member_stats
            )
            SELECT msg_rank, voice_rank
            FROM ranked_stats
            WHERE user_id = $2""",
            ctx.guild.id,
            user.id,
        )

        message_rank = f"#{ranks['msg_rank']}" if ranks and ranks["msg_rank"] is not None else "N/A"
        voice_rank = (
            f"#{ranks['voice_rank']}" if ranks and ranks["voice_rank"] is not None else "N/A"
        )

        stats = await self.bot.db.fetchrow(
            """
            SELECT
                (SELECT COALESCE(SUM(messages_sent), 0) FROM statistics.member_activity WHERE guild_id = $1 AND user_id = $2 AND date >= (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date) as messages_1d,
                (SELECT COALESCE(SUM(messages_sent), 0) FROM statistics.member_activity WHERE guild_id = $1 AND user_id = $2 AND date >= (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date - INTERVAL '6 days') as messages_7d,
                (SELECT COALESCE(SUM(messages_sent), 0) FROM statistics.member_activity WHERE guild_id = $1 AND user_id = $2 AND date >= (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date - INTERVAL '13 days') as messages_14d,
                (SELECT COALESCE(SUM(voice_seconds), 0) FROM statistics.member_activity WHERE guild_id = $1 AND user_id = $2 AND date >= (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date) as voice_1d_seconds,
                (SELECT COALESCE(SUM(voice_seconds), 0) FROM statistics.member_activity WHERE guild_id = $1 AND user_id = $2 AND date >= (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date - INTERVAL '6 days') as voice_7d_seconds,
                (SELECT COALESCE(SUM(voice_seconds), 0) FROM statistics.member_activity WHERE guild_id = $1 AND user_id = $2 AND date >= (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date - INTERVAL '13 days') as voice_14d_seconds,
                (
                    SELECT array_agg(COALESCE(messages_sent, 0) ORDER BY d.date)
                    FROM (SELECT (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date - i as date FROM generate_series(6, 0, -1) i) d
                    LEFT JOIN statistics.member_activity s ON s.date = d.date AND s.guild_id = $1 AND s.user_id = $2
                ) as messages_7d_series,
                (
                    SELECT array_agg(COALESCE(voice_seconds, 0) ORDER BY d.date)
                    FROM (SELECT (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date - i as date FROM generate_series(6, 0, -1) i) d
                    LEFT JOIN statistics.member_activity s ON s.date = d.date AND s.guild_id = $1 AND s.user_id = $2
                ) as voice_7d_seconds_series
            """,
            ctx.guild.id,
            user.id,
        )

        stats_dict = dict(stats)
        msg_1d = int(stats_dict.get("messages_1d") or 0)
        msg_7d = int(stats_dict.get("messages_7d") or 0)
        msg_14d = int(stats_dict.get("messages_14d") or 0)
        msg_series = [int(x or 0) for x in (stats_dict.get("messages_7d_series") or [])]

        v_1d = self._safe_convert_to_float(stats_dict["voice_1d_seconds"]) / 3600.0
        v_7d = self._safe_convert_to_float(stats_dict["voice_7d_seconds"]) / 3600.0
        v_14d = self._safe_convert_to_float(stats_dict["voice_14d_seconds"]) / 3600.0
        v_series = [
            self._safe_convert_to_float(x) / 3600.0
            for x in (stats_dict.get("voice_7d_seconds_series") or [])
        ]

        from bot.slug.compat import humanize
        import aiohttp
        import io

        top_channels_data = await self.bot.db.fetch(
            """
            SELECT channel_id, SUM(messages_sent) as total_msgs
            FROM statistics.member_channel_activity
            WHERE guild_id = $1 AND user_id = $2
            GROUP BY channel_id
            ORDER BY total_msgs DESC
            LIMIT 2
            """,
            ctx.guild.id,
            user.id,
        )

        top_channels = []
        for row in top_channels_data:
            ch = ctx.guild.get_channel(row["channel_id"])
            if ch:
                top_channels.append(
                    {
                        "name": ch.name,
                        "value": f"{format_k(row['total_msgs'])} msgs",
                        "is_voice": isinstance(ch, VoiceChannel),
                    }
                )

        payload = {
            "username": user.name,
            "global_name": user.global_name or user.name,
            "avatar_url": user.display_avatar.url,
            "joined_on": user.joined_at.strftime("%b %d, %Y") if user.joined_at else "Unknown",
            "created_on": user.created_at.strftime("%b %d, %Y"),
            "msg_rank": message_rank.replace("#", ""),
            "voice_rank": voice_rank.replace("#", ""),
            "messages": {"d1": format_k(msg_1d), "d7": format_k(msg_7d), "d14": format_k(msg_14d)},
            "voice": {"d1": f"{v_1d:.1f}h", "d7": f"{v_7d:.1f}h", "d14": f"{v_14d:.1f}h"},
            "message_chart": msg_series,
            "voice_chart": v_series,
            "dates": [
                (datetime.now() - timedelta(days=i)).strftime("%m/%d") for i in range(6, -1, -1)
            ],
            "top_channels": top_channels,
        }

        async with aiohttp.ClientSession() as session:
            async with session.post(
                "https://api.slug.lat/api/v1/render/activity/user", json=payload
            ) as resp:
                if resp.status == 200:
                    data = await resp.read()
                    return await ctx.send(
                        file=File(fp=io.BytesIO(data), filename="user_activity.png")
                    )
                else:
                    return await ctx.send("Failed to render user activity.")

    @command(
        name="user",
        aliases=["u"],
        description="Show a user's message and voice activity.",
        brief="@wanderer",
    )
    async def user_cmd(
        self,
        ctx: Context,
        user: Optional[Member] = None,
    ) -> Message:
        await ctx.invoke(self.info_user, user=user)

    @command(
        name="me",
        description="Show your own message and voice activity stats.",
    )
    async def me_cmd(
        self,
        ctx: Context,
    ) -> Message:
        await ctx.invoke(self.info_user, user=ctx.author)

    @command(
        name="server",
        description="Show a full overview of this server's activity stats.",
    )
    async def server_cmd(
        self,
        ctx: Context,
    ) -> Message:
        return await ctx.invoke(self.info)

    @group(
        name="channel",
        aliases=["ch", "chan"],
        description="Show stats for a specific channel.",
        invoke_without_command=True,
    )
    async def channel_cmd(
        self,
        ctx: Context,
        channel: Optional[Union[TextChannel, VoiceChannel]] = None,
    ) -> Message:
        await ctx.invoke(self.channel_messages_cmd, channel=channel)

    @channel_cmd.command(
        name="messages",
        aliases=["m", "msg"],
        description="Per-channel message stats with dual-axis chart.",
        brief="#general",
    )
    async def channel_messages_cmd(
        self,
        ctx: Context,
        channel: Optional[Union[TextChannel, VoiceChannel]] = None,
    ) -> Message:
        target = channel or ctx.channel
        lookback = 14
        data, total_msgs, total_contribs = await self._fetch_channel_stats(
            ctx.guild.id, target.id, lookback
        )

        import aiohttp
        import io
        from bot.slug.compat import humanize

        payload = {
            "channel_name": target.name,
            "guild_name": ctx.guild.name,
            "total_msgs": format_k(total_msgs),
            "dates": [d["date"].strftime("%Y-%m-%d") for d in data],
            "messages": [d["messages"] for d in data],
            "contributors": [d["contributors"] for d in data],
        }

        async with aiohttp.ClientSession() as session:
            async with session.post(
                "https://api.slug.lat/api/v1/render/activity/channel", json=payload
            ) as resp:
                if resp.status == 200:
                    img_data = await resp.read()
                    return await ctx.send(
                        file=discord.File(fp=io.BytesIO(img_data), filename="channel_stats.png")
                    )
                else:
                    return await ctx.send("Failed to render channel chart.")

    @group(
        name="stats",
        invoke_without_command=True,
    )
    async def stats(
        self,
        ctx: Context,
    ) -> None:
        await ctx.send_help(ctx.command)

    @stats.command(
        name="ignore",
        brief="#spam",
        description="Ignore a channel from tracking messages and voice activity. Useful for channels like #spam or voice channels used for music bots that would skew statistics.",
    )
    @FakePerms("manage_guild")
    async def stats_ignore(
        self,
        ctx: Context,
        channel: Union[TextChannel, VoiceChannel, StageChannel],
    ) -> None:
        await self.bot.db.execute(
            """INSERT INTO statistics.ignored_channels (guild_id, channel_id) VALUES ($1, $2)
            ON CONFLICT DO NOTHING""",
            ctx.guild.id,
            channel.id,
        )
        self._ignored_channels.setdefault(ctx.guild.id, set()).add(channel.id)
        await ctx.approve(await ctx.tr("cogs.stats.ignore.added", channel=channel.mention))

    @stats.command(
        name="unignore",
        description="Stop ignoring a channel from tracking messages and voice activity.",
    )
    @FakePerms("manage_guild")
    async def stats_unignore(
        self,
        ctx: Context,
        channel: Union[TextChannel, VoiceChannel, StageChannel],
    ) -> None:
        deleted = await self.bot.db.fetchval(
            """DELETE FROM statistics.ignored_channels WHERE guild_id = $1 AND channel_id = $2 RETURNING channel_id""",
            ctx.guild.id,
            channel.id,
        )
        if not deleted:
            return await ctx.warn(
                await ctx.tr("cogs.stats.ignore.not_ignored", channel=channel.mention)
            )
        ids = self._ignored_channels.get(ctx.guild.id)
        if ids:
            ids.discard(channel.id)
        await ctx.approve(await ctx.tr("cogs.stats.ignore.removed", channel=channel.mention))

    @stats.command(
        name="ignored",
        aliases=["ignorelist"],
        description="List channels that are currently ignored from tracking messages and voice activity.",
    )
    async def stats_ignored(
        self,
        ctx: Context,
    ) -> None:
        rows = await self.bot.db.fetch(
            "SELECT channel_id FROM statistics.ignored_channels WHERE guild_id = $1",
            ctx.guild.id,
        )
        if not rows:
            return await ctx.warn(await ctx.tr("cogs.stats.ignore.none"))
        entries = [f"<#{r['channel_id']}> `({r['channel_id']})`" for r in rows]
        em = Embed(
            title=await ctx.tr("cogs.stats.ignore.list_title"),
            color=COLORS.NEUTRAL,
            timestamp=datetime.now(timezone.utc),
        )
        em.set_footer(text=await ctx.tr("cogs.stats.ignore.list_footer", count=len(rows)))
        paginator = Paginator(ctx, entries=entries, embed=em, per_page=15, counter=True)
        await paginator.start()
