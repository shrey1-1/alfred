# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

from cogs.setup.modules._header import *
from cogs.setup.modules.ticket._base import BaseTicketMixin


class TicketAdminMixin(BaseTicketMixin):
    @BaseTicketMixin.ticket.group(
        name="admin",
        description="Manage ticket admins.",
        invoke_without_command=True,
    )
    @FakePerms("administrator")
    async def ticket_admin(
        self,
        ctx: Context,
    ):
        await ctx.send_help(ctx.command)

    @ticket_admin.command(
        name="add", description="Give a user ticket admin permissions.", brief="@wanderer"
    )
    @FakePerms("administrator")
    async def ticket_admin_add(
        self,
        ctx: Context,
        member: discord.Member,
    ):
        if await self.bot.db.fetchval(
            "SELECT 1 FROM tickets.admins WHERE guild_id = $1 AND user_id = $2",
            ctx.guild.id,
            member.id,
        ):
            return await ctx.warn(await ctx.tr("config.ticket.admin_exists", member=member.mention))
        await self.bot.db.execute(
            "INSERT INTO tickets.admins (guild_id, user_id) VALUES ($1, $2)",
            ctx.guild.id,
            member.id,
        )
        await ctx.approve(await ctx.tr("config.ticket.admin_added", member=member.mention))

    @ticket_admin.command(
        name="remove", description="Remove a user's ticket admin permissions.", brief="@wanderer"
    )
    @FakePerms("administrator")
    async def ticket_admin_remove(
        self,
        ctx: Context,
        member: discord.Member,
    ):
        deleted = await self.bot.db.execute(
            "DELETE FROM tickets.admins WHERE guild_id = $1 AND user_id = $2",
            ctx.guild.id,
            member.id,
        )
        if deleted == "DELETE 0":
            return await ctx.warn(
                await ctx.tr("config.ticket.admin_not_found", member=member.mention)
            )
        await ctx.approve(await ctx.tr("config.ticket.admin_removed", member=member.mention))

    @BaseTicketMixin.ticket.command(
        name="admins",
        description="View ticket admins on your server.",
    )
    @FakePerms("administrator")
    async def ticket_admins(
        self,
        ctx: Context,
    ):
        rows = await self.bot.db.fetch(
            "SELECT user_id FROM tickets.admins WHERE guild_id = $1",
            ctx.guild.id,
        )
        if not rows:
            return await ctx.neutral(await ctx.tr("config.ticket.admins_empty"))
        lines = [f"<@{row['user_id']}> (`{row['user_id']}`)" for row in rows]
        embed = discord.Embed(
            title=await ctx.tr("config.ticket.admins_title"),
            description="\n".join(lines),
            color=COLORS.NEUTRAL,
        )
        await ctx.send(embed=embed)
