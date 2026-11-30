# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from discord.ext.commands import command
from bot.slug.compat import Context
import discord
from discord import Interaction
import aiohttp
import io
from bot.slug.compat import Slug
from bot.slug.period import PeriodSelect, PeriodPaginator
from discord.ui import Button
from bot.slug.compat import COLORS

from typing import TYPE_CHECKING


class LeaderboardMixin:
    bot: "Slug"

    if TYPE_CHECKING:
        bot: Slug

    async def _lb_data_fetcher(self, ctx: Context, is_voice: bool, period: str):
        interval = PeriodSelect.get_interval(period)
        col = "voice_seconds" if is_voice else "messages_sent"
        label_text = "Voice Time" if is_voice else "Messages"

        if period == "All Time":
            where_clause = "WHERE guild_id = $1"
        else:
            where_clause = f"WHERE guild_id = $1 AND date > (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date - INTERVAL '{interval}'"

        records = await self.bot.db.fetch(
            f"""
            SELECT user_id, SUM({col}) AS total,
            ROW_NUMBER() OVER(ORDER BY SUM({col}) DESC) as ranking
            FROM statistics.member_activity
            {where_clause}
            GROUP BY user_id HAVING SUM({col}) > 0
            ORDER BY total DESC
        """,
            ctx.guild.id,
        )

        if not records:
            embed = discord.Embed(
                description="No data found for this period.", color=COLORS.NEUTRAL
            )
            return [embed], None

        your_idx = None
        for row in records:
            if row["user_id"] == ctx.author.id:
                your_idx = row["ranking"]
                break

        author_rank_text = f"#{your_idx}" if your_idx else "N/A"

        per_page = 5
        total_pages = max(1, (len(records) + per_page - 1) // per_page)

        async def file_factory(page_index: int):
            start = page_index * per_page
            chunk = records[start : start + per_page]
            users_data = []
            for row in chunk:
                member = ctx.guild.get_member(row["user_id"])
                if not member:
                    try:
                        member = self.bot.get_user(row["user_id"]) or await self.bot.fetch_user(
                            row["user_id"]
                        )
                    except:
                        pass

                raw = int(row["total"] or 0)
                if is_voice:
                    from bot.slug.compat import format_timespan

                    val = format_timespan(raw)
                else:
                    val = f"{raw:,}"

                users_data.append(
                    {
                        "rank": row["ranking"],
                        "avatar_url": member.display_avatar.url
                        if member
                        else "https://cdn.discordapp.com/embed/avatars/0.png",
                        "username": member.name if member else f"User {row['user_id']}",
                        "details": f"@{member.name}" if member else str(row["user_id"]),
                        "value": val,
                        "label": label_text,
                    }
                )

            payload = {
                "title": "Voice Leaderboard" if is_voice else "Message Leaderboard",
                "subtitle": f"Top members • {period}",
                "footer": "Statistics",
                "users": users_data,
            }

            async with aiohttp.ClientSession() as session:
                async with session.post(
                    "https://api.slug.lat/api/v1/render/activity/leaderboard", json=payload
                ) as resp:
                    if resp.status == 200:
                        data = await resp.read()
                        return [discord.File(fp=io.BytesIO(data), filename="leaderboard.png")]
            return []

        embeds = []
        for i in range(total_pages):
            embed = discord.Embed(
                title=f"{'Voice' if is_voice else 'Messages'} — {ctx.guild.name}",
                color=COLORS.NEUTRAL,
            )
            embed.set_image(url="attachment://leaderboard.png")
            embed.set_footer(text=f"Your Server Rank: {author_rank_text}")
            embeds.append(embed)

        return embeds, file_factory

    @command(
        name="rankings",
        aliases=["rnk"],
        description="Show top message and voice contributors in this server.",
    )
    async def top_cmd(
        self,
        ctx: Context,
    ):
        async def fetcher(
            period: str,
            interaction: Interaction = None,
        ):
            is_voice = (self._current_mode == "voice") if hasattr(self, "_current_mode") else False
            return await self._lb_data_fetcher(ctx, is_voice, period)

        self._current_mode = "messages"
        entries, file_factory = await fetcher("All Time")

        paginator = PeriodPaginator(
            ctx,
            entries=entries,
            file_factory=file_factory,
            data_fetcher=fetcher,
            current_period="All Time",
        )

        msg_btn = Button(
            label="Messages", style=discord.ButtonStyle.primary, custom_id="msg", disabled=True
        )
        voice_btn = Button(label="Voice", style=discord.ButtonStyle.secondary, custom_id="voice")

        async def on_msg(interaction):
            self._current_mode = "messages"
            await paginator.handle_button_click(interaction, "msg")

        async def on_voice(interaction):
            self._current_mode = "voice"
            await paginator.handle_button_click(interaction, "voice")

        msg_btn.callback = on_msg
        voice_btn.callback = on_voice

        paginator.response_buttons = [msg_btn, voice_btn]
        for btn in paginator.response_buttons:
            btn.row = 2
            paginator.add_item(btn)

        await paginator.start()
