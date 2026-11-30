# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

from cogs.setup.modules._header import *
from cogs.setup.modules.ticket._base import BaseTicketMixin


class TicketClaimMixin(BaseTicketMixin):
    @BaseTicketMixin.ticket.command(name="claim", description="Claim the current ticket.")
    @ticket_support()
    @in_ticket()
    async def ticket_claim(
        self,
        ctx: Context,
    ):
        ticket = await get_ticket(self.bot, ctx.channel.id)
        if ticket["user_id"] == ctx.author.id:
            return await ctx.warn(await ctx.tr("config.ticket.cant_claim_own"))
        if ticket["claimed_by"]:
            return await ctx.warn(
                await ctx.tr("config.ticket.already_claimed", user=f"<@{ticket['claimed_by']}>")
            )
        config = await get_ticket_config(self.bot, ctx.guild.id)
        if not config or not config["claiming_enabled"]:
            return await ctx.warn(await ctx.tr("config.ticket.claiming_off"))
        await self.bot.db.execute(
            "UPDATE tickets.open SET claimed_by = $1 WHERE channel_id = $2",
            ctx.author.id,
            ctx.channel.id,
        )
        topic_row = None
        if ticket.get("topic_id"):
            topic_row = await self.bot.db.fetchrow(
                "SELECT * FROM tickets.topics WHERE id = $1", ticket["topic_id"]
            )
        from cogs.setup.tickets.utils import apply_claim_actions

        await apply_claim_actions(
            self.bot, ctx.channel, ctx.author, ticket, config, topic_row, is_claiming=True
        )
        await ctx.approve(await ctx.tr("config.ticket.claimed", user=ctx.author.mention))

    @BaseTicketMixin.ticket.command(name="unclaim", description="Unclaim the current ticket.")
    @ticket_support()
    @in_ticket()
    async def ticket_unclaim(
        self,
        ctx: Context,
    ):
        ticket = await get_ticket(self.bot, ctx.channel.id)
        if not ticket["claimed_by"]:
            return await ctx.warn(await ctx.tr("config.ticket.not_claimed"))
        if ticket["claimed_by"] != ctx.author.id and not ctx.author.guild_permissions.administrator:
            return await ctx.warn(await ctx.tr("config.ticket.not_your_claim"))
        await self.bot.db.execute(
            "UPDATE tickets.open SET claimed_by = NULL WHERE channel_id = $1",
            ctx.channel.id,
        )
        topic_row = None
        if ticket.get("topic_id"):
            topic_row = await self.bot.db.fetchrow(
                "SELECT * FROM tickets.topics WHERE id = $1", ticket["topic_id"]
            )
        config = await get_ticket_config(self.bot, ctx.guild.id)
        from cogs.setup.tickets.utils import apply_claim_actions

        await apply_claim_actions(
            self.bot, ctx.channel, ctx.author, ticket, config, topic_row, is_claiming=False
        )
        await ctx.approve(await ctx.tr("config.ticket.unclaimed"))

    @BaseTicketMixin.ticket.group(
        name="claiming",
        description="Configure the ticket claiming system.",
        invoke_without_command=True,
    )
    @FakePerms("manage_guild")
    async def ticket_claiming(
        self,
        ctx: Context,
    ):
        await ctx.send_help(ctx.command)

    @ticket_claiming.command(name="enable", description="Enable the ticket claiming system.")
    @FakePerms("manage_guild")
    async def ticket_claiming_enable(
        self,
        ctx: Context,
    ):
        await self.bot.db.execute(
            """INSERT INTO tickets.config (guild_id, claiming_enabled) VALUES ($1, TRUE) ON CONFLICT (guild_id) DO UPDATE SET claiming_enabled = TRUE""",
            ctx.guild.id,
        )
        await ctx.approve(await ctx.tr("config.ticket.claiming_enabled"))

    @ticket_claiming.command(name="disable", description="Disable the ticket claiming system.")
    @FakePerms("manage_guild")
    async def ticket_claiming_disable(
        self,
        ctx: Context,
    ):
        await self.bot.db.execute(
            """INSERT INTO tickets.config (guild_id, claiming_enabled) VALUES ($1, FALSE) ON CONFLICT (guild_id) DO UPDATE SET claiming_enabled = FALSE""",
            ctx.guild.id,
        )
        await ctx.approve(await ctx.tr("config.ticket.claiming_disabled"))

    @ticket_claiming.command(
        name="private", description="Set the ticket claiming system to private."
    )
    @FakePerms("manage_guild")
    async def ticket_claiming_private(
        self,
        ctx: Context,
    ):
        await self.bot.db.execute(
            """INSERT INTO tickets.config (guild_id, claiming_public) VALUES ($1, FALSE) ON CONFLICT (guild_id) DO UPDATE SET claiming_public = FALSE""",
            ctx.guild.id,
        )
        await ctx.approve(await ctx.tr("config.ticket.claiming_private"))

    @ticket_claiming.command(name="public", description="Set the ticket claiming system to public.")
    @FakePerms("manage_guild")
    async def ticket_claiming_public(
        self,
        ctx: Context,
    ):
        await self.bot.db.execute(
            """INSERT INTO tickets.config (guild_id, claiming_public) VALUES ($1, TRUE) ON CONFLICT (guild_id) DO UPDATE SET claiming_public = TRUE""",
            ctx.guild.id,
        )
        await ctx.approve(await ctx.tr("config.ticket.claiming_public"))
