# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

from discord.ext.commands import check, CheckFailure
from bot.slug.compat import Context
from bot.slug.compat import MissingFakePermission


def ticket_support():
    async def predicate(ctx: Context):
        from cogs.setup.tickets.utils import is_ticket_support

        ticket = await ctx.bot.db.fetchrow(
            "SELECT topic_id FROM tickets.open WHERE channel_id = $1",
            ctx.channel.id,
        )
        topic_id = ticket["topic_id"] if ticket else None
        if await is_ticket_support(ctx.bot, ctx.guild, ctx.author, topic_id):
            return True
        raise MissingFakePermission("ticket_support")

    predicate.permission = "ticket_support"
    return check(predicate)


def in_ticket():
    async def predicate(ctx: Context):
        from cogs.setup.tickets.utils import is_ticket_channel

        if not await is_ticket_channel(ctx.bot, ctx.channel.id):
            await ctx.error("This command can only be used inside a ticket channel.")
            raise CheckFailure("not a ticket channel")
        return True

    return check(predicate)


def ticket_participant():
    async def predicate(ctx: Context):
        from cogs.setup.tickets.utils import is_ticket_support

        ticket = await ctx.bot.db.fetchrow(
            "SELECT user_id, topic_id, claimed_by FROM tickets.open WHERE channel_id = $1",
            ctx.channel.id,
        )
        topic_id = ticket["topic_id"] if ticket else None
        if await is_ticket_support(ctx.bot, ctx.guild, ctx.author, topic_id):
            return True
        if ticket:
            if ctx.author.id == ticket["user_id"] or ctx.author.id == ticket["claimed_by"]:
                return True

        raise MissingFakePermission("ticket_support")

    predicate.permission = "ticket_support"
    return check(predicate)
