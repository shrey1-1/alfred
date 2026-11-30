# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

from cogs.setup.modules._header import *
from cogs.setup.modules.ticket._base import BaseTicketMixin


class TicketEventsMixin(BaseTicketMixin):
    @commands.Cog.listener()
    async def on_member_remove(self, member: discord.Member) -> None:
        """Close tickets if close_on_leave is enabled for the option."""
        rows = await self.bot.db.fetch(
            """
            SELECT o.channel_id, o.guild_id
            FROM tickets.open o
            JOIN tickets.topics t ON t.id = o.topic_id
            WHERE o.guild_id = $1
              AND o.user_id = $2
              AND o.status = 'open'
              AND t.close_on_leave = TRUE
            """,
            member.guild.id,
            member.id,
        )
        for row in rows:
            try:
                channel = member.guild.get_channel(row["channel_id"])
                if not channel:
                    continue
                await close_ticket(
                    self.bot,
                    channel,
                    member.guild.me,
                )
            except Exception:
                pass

    @commands.Cog.listener()
    async def on_guild_channel_delete(self, channel: discord.abc.GuildChannel) -> None:
        """Mark ticket as deleted if the channel is manually deleted."""
        if not isinstance(channel, discord.TextChannel):
            return
        row = await self.bot.db.fetchrow(
            "SELECT id FROM tickets.open WHERE channel_id = $1 AND status NOT IN ('deleted')",
            channel.id,
        )
        if not row:
            return
        await self.bot.db.execute(
            "UPDATE tickets.open SET status = 'deleted', closed_at = NOW() WHERE channel_id = $1",
            channel.id,
        )
