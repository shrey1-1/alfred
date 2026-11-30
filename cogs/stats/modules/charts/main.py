# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from discord.ext.commands import command, group
from bot.slug.compat import FakePerms
from bot.slug.compat import Context
from typing import Union, Optional
import discord
from discord import Message, Member, TextChannel, VoiceChannel

from datetime import datetime, timezone


def _format_chart_date(d):
    if isinstance(d, datetime):
        return d.strftime("%Y-%m-%dT%H:%M:%SZ")
    elif hasattr(d, "strftime"):
        return d.strftime("%Y-%m-%d")
    return str(d)


class ChartsMixin:
    @group(
        name="chart",
        aliases=["graph"],
        description="Generate detailed activity charts.",
        invoke_without_command=True,
    )
    async def chart_cmd(
        self,
        ctx: Context,
    ) -> Message:
        await ctx.send_help(ctx.command)

    @chart_cmd.command(
        name="messages",
        aliases=["m", "msgs"],
        description="Messages chart for a channel.",
        brief="#general",
    )
    async def chart_cmd_messages(
        self,
        ctx: Context,
        channel: Optional[Union[TextChannel, VoiceChannel]] = None,
    ) -> Message:
        from bot.slug.period import PeriodPaginator

        target = channel or ctx.channel

        async def fetcher(period: str, interaction: discord.Interaction = None):
            days_map = {
                "Today": 1,
                "Last Week": 7,
                "1 Month": 30,
                "2 Months": 60,
                "Half Annual": 180,
                "Annual": 365,
            }
            lookback = days_map.get(period, 7)
            data, total_msgs, total_contribs = await self._fetch_channel_stats(
                ctx.guild.id, target.id, lookback
            )

            import aiohttp
            import io
            from bot.slug.compat import COLORS

            def format_k(num):
                if num >= 1000:
                    return f"{num / 1000:.1f}k"
                return str(num)

            payload = {
                "channel_name": target.name,
                "guild_name": ctx.guild.name,
                "total_msgs": format_k(total_msgs),
                "dates": [_format_chart_date(d["date"]) for d in data],
                "messages": [d["messages"] for d in data],
                "contributors": [d["contributors"] for d in data],
            }

            async with aiohttp.ClientSession() as session:
                async with session.post(
                    "https://api.slug.lat/api/v1/render/activity/channel", json=payload
                ) as resp:
                    if resp.status == 200:
                        img_data = await resp.read()
                        embed = discord.Embed(color=COLORS.NEUTRAL)
                        embed.set_image(url="attachment://channel_stats.png")

                        async def file_factory(_):
                            return [
                                discord.File(fp=io.BytesIO(img_data), filename="channel_stats.png")
                            ]

                        return [embed], file_factory
                    else:
                        embed = discord.Embed(
                            description="Failed to render channel chart.", color=COLORS.WARN
                        )
                        return [embed], None

        entries, file_factory = await fetcher("Last Week")
        paginator = PeriodPaginator(
            ctx,
            entries=entries,
            file_factory=file_factory,
            data_fetcher=fetcher,
            current_period="Last Week",
        )
        await paginator.start()

    @chart_cmd.command(
        name="voice",
        aliases=["v"],
        description="Voice activity chart with contributors over time.",
    )
    async def chart_cmd_voice(
        self,
        ctx: Context,
    ) -> Message:
        from bot.slug.period import PeriodPaginator

        async def fetcher(period: str, interaction: discord.Interaction = None):
            days_map = {
                "Today": 1,
                "Last Week": 7,
                "1 Month": 30,
                "2 Months": 60,
                "Half Annual": 180,
                "Annual": 365,
            }
            lookback = days_map.get(period, 7)
            chart_data = await self._fetch_voice_chart_data(ctx.guild.id, lookback)

            import aiohttp
            import io
            from bot.slug.compat import COLORS

            total_hours = chart_data["total_hours"]
            payload = {
                "title": "Voice Activity",
                "subtitle": f"{ctx.guild.name} • {period}",
                "stat_label": "TOTAL VOICE HOURS",
                "total_stat": f"{total_hours:.1f}h",
                "guild_icon": ctx.guild.icon.url
                if ctx.guild.icon
                else "https://cdn.discordapp.com/embed/avatars/0.png",
                "series": chart_data["voice_hours"],
                "dates": [_format_chart_date(d) for d in chart_data["dates"]],
            }

            async with aiohttp.ClientSession() as session:
                async with session.post(
                    "https://api.slug.lat/api/v1/render/activity/chart/overview", json=payload
                ) as resp:
                    if resp.status == 200:
                        img_data = await resp.read()
                        embed = discord.Embed(color=COLORS.NEUTRAL)
                        embed.set_image(url="attachment://voice_chart.png")

                        async def file_factory(_):
                            return [
                                discord.File(fp=io.BytesIO(img_data), filename="voice_chart.png")
                            ]

                        return [embed], file_factory
                    else:
                        embed = discord.Embed(
                            description="Failed to render voice chart.", color=COLORS.WARN
                        )
                        return [embed], None

        entries, file_factory = await fetcher("Last Week")
        paginator = PeriodPaginator(
            ctx,
            entries=entries,
            file_factory=file_factory,
            data_fetcher=fetcher,
            current_period="Last Week",
        )
        await paginator.start()

    @chart_cmd.command(
        name="status",
        aliases=["s"],
        description="Member status distribution (Online, DnD, Idle) over time.",
    )
    async def chart_cmd_status(
        self,
        ctx: Context,
    ) -> Message:
        from bot.slug.period import PeriodPaginator

        async def fetcher(period: str, interaction: discord.Interaction = None):
            days_map = {
                "Today": 1,
                "Last Week": 7,
                "1 Month": 30,
                "2 Months": 60,
                "Half Annual": 180,
                "Annual": 365,
            }
            lookback = days_map.get(period, 7)
            status_data = await self._fetch_status_chart_data(ctx.guild.id, lookback)

            import aiohttp
            import io
            from bot.slug.compat import humanize
            from bot.slug.compat import COLORS

            avg_online = (
                sum(d["online"] for d in status_data) / len(status_data) if status_data else 0
            )
            avg_idle = sum(d["idle"] for d in status_data) / len(status_data) if status_data else 0
            avg_dnd = sum(d["dnd"] for d in status_data) / len(status_data) if status_data else 0

            payload = {
                "guild_name": ctx.guild.name,
                "guild_icon": ctx.guild.icon.url
                if ctx.guild.icon
                else "https://cdn.discordapp.com/embed/avatars/0.png",
                "avg_online": humanize.intword(int(avg_online)),
                "avg_idle": humanize.intword(int(avg_idle)),
                "avg_dnd": humanize.intword(int(avg_dnd)),
                "dates": [_format_chart_date(d["date"]) for d in status_data],
                "online": [d["online"] for d in status_data],
                "idle": [d["idle"] for d in status_data],
                "dnd": [d["dnd"] for d in status_data],
            }

            async with aiohttp.ClientSession() as session:
                async with session.post(
                    "http://api.slug.lat/api/v1/render/activity/chart/status", json=payload
                ) as resp:
                    if resp.status == 200:
                        img_data = await resp.read()
                        embed = discord.Embed(color=COLORS.NEUTRAL)
                        embed.set_image(url="attachment://status_chart.png")

                        async def file_factory(_):
                            return [
                                discord.File(fp=io.BytesIO(img_data), filename="status_chart.png")
                            ]

                        return [embed], file_factory
                    else:
                        embed = discord.Embed(
                            description="Failed to render status chart.", color=COLORS.WARN
                        )
                        return [embed], None

        entries, file_factory = await fetcher("Last Week")
        paginator = PeriodPaginator(
            ctx,
            entries=entries,
            file_factory=file_factory,
            data_fetcher=fetcher,
            current_period="Last Week",
        )
        await paginator.start()

    @chart_cmd.command(
        name="joins",
        aliases=["j"],
        description="Member joins chart over time.",
    )
    async def chart_cmd_joins(
        self,
        ctx: Context,
    ) -> Message:
        from bot.slug.period import PeriodPaginator

        async def fetcher(period: str, interaction: discord.Interaction = None):
            days_map = {
                "Today": 1,
                "Last Week": 7,
                "1 Month": 30,
                "2 Months": 60,
                "Half Annual": 180,
                "Annual": 365,
            }
            lookback = days_map.get(period, 7)
            chart_data = await self._fetch_members_chart_data(ctx.guild.id, lookback)

            import aiohttp
            import io
            from bot.slug.compat import COLORS

            stats_query = await self.bot.db.fetchrow(
                """
                SELECT
                    COALESCE(SUM(CASE WHEN date = (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date THEN joins ELSE 0 END), 0) AS j_1d,
                    COALESCE(SUM(CASE WHEN date >= (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date - 6 THEN joins ELSE 0 END), 0) AS j_7d,
                    COALESCE(SUM(CASE WHEN date >= (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date - 29 THEN joins ELSE 0 END), 0) AS j_30d
                FROM statistics.daily_joins WHERE guild_id = $1
                """,
                ctx.guild.id,
            )

            payload = {
                "title": "Join Members Server Stats",
                "theme_color": "#00e5ff",
                "stats": [
                    {"label": "Today", "value": f"<strong>{stats_query['j_1d'] or 0}</strong>"},
                    {
                        "label": "Last 7 Days",
                        "value": f"<strong>{stats_query['j_7d'] or 0}</strong>",
                    },
                    {
                        "label": "Last 30 Days",
                        "value": f"<strong>{stats_query['j_30d'] or 0}</strong>",
                    },
                ],
                "dates": [_format_chart_date(d) for d in chart_data["dates"]],
                "datasets": [
                    {
                        "label": "Joins",
                        "data": chart_data["joins"],
                        "color": "#00e5ff",
                        "fill_gradient": True,
                    }
                ],
            }

            async with aiohttp.ClientSession() as session:
                async with session.post(
                    "http://api.slug.lat/api/v1/render/activity/chart/members", json=payload
                ) as resp:
                    if resp.status == 200:
                        img_data = await resp.read()
                        embed = discord.Embed(color=COLORS.NEUTRAL)
                        embed.set_image(url="attachment://joins_chart.png")

                        async def file_factory(_):
                            return [
                                discord.File(fp=io.BytesIO(img_data), filename="joins_chart.png")
                            ]

                        return [embed], file_factory
                    else:
                        embed = discord.Embed(
                            description="Failed to render joins chart.", color=COLORS.WARN
                        )
                        return [embed], None

        entries, file_factory = await fetcher("Last Week")
        paginator = PeriodPaginator(
            ctx,
            entries=entries,
            file_factory=file_factory,
            data_fetcher=fetcher,
            current_period="Last Week",
        )
        await paginator.start()

    @chart_cmd.command(
        name="leaves",
        aliases=["l"],
        description="Member leaves chart over time.",
    )
    async def chart_cmd_leaves(
        self,
        ctx: Context,
    ) -> Message:
        from bot.slug.period import PeriodPaginator

        async def fetcher(period: str, interaction: discord.Interaction = None):
            days_map = {
                "Today": 1,
                "Last Week": 7,
                "1 Month": 30,
                "2 Months": 60,
                "Half Annual": 180,
                "Annual": 365,
            }
            lookback = days_map.get(period, 7)
            chart_data = await self._fetch_members_chart_data(ctx.guild.id, lookback)

            import aiohttp
            import io
            from bot.slug.compat import COLORS

            stats_query = await self.bot.db.fetchrow(
                """
                SELECT
                    COALESCE(SUM(CASE WHEN date = (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date THEN leaves ELSE 0 END), 0) AS l_1d,
                    COALESCE(SUM(CASE WHEN date >= (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date - 6 THEN leaves ELSE 0 END), 0) AS l_7d,
                    COALESCE(SUM(CASE WHEN date >= (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date - 29 THEN leaves ELSE 0 END), 0) AS l_30d
                FROM statistics.daily_leaves WHERE guild_id = $1
                """,
                ctx.guild.id,
            )

            payload = {
                "title": "Leave Members Server Stats",
                "theme_color": "#f87171",
                "stats": [
                    {"label": "Today", "value": f"<strong>{stats_query['l_1d'] or 0}</strong>"},
                    {
                        "label": "Last 7 Days",
                        "value": f"<strong>{stats_query['l_7d'] or 0}</strong>",
                    },
                    {
                        "label": "Last 30 Days",
                        "value": f"<strong>{stats_query['l_30d'] or 0}</strong>",
                    },
                ],
                "dates": [_format_chart_date(d) for d in chart_data["dates"]],
                "datasets": [
                    {
                        "label": "Leaves",
                        "data": chart_data["leaves"],
                        "color": "#f87171",
                        "fill_gradient": True,
                    }
                ],
            }

            async with aiohttp.ClientSession() as session:
                async with session.post(
                    "http://api.slug.lat/api/v1/render/activity/chart/members", json=payload
                ) as resp:
                    if resp.status == 200:
                        img_data = await resp.read()
                        embed = discord.Embed(color=COLORS.NEUTRAL)
                        embed.set_image(url="attachment://leaves_chart.png")

                        async def file_factory(_):
                            return [
                                discord.File(fp=io.BytesIO(img_data), filename="leaves_chart.png")
                            ]

                        return [embed], file_factory
                    else:
                        embed = discord.Embed(
                            description="Failed to render leaves chart.", color=COLORS.WARN
                        )
                        return [embed], None

        entries, file_factory = await fetcher("Last Week")
        paginator = PeriodPaginator(
            ctx,
            entries=entries,
            file_factory=file_factory,
            data_fetcher=fetcher,
            current_period="Last Week",
        )
        await paginator.start()

    @chart_cmd.command(
        name="combined",
        aliases=["c"],
        description="Member joins and leaves combined chart.",
    )
    async def chart_cmd_combined(
        self,
        ctx: Context,
    ) -> Message:
        from bot.slug.period import PeriodPaginator

        async def fetcher(period: str, interaction: discord.Interaction = None):
            days_map = {
                "Today": 1,
                "Last Week": 7,
                "1 Month": 30,
                "2 Months": 60,
                "Half Annual": 180,
                "Annual": 365,
            }
            lookback = days_map.get(period, 7)
            chart_data = await self._fetch_members_chart_data(ctx.guild.id, lookback)

            import aiohttp
            import io
            from bot.slug.compat import COLORS

            sq_j = await self.bot.db.fetchrow(
                """
                SELECT
                    COALESCE(SUM(CASE WHEN date = (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date THEN joins ELSE 0 END), 0) AS j_1d,
                    COALESCE(SUM(CASE WHEN date >= (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date - 6 THEN joins ELSE 0 END), 0) AS j_7d,
                    COALESCE(SUM(CASE WHEN date >= (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date - 29 THEN joins ELSE 0 END), 0) AS j_30d
                FROM statistics.daily_joins WHERE guild_id = $1
                """,
                ctx.guild.id,
            )
            sq_l = await self.bot.db.fetchrow(
                """
                SELECT
                    COALESCE(SUM(CASE WHEN date = (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date THEN leaves ELSE 0 END), 0) AS l_1d,
                    COALESCE(SUM(CASE WHEN date >= (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date - 6 THEN leaves ELSE 0 END), 0) AS l_7d,
                    COALESCE(SUM(CASE WHEN date >= (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date - 29 THEN leaves ELSE 0 END), 0) AS l_30d
                FROM statistics.daily_leaves WHERE guild_id = $1
                """,
                ctx.guild.id,
            )

            n1 = (sq_j["j_1d"] or 0) - (sq_l["l_1d"] or 0)
            n7 = (sq_j["j_7d"] or 0) - (sq_l["l_7d"] or 0)
            n30 = (sq_j["j_30d"] or 0) - (sq_l["l_30d"] or 0)

            payload = {
                "title": "Join and Leave Members Server Stats",
                "theme_color": "#ffffff",
                "stats": [
                    {
                        "label": "Today",
                        "value": f"<strong>{'+' if n1 > 0 else ''}{n1}</strong> (+{sq_j['j_1d'] or 0}, -{sq_l['l_1d'] or 0})",
                    },
                    {
                        "label": "Last 7 Days",
                        "value": f"<strong>{'+' if n7 > 0 else ''}{n7}</strong> (+{sq_j['j_7d'] or 0}, -{sq_l['l_7d'] or 0})",
                    },
                    {
                        "label": "Last 30 Days",
                        "value": f"<strong>{'+' if n30 > 0 else ''}{n30}</strong> (+{sq_j['j_30d'] or 0}, -{sq_l['l_30d'] or 0})",
                    },
                ],
                "dates": [_format_chart_date(d) for d in chart_data["dates"]],
                "datasets": [
                    {
                        "label": "Joins",
                        "data": chart_data["joins"],
                        "color": "#4ade80",
                        "fill_gradient": True,
                    },
                    {
                        "label": "Leaves",
                        "data": chart_data["leaves"],
                        "color": "#f87171",
                        "fill_gradient": True,
                    },
                ],
            }

            async with aiohttp.ClientSession() as session:
                async with session.post(
                    "http://api.slug.lat/api/v1/render/activity/chart/members", json=payload
                ) as resp:
                    if resp.status == 200:
                        img_data = await resp.read()
                        embed = discord.Embed(color=COLORS.NEUTRAL)
                        embed.set_image(url="attachment://combined_chart.png")

                        async def file_factory(_):
                            return [
                                discord.File(fp=io.BytesIO(img_data), filename="combined_chart.png")
                            ]

                        return [embed], file_factory
                    else:
                        embed = discord.Embed(
                            description="Failed to render combined chart.", color=COLORS.WARN
                        )
                        return [embed], None

        entries, file_factory = await fetcher("Last Week")
        paginator = PeriodPaginator(
            ctx,
            entries=entries,
            file_factory=file_factory,
            data_fetcher=fetcher,
            current_period="Last Week",
        )
        await paginator.start()
