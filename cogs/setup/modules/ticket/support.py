# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

from cogs.setup.modules._header import *
from cogs.setup.modules.ticket._base import BaseTicketMixin


class TicketSupportMixin(BaseTicketMixin):
    @BaseTicketMixin.ticket.group(
        name="support",
        description="Manage the support roles for the ticket system.",
        invoke_without_command=True,
    )
    @FakePerms("manage_guild")
    async def ticket_support_cmd(
        self,
        ctx: Context,
    ):
        await ctx.send_help(ctx.command)

    @ticket_support_cmd.command(
        name="add",
        description="Add a support role to a ticket topic.",
        brief="support @SupportTeam",
    )
    @FakePerms("manage_guild")
    async def ticket_support_add(
        self,
        ctx: Context,
        topic: str,
        role: discord.Role,
    ):
        topic_row = await self.bot.db.fetchrow(
            "SELECT id FROM tickets.topics WHERE guild_id = $1 AND LOWER(name) = LOWER($2)",
            ctx.guild.id,
            topic,
        )
        if not topic_row:
            return await ctx.warn(await ctx.tr("config.ticket.topic_not_found", topic=topic))
        if await self.bot.db.fetchval(
            "SELECT 1 FROM tickets.topic_support_roles WHERE topic_id = $1 AND role_id = $2",
            topic_row["id"],
            role.id,
        ):
            return await ctx.warn(
                await ctx.tr("config.ticket.support_exists", role=role.mention, topic=topic)
            )
        await self.bot.db.execute(
            "INSERT INTO tickets.topic_support_roles (topic_id, role_id) VALUES ($1, $2)",
            topic_row["id"],
            role.id,
        )
        await ctx.approve(
            await ctx.tr("config.ticket.support_added", role=role.mention, topic=topic)
        )

    @ticket_support_cmd.command(
        name="remove",
        description="Remove a support role from a ticket topic.",
        brief="support @SupportTeam",
    )
    @FakePerms("manage_guild")
    async def ticket_support_remove(
        self,
        ctx: Context,
        topic: str,
        role: discord.Role,
    ):
        topic_row = await self.bot.db.fetchrow(
            "SELECT id FROM tickets.topics WHERE guild_id = $1 AND LOWER(name) = LOWER($2)",
            ctx.guild.id,
            topic,
        )
        if not topic_row:
            return await ctx.warn(await ctx.tr("config.ticket.topic_not_found", topic=topic))
        deleted = await self.bot.db.execute(
            "DELETE FROM tickets.topic_support_roles WHERE topic_id = $1 AND role_id = $2",
            topic_row["id"],
            role.id,
        )
        if deleted == "DELETE 0":
            return await ctx.warn(
                await ctx.tr("config.ticket.support_not_found", role=role.mention, topic=topic)
            )
        await ctx.approve(
            await ctx.tr("config.ticket.support_removed", role=role.mention, topic=topic)
        )

    @ticket_support_cmd.command(
        name="list", description="List all support roles for the ticket system."
    )
    @FakePerms("manage_guild")
    async def ticket_support_list(
        self,
        ctx: Context,
    ):
        config = await get_ticket_config(self.bot, ctx.guild.id)
        if not config or not config["support_role_ids"]:
            return await ctx.neutral(await ctx.tr("config.ticket.support_list_empty"))
        embed = discord.Embed(
            title=await ctx.tr("config.ticket.support_list_title"), color=COLORS.NEUTRAL
        )
        embed.description = " ".join(f"<@&{r}>" for r in config["support_role_ids"])
        rows = await self.bot.db.fetch(
            """SELECT tp.name AS topic, tsr.role_id FROM tickets.topic_support_roles tsr JOIN tickets.topics tp ON tp.id = tsr.topic_id WHERE tp.guild_id = $1 ORDER BY tp.name""",
            ctx.guild.id,
        )
        if rows:
            topic_map = {}
            for row in rows:
                topic_map.setdefault(row["topic"], []).append(f"<@&{row['role_id']}>")
            for topic_name, roles in topic_map.items():
                embed.add_field(name=topic_name, value=" ".join(roles), inline=False)
        await ctx.send(embed=embed)
