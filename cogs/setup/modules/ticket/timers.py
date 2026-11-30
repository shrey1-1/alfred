# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

import asyncio

from cogs.setup.modules._header import *
from cogs.setup.modules.ticket._base import BaseTicketMixin


class TicketTimerMixin(BaseTicketMixin):
    """Background timer tasks for ticket automation."""

    async def _ticket_timer_loop(self) -> None:
        """Main timer loop — checks for expired timers every 60 seconds."""
        await self.bot.wait_until_ready()
        while not self.bot.is_closed():
            try:
                await self._process_inactivity_reminders()
                await self._process_auto_close()
                await self._process_auto_delete()
            except Exception as e:
                from bot.slug.compat import log as _log

                _log.warning("Ticket timer loop error: %s", e)
            await asyncio.sleep(60)

    async def _process_inactivity_reminders(self) -> None:
        """Send inactivity reminder messages to stale tickets."""
        rows = await self.bot.db.fetch(
            """
            SELECT o.*, t.inactivity_secs, t.inactivity_message, t.inactivity_do_once,
                   o.last_inactivity_notice_at
            FROM tickets.open o
            JOIN tickets.topics t ON t.id = o.topic_id
            WHERE o.status = 'open'
              AND t.inactivity_secs IS NOT NULL
              AND t.inactivity_secs > 0
              AND o.last_message_at IS NOT NULL
              AND EXTRACT(EPOCH FROM (NOW() - o.last_message_at)) > t.inactivity_secs
              AND (
                t.inactivity_do_once = FALSE
                OR o.last_inactivity_notice_at IS NULL
              )
              AND (
                o.last_inactivity_notice_at IS NULL
                OR EXTRACT(EPOCH FROM (NOW() - o.last_inactivity_notice_at)) > t.inactivity_secs
              )
            """
        )
        for row in rows:
            try:
                guild = self.bot.get_guild(row["guild_id"])
                if not guild:
                    continue
                channel = guild.get_channel(row["channel_id"])
                if not channel:
                    continue
                msg_code = row.get("inactivity_message")
                creator = guild.get_member(row["user_id"])
                if msg_code and creator:
                    from cogs.setup.tickets.utils import (
                        build_ticket_extras,
                        send_lifecycle_message,
                    )

                    extras = build_ticket_extras(
                        ticket_row=row,
                        channel=channel,
                        creator=creator,
                    )
                    await send_lifecycle_message(
                        self.bot, channel, guild.id, msg_code, extras, member=creator
                    )
                else:
                    creator_mention = f"<@{row['user_id']}>"
                    await channel.send(
                        f"{creator_mention} This ticket has been inactive. "
                        "Please respond or it may be closed automatically."
                    )
                await self.bot.db.execute(
                    "UPDATE tickets.open SET last_inactivity_notice_at = NOW() WHERE channel_id = $1",
                    row["channel_id"],
                )
            except Exception:
                pass

    async def _process_auto_close(self) -> None:
        """Auto-close tickets that have exceeded the auto-close timer."""
        rows = await self.bot.db.fetch(
            """
            SELECT o.*, t.auto_close_secs, t.auto_close_do_once, t.auto_close_message
            FROM tickets.open o
            JOIN tickets.topics t ON t.id = o.topic_id
            WHERE o.status = 'open'
              AND t.auto_close_secs IS NOT NULL
              AND t.auto_close_secs > 0
              AND o.last_message_at IS NOT NULL
              AND EXTRACT(EPOCH FROM (NOW() - o.last_message_at)) > t.auto_close_secs
              AND (
                t.auto_close_do_once = FALSE
                OR o.auto_closed = FALSE
                OR o.auto_closed IS NULL
              )
            """
        )
        for row in rows:
            try:
                guild = self.bot.get_guild(row["guild_id"])
                if not guild:
                    continue
                channel = guild.get_channel(row["channel_id"])
                if not channel:
                    continue
                msg_code = row.get("auto_close_message")
                if msg_code:
                    from cogs.setup.tickets.utils import (
                        build_ticket_extras,
                        send_lifecycle_message,
                    )

                    creator = guild.get_member(row["user_id"])
                    extras = build_ticket_extras(
                        ticket_row=row,
                        channel=channel,
                        creator=creator,
                    )
                    await send_lifecycle_message(
                        self.bot, channel, guild.id, msg_code, extras, member=creator
                    )
                await close_ticket(self.bot, channel, guild.me)
                await self.bot.db.execute(
                    "UPDATE tickets.open SET auto_closed = TRUE WHERE channel_id = $1",
                    row["channel_id"],
                )
            except Exception:
                pass

    async def _process_auto_delete(self) -> None:
        """Auto-delete closed tickets that have exceeded the auto-delete timer."""
        rows = await self.bot.db.fetch(
            """
            SELECT o.*, t.auto_delete_after_close_secs, t.auto_delete_message
            FROM tickets.open o
            JOIN tickets.topics t ON t.id = o.topic_id
            WHERE o.status = 'closed'
              AND t.auto_delete_after_close_secs IS NOT NULL
              AND o.closed_at IS NOT NULL
              AND EXTRACT(EPOCH FROM (NOW() - o.closed_at)) > t.auto_delete_after_close_secs
            """
        )
        for row in rows:
            try:
                guild = self.bot.get_guild(row["guild_id"])
                if not guild:
                    continue
                channel = guild.get_channel(row["channel_id"])
                if not channel:
                    await self.bot.db.execute(
                        "UPDATE tickets.open SET status = 'deleted' WHERE channel_id = $1",
                        row["channel_id"],
                    )
                    continue
                msg_code = row.get("auto_delete_message")
                if msg_code:
                    from cogs.setup.tickets.utils import (
                        build_ticket_extras,
                        send_lifecycle_message,
                    )

                    creator = guild.get_member(row["user_id"])
                    extras = build_ticket_extras(
                        ticket_row=row,
                        channel=channel,
                        creator=creator,
                    )
                    await send_lifecycle_message(
                        self.bot, channel, guild.id, msg_code, extras, member=creator
                    )
                await delete_ticket(self.bot, channel, guild.me)
            except Exception:
                pass
