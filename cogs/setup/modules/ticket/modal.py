# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

from cogs.setup.modules._header import *
from cogs.setup.modules.ticket._base import BaseTicketMixin

VALID_FIELD_TYPES = (
    "short_text",
    "long_text",
)


class TicketModalMixin(BaseTicketMixin):
    @BaseTicketMixin.ticket.group(
        name="modal",
        description="Modify modals for ticket topics.",
        invoke_without_command=True,
    )
    @FakePerms("administrator")
    async def ticket_modal(
        self,
        ctx: Context,
    ):
        await ctx.send_help(ctx.command)

    @ticket_modal.command(
        name="add",
        description="Add a modal field to a ticket topic.",
        brief="support Question Your issue",
    )
    @FakePerms("administrator")
    async def ticket_modal_add(
        self,
        ctx: Context,
        topic: str,
        name: str,
        *,
        description: str = "",
    ):
        topic_row = await self.bot.db.fetchrow(
            "SELECT id FROM tickets.topics WHERE guild_id = $1 AND LOWER(name) = LOWER($2)",
            ctx.guild.id,
            topic,
        )
        if not topic_row:
            return await ctx.warn(await ctx.tr("config.ticket.topic_not_found", topic=topic))
        count = await self.bot.db.fetchval(
            "SELECT COUNT(*) FROM tickets.topic_modals WHERE topic_id = $1",
            topic_row["id"],
        )
        if count >= 5:
            return await ctx.warn(await ctx.tr("config.ticket.modal.max_fields"))
        if await self.bot.db.fetchval(
            "SELECT 1 FROM tickets.topic_modals WHERE topic_id = $1 AND LOWER(name) = LOWER($2)",
            topic_row["id"],
            name,
        ):
            return await ctx.warn(await ctx.tr("config.ticket.modal.already_exists", name=name))
        await self.bot.db.execute(
            "INSERT INTO tickets.topic_modals (topic_id, name, description) VALUES ($1, $2, $3)",
            topic_row["id"],
            name,
            description or None,
        )
        await ctx.approve(await ctx.tr("config.ticket.modal.added", name=name, topic=topic))

    @ticket_modal.command(
        name="remove",
        description="Remove a modal field from a ticket topic.",
        brief="support Question",
    )
    @FakePerms("administrator")
    async def ticket_modal_remove(
        self,
        ctx: Context,
        topic: str,
        *,
        name: str,
    ):
        topic_row = await self.bot.db.fetchrow(
            "SELECT id FROM tickets.topics WHERE guild_id = $1 AND LOWER(name) = LOWER($2)",
            ctx.guild.id,
            topic,
        )
        if not topic_row:
            return await ctx.warn(await ctx.tr("config.ticket.topic_not_found", topic=topic))
        deleted = await self.bot.db.execute(
            "DELETE FROM tickets.topic_modals WHERE topic_id = $1 AND LOWER(name) = LOWER($2)",
            topic_row["id"],
            name,
        )
        if deleted == "DELETE 0":
            return await ctx.warn(await ctx.tr("config.ticket.modal.not_found", name=name))
        await ctx.approve(await ctx.tr("config.ticket.modal.removed", name=name, topic=topic))

    @ticket_modal.command(
        name="description",
        description="Edit the placeholder text of a modal field.",
        brief="support Question Describe your issue",
    )
    @FakePerms("administrator")
    async def ticket_modal_description(
        self,
        ctx: Context,
        topic: str,
        name: str,
        *,
        description: str,
    ):
        topic_row = await self.bot.db.fetchrow(
            "SELECT id FROM tickets.topics WHERE guild_id = $1 AND LOWER(name) = LOWER($2)",
            ctx.guild.id,
            topic,
        )
        if not topic_row:
            return await ctx.warn(await ctx.tr("config.ticket.topic_not_found", topic=topic))
        updated = await self.bot.db.execute(
            "UPDATE tickets.topic_modals SET description = $1 WHERE topic_id = $2 AND LOWER(name) = LOWER($3)",
            description,
            topic_row["id"],
            name,
        )
        if updated == "UPDATE 0":
            return await ctx.warn(await ctx.tr("config.ticket.modal.not_found", name=name))
        await ctx.approve(await ctx.tr("config.ticket.modal.description_updated", name=name))

    @ticket_modal.command(
        name="name",
        description="Rename a modal field.",
        brief="support Support Support Tickets",
    )
    @FakePerms("administrator")
    async def ticket_modal_name(
        self,
        ctx: Context,
        topic: str,
        old: str,
        *,
        new: str,
    ):
        topic_row = await self.bot.db.fetchrow(
            "SELECT id FROM tickets.topics WHERE guild_id = $1 AND LOWER(name) = LOWER($2)",
            ctx.guild.id,
            topic,
        )
        if not topic_row:
            return await ctx.warn(await ctx.tr("config.ticket.topic_not_found", topic=topic))
        updated = await self.bot.db.execute(
            "UPDATE tickets.topic_modals SET name = $1 WHERE topic_id = $2 AND LOWER(name) = LOWER($3)",
            new,
            topic_row["id"],
            old,
        )
        if updated == "UPDATE 0":
            return await ctx.warn(await ctx.tr("config.ticket.modal.not_found", name=old))
        await ctx.approve(await ctx.tr("config.ticket.modal.renamed", old=old, new=new))

    @ticket_modal.command(
        name="type",
        description="Change the type of a modal field.",
        brief="support Question short_text",
        aliases=["style"],
    )
    @FakePerms("administrator")
    async def ticket_modal_type(
        self,
        ctx: Context,
        topic: str,
        name: str,
        field_type: str,
    ):
        field_type = field_type.lower()
        if field_type == "short":
            field_type = "short_text"
        elif field_type == "paragraph":
            field_type = "long_text"

        if field_type not in VALID_FIELD_TYPES:
            types = ", ".join(f"`{t}`" for t in VALID_FIELD_TYPES)
            return await ctx.warn(await ctx.tr("config.ticket.modal.invalid_type", types=types))
        topic_row = await self.bot.db.fetchrow(
            "SELECT id FROM tickets.topics WHERE guild_id = $1 AND LOWER(name) = LOWER($2)",
            ctx.guild.id,
            topic,
        )
        if not topic_row:
            return await ctx.warn(await ctx.tr("config.ticket.topic_not_found", topic=topic))
        updated = await self.bot.db.execute(
            "UPDATE tickets.topic_modals SET field_type = $1 WHERE topic_id = $2 AND LOWER(name) = LOWER($3)",
            field_type,
            topic_row["id"],
            name,
        )
        if updated == "UPDATE 0":
            return await ctx.warn(await ctx.tr("config.ticket.modal.not_found", name=name))
        await ctx.approve(await ctx.tr("config.ticket.modal.type_set", name=name, type=field_type))

    @ticket_modal.command(
        name="toggle",
        description="Toggle a modal field on or off.",
        brief="support Question",
    )
    @FakePerms("administrator")
    async def ticket_modal_toggle(
        self,
        ctx: Context,
        topic: str,
        *,
        name: str,
    ):
        topic_row = await self.bot.db.fetchrow(
            "SELECT id FROM tickets.topics WHERE guild_id = $1 AND LOWER(name) = LOWER($2)",
            ctx.guild.id,
            topic,
        )
        if not topic_row:
            return await ctx.warn(await ctx.tr("config.ticket.topic_not_found", topic=topic))
        modal_row = await self.bot.db.fetchrow(
            "SELECT id, enabled FROM tickets.topic_modals WHERE topic_id = $1 AND LOWER(name) = LOWER($2)",
            topic_row["id"],
            name,
        )
        if not modal_row:
            return await ctx.warn(await ctx.tr("config.ticket.modal.not_found", name=name))
        new_state = not modal_row["enabled"]
        await self.bot.db.execute(
            "UPDATE tickets.topic_modals SET enabled = $1 WHERE id = $2",
            new_state,
            modal_row["id"],
        )
        state_text = await ctx.tr(
            "config.ticket.value_state_enabled"
            if new_state
            else "config.ticket.value_state_disabled"
        )
        await ctx.approve(await ctx.tr("config.ticket.modal.toggled", name=name, state=state_text))

    @ticket_modal.command(
        name="list",
        description="List all modal fields for all topics.",
    )
    @FakePerms("administrator")
    async def ticket_modal_list(
        self,
        ctx: Context,
    ):
        rows = await self.bot.db.fetch(
            """
            SELECT tp.name AS topic, tm.name, tm.field_type, tm.enabled
            FROM tickets.topic_modals tm
            JOIN tickets.topics tp ON tp.id = tm.topic_id
            WHERE tp.guild_id = $1
            ORDER BY tp.name, tm.id
            """,
            ctx.guild.id,
        )
        if not rows:
            return await ctx.neutral(await ctx.tr("config.ticket.modal.list_empty"))
        lines = [
            f"**{row['topic']}** → `{row['name']}` ({row['field_type']}) {'✅' if row['enabled'] else '❌'}"
            for row in rows
        ]
        embed = discord.Embed(
            title=await ctx.tr("config.ticket.modal.list_title"),
            description="\n".join(lines),
            color=COLORS.NEUTRAL,
        )
        await ctx.send(embed=embed)
