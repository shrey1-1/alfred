# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from discord.ext.commands import group
from bot.slug.compat import Context
from typing import Optional
from bot.slug.period import PeriodPaginator
from discord import Embed, Member, VoiceChannel, Interaction

from datetime import datetime, timezone
from bot.slug.compat import COLORS
from bot.slug.compat import format_timespan


def _fmt(seconds: int) -> str:
    if seconds <= 0:
        return "0 seconds"
    return format_timespan(seconds)


class VoiceMixin:
    @group(
        name="vctime",
        aliases=["voicetime"],
        brief="@wanderer",
        description="Show how much time a member has spent in voice channels. Without a channel shows a full overview.",
        invoke_without_command=True,
    )
    async def vctime(
        self,
        ctx: Context,
        member: Optional[Member] = None,
        channel: Optional[VoiceChannel] = None,
    ) -> None:
        member = member or ctx.author

        if channel is not None:
            stats = await self._fetch_channel_voice_overview(ctx.guild.id, member.id, channel.id)
            embed = Embed(
                title=f"{member.display_name}'s voice time in {channel.mention}",
                description=(
                    f"**All Time** • {_fmt(stats['all_time'])}\n"
                    f"**Monthly** • {_fmt(stats['monthly'])}\n"
                    f"**Weekly** • {_fmt(stats['weekly'])}\n"
                    f"**Today** • {_fmt(stats['today'])}"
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

        overview = await self._fetch_voice_overview(ctx.guild.id, member.id)
        top_channels = await self._fetch_top_voice_channels(ctx.guild.id, member.id)

        embed = Embed(
            title=f"{member.display_name}'s Voice Time",
            timestamp=datetime.now(timezone.utc),
            color=COLORS.NEUTRAL,
        )
        embed.set_author(
            name=ctx.guild.name, icon_url=ctx.guild.icon.url if ctx.guild.icon else None
        )
        embed.set_thumbnail(url=member.display_avatar.url)

        if top_channels:
            lines = [f"• <#{r['channel_id']}>: {_fmt(int(r['total']))}" for r in top_channels]
            embed.add_field(name="Top Voice Channels", value="\n".join(lines), inline=False)

        embed.add_field(
            name="Voice Time Breakdown",
            value=(
                f"• **All Time**: {_fmt(overview['all_time'])}\n"
                f"• **Monthly**: {_fmt(overview['monthly'])}\n"
                f"• **Weekly**: {_fmt(overview['weekly'])}\n"
                f"• **Today**: {_fmt(overview['today'])}"
            ),
            inline=False,
        )

        embed.add_field(
            name="Voice Time Type (All Time)",
            value=(
                f"• **Total**: {_fmt(overview['all_time'])}\n"
                f"• **Muted**: {_fmt(overview['muted'])}\n"
                f"• **Deafened**: {_fmt(overview['deafened'])}\n"
                f"• **AFK**: {_fmt(overview['afk'])}"
            ),
            inline=False,
        )

        embed.set_footer(
            text=f"Requested by {ctx.author.display_name}",
            icon_url=ctx.author.display_avatar.url,
        )
        await ctx.send(embed=embed)

    @vctime.command(
        name="leaderboard",
        description="Show the voice activity leaderboard for this server",
        aliases=["lb"],
    )
    async def vctime_leaderboard(
        self,
        ctx: Context,
    ) -> None:
        async def fetcher(period: str, interaction: Interaction = None):
            return await self._lb_data_fetcher(ctx, True, period)

        entries, file_factory = await fetcher("All Time")
        paginator = PeriodPaginator(
            ctx,
            entries=entries,
            file_factory=file_factory,
            data_fetcher=fetcher,
            current_period="All Time",
        )
        await paginator.start()

    @vctime.command(
        name="daily",
        description="Show today's voice activity leaderboard",
        aliases=["d"],
    )
    async def vctime_daily(
        self,
        ctx: Context,
    ) -> None:
        async def fetcher(
            period: str,
            interaction: Interaction = None,
        ):
            return await self._lb_data_fetcher(ctx, True, period)

        entries, file_factory = await fetcher("Today")
        paginator = PeriodPaginator(
            ctx,
            entries=entries,
            file_factory=file_factory,
            data_fetcher=fetcher,
            current_period="Today",
        )
        await paginator.start()

    @group(
        name="vcstats",
        brief="@wanderer",
        description="Show a detailed voice-state breakdown (muted, deafened, AFK, locked/unlocked) for a member.",
        invoke_without_command=True,
    )
    async def vcstats(
        self,
        ctx: Context,
        member: Optional[Member] = None,
    ) -> None:
        member = member or ctx.author
        overview = await self._fetch_voice_overview(ctx.guild.id, member.id)

        embed = Embed(
            description=f"{member.mention} spent a total of **{_fmt(overview['all_time'])}** in voice channels!",
            timestamp=datetime.now(timezone.utc),
            color=COLORS.NEUTRAL,
        )
        embed.set_author(
            name=f"{member.display_name}'s Voice Time Stats", icon_url=member.display_avatar.url
        )
        embed.set_thumbnail(url=member.display_avatar.url)

        embed.add_field(
            name="All Time Breakdown",
            value=(
                f"• Muted: **{_fmt(overview['muted'])}**\n"
                f"• Deafened: **{_fmt(overview['deafened'])}**\n"
                f"• AFK: **{_fmt(overview['afk'])}**"
            ),
            inline=False,
        )

        embed.add_field(
            name="Daily Breakdown",
            value=(
                f"• Total: **{_fmt(overview['today'])}**\n"
                f"• Muted: **{_fmt(overview['muted_today'])}**\n"
                f"• Deafened: **{_fmt(overview['deafened_today'])}**\n"
                f"• AFK: **{_fmt(overview['afk_today'])}**"
            ),
            inline=False,
        )

        embed.add_field(
            name="Weekly Breakdown",
            value=(
                f"• Total: **{_fmt(overview['weekly'])}**\n"
                f"• Muted: **{_fmt(overview['muted_weekly'])}**\n"
                f"• Deafened: **{_fmt(overview['deafened_weekly'])}**\n"
                f"• AFK: **{_fmt(overview['afk_weekly'])}**"
            ),
            inline=False,
        )

        embed.add_field(
            name="Locked VC Breakdown",
            value=(f"• All Time: **{_fmt(overview['locked'])}**"),
            inline=True,
        )

        embed.add_field(
            name="Unlocked VC Breakdown",
            value=(f"• All Time: **{_fmt(overview['unlocked'])}**"),
            inline=True,
        )

        embed.set_footer(text=f"Requested by {ctx.author.display_name}")
        await ctx.send(embed=embed)
