# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

import secrets

from cogs.setup.modules._header import *
from cogs.setup.modules.ticket._base import BaseTicketMixin


class TicketTopicMixin(BaseTicketMixin):
    @BaseTicketMixin.ticket.group(
        name="topic",
        description="Manage the ticket topics.",
        invoke_without_command=True,
    )
    @FakePerms("administrator")
    async def ticket_topic(
        self,
        ctx: Context,
    ):
        await ctx.send_help(ctx.command)

    @ticket_topic.command(name="add", description="Create a ticket topic.", brief="Support")
    @FakePerms("administrator")
    async def ticket_topic_add(
        self,
        ctx: Context,
        *,
        name: str,
    ):
        if await self.bot.db.fetchval(
            "SELECT 1 FROM tickets.topics WHERE guild_id = $1 AND LOWER(name) = LOWER($2)",
            ctx.guild.id,
            name,
        ):
            return await ctx.warn(await ctx.tr("config.ticket.topic.already_exists", name=name))
        count = await self.bot.db.fetchval(
            "SELECT COUNT(*) FROM tickets.topics WHERE guild_id = $1",
            ctx.guild.id,
        )
        if count >= 25:
            return await ctx.warn(await ctx.tr("config.ticket.topic.max_topics"))
        await self.bot.db.execute(
            "INSERT INTO tickets.topics (guild_id, name, hash) VALUES ($1, $2, $3)",
            ctx.guild.id,
            name,
            secrets.token_hex(8),
        )
        await ctx.approve(await ctx.tr("config.ticket.topic.created", name=name))

    @ticket_topic.command(name="remove", description="Delete a ticket topic.", brief="Support")
    @FakePerms("administrator")
    async def ticket_topic_remove(
        self,
        ctx: Context,
        *,
        name: str,
    ):
        confirm = await ctx.prompt(
            title=await ctx.tr("config.ticket.topic.delete_prompt_title"),
            description=await ctx.tr("config.ticket.topic.delete_prompt_description", name=name),
            user=ctx.author,
        )
        if not confirm:
            return await ctx.neutral(await ctx.tr("config.ticket.cancelled"))
        deleted = await self.bot.db.execute(
            "DELETE FROM tickets.topics WHERE guild_id = $1 AND LOWER(name) = LOWER($2)",
            ctx.guild.id,
            name,
        )
        if deleted == "DELETE 0":
            return await ctx.warn(await ctx.tr("config.ticket.topic_not_found", topic=name))
        await ctx.approve(await ctx.tr("config.ticket.topic.deleted", name=name))

    @ticket_topic.command(
        name="name",
        description="Edit a ticket topic's name.",
        brief="OldName NewName",
    )
    @FakePerms("administrator")
    async def ticket_topic_name(
        self,
        ctx: Context,
        old: str,
        *,
        new: str,
    ):
        updated = await self.bot.db.execute(
            "UPDATE tickets.topics SET name = $1 WHERE guild_id = $2 AND LOWER(name) = LOWER($3)",
            new,
            ctx.guild.id,
            old,
        )
        if updated == "UPDATE 0":
            return await ctx.warn(await ctx.tr("config.ticket.topic_not_found", topic=old))
        await ctx.approve(await ctx.tr("config.ticket.topic.renamed", old=old, new=new))

    @ticket_topic.command(
        name="description",
        description="Edit a ticket topic's description.",
        brief="support Get help from our team",
    )
    @FakePerms("administrator")
    async def ticket_topic_description(
        self,
        ctx: Context,
        name: str,
        *,
        description: str,
    ):
        updated = await self.bot.db.execute(
            "UPDATE tickets.topics SET description = $1 WHERE guild_id = $2 AND LOWER(name) = LOWER($3)",
            description,
            ctx.guild.id,
            name,
        )
        if updated == "UPDATE 0":
            return await ctx.warn(await ctx.tr("config.ticket.topic_not_found", topic=name))
        await ctx.approve(await ctx.tr("config.ticket.topic.description_updated", name=name))

    @ticket_topic.command(
        name="emoji",
        description="Edit a ticket topic's emoji.",
        brief="support 🎫",
    )
    @FakePerms("administrator")
    async def ticket_topic_emoji(
        self,
        ctx: Context,
        name: str,
        emoji: str,
    ):
        updated = await self.bot.db.execute(
            "UPDATE tickets.topics SET emoji = $1 WHERE guild_id = $2 AND LOWER(name) = LOWER($3)",
            emoji,
            ctx.guild.id,
            name,
        )
        if updated == "UPDATE 0":
            return await ctx.warn(await ctx.tr("config.ticket.topic_not_found", topic=name))
        await ctx.approve(await ctx.tr("config.ticket.topic.emoji_set", name=name, emoji=emoji))

    @ticket_topic.command(
        name="channelname",
        aliases=["cn", "cname"],
        description="Edit a ticket topic's channel name template.",
        brief="support ticket-{user}-{count}",
    )
    @FakePerms("administrator")
    async def ticket_topic_channelname(
        self,
        ctx: Context,
        name: str,
        *,
        channelname: str,
    ):
        updated = await self.bot.db.execute(
            "UPDATE tickets.topics SET channel_name = $1 WHERE guild_id = $2 AND LOWER(name) = LOWER($3)",
            channelname,
            ctx.guild.id,
            name,
        )
        if updated == "UPDATE 0":
            return await ctx.warn(await ctx.tr("config.ticket.topic_not_found", topic=name))
        await ctx.approve(
            await ctx.tr("config.ticket.topic.channelname_set", name=name, template=channelname)
        )

    @ticket_topic.command(
        name="channeltopic",
        aliases=["ct", "ctopic"],
        description="Edit a ticket topic's channel topic.",
        brief="support Support ticket for {user}",
    )
    @FakePerms("administrator")
    async def ticket_topic_channeltopic(
        self,
        ctx: Context,
        name: str,
        *,
        channeltopic: str,
    ):
        updated = await self.bot.db.execute(
            "UPDATE tickets.topics SET channel_topic = $1 WHERE guild_id = $2 AND LOWER(name) = LOWER($3)",
            channeltopic,
            ctx.guild.id,
            name,
        )
        if updated == "UPDATE 0":
            return await ctx.warn(await ctx.tr("config.ticket.topic_not_found", topic=name))
        await ctx.approve(await ctx.tr("config.ticket.topic.channeltopic_updated", name=name))

    @ticket_topic.command(
        name="status",
        description="Enable or disable a ticket topic.",
        brief="support open",
    )
    @FakePerms("administrator")
    async def ticket_topic_status(
        self,
        ctx: Context,
        name: str,
        option: str,
    ):
        if option.lower() not in ("open", "closed", "enable", "disable"):
            return await ctx.warn(await ctx.tr("config.ticket.topic.status_invalid"))
        new_status = "open" if option.lower() in ("open", "enable") else "closed"
        updated = await self.bot.db.execute(
            "UPDATE tickets.topics SET status = $1 WHERE guild_id = $2 AND LOWER(name) = LOWER($3)",
            new_status,
            ctx.guild.id,
            name,
        )
        if updated == "UPDATE 0":
            return await ctx.warn(await ctx.tr("config.ticket.topic_not_found", topic=name))
        await ctx.approve(
            await ctx.tr("config.ticket.topic.status_set", name=name, status=new_status)
        )

    @ticket_topic.command(
        name="weight",
        description="Edit a ticket topic's sort weight (higher = shown first).",
        brief="support 10",
    )
    @FakePerms("administrator")
    async def ticket_topic_weight(
        self,
        ctx: Context,
        name: str,
        weight: int,
    ):
        updated = await self.bot.db.execute(
            "UPDATE tickets.topics SET weight = $1 WHERE guild_id = $2 AND LOWER(name) = LOWER($3)",
            weight,
            ctx.guild.id,
            name,
        )
        if updated == "UPDATE 0":
            return await ctx.warn(await ctx.tr("config.ticket.topic_not_found", topic=name))
        await ctx.approve(await ctx.tr("config.ticket.topic.weight_set", name=name, weight=weight))

    @ticket_topic.command(
        name="naming",
        aliases=["pattern", "channelpattern"],
        description="Set the channel naming pattern for a ticket topic.",
        brief="support ticket-{user}-{number}",
    )
    @FakePerms("administrator")
    async def ticket_topic_naming(
        self,
        ctx: Context,
        name: str,
        *,
        pattern: str,
    ):
        updated = await self.bot.db.execute(
            "UPDATE tickets.topics SET naming_pattern = $1 WHERE guild_id = $2 AND LOWER(name) = LOWER($3)",
            pattern,
            ctx.guild.id,
            name,
        )
        if updated == "UPDATE 0":
            return await ctx.warn(await ctx.tr("config.ticket.topic_not_found", topic=name))
        await ctx.approve(
            await ctx.tr("config.ticket.topic.naming_set", name=name, pattern=pattern)
        )

    @ticket_topic.command(
        name="closed",
        aliases=["closedcategory", "closedcat"],
        description="Set the category tickets move to when closed (per topic).",
        brief="support Closed Tickets",
    )
    @FakePerms("administrator")
    async def ticket_topic_closed(
        self,
        ctx: Context,
        name: str,
        *,
        category: discord.CategoryChannel,
    ):
        topic_row = await self.bot.db.fetchrow(
            "SELECT id FROM tickets.topics WHERE guild_id = $1 AND LOWER(name) = LOWER($2)",
            ctx.guild.id,
            name,
        )
        if not topic_row:
            return await ctx.warn(await ctx.tr("config.ticket.topic_not_found", topic=name))
        await self.bot.db.execute(
            "UPDATE tickets.topics SET closed_category_id = $1 WHERE id = $2",
            category.id,
            topic_row["id"],
        )
        await ctx.approve(
            await ctx.tr("config.ticket.topic.closed_set", name=name, category=category.name)
        )

    @ticket_topic.command(
        name="claimeffect",
        aliases=["claim-effect", "claimfx"],
        description="Set what happens to the channel when a staff member claims a ticket.",
        brief="support hide",
    )
    @FakePerms("administrator")
    async def ticket_topic_claimeffect(
        self,
        ctx: Context,
        name: str,
        effect: str,
    ):
        valid = ("none", "hide", "rename")
        if effect.lower() not in valid:
            return await ctx.warn(
                await ctx.tr(
                    "config.ticket.topic.claimeffect_invalid",
                    options=", ".join(f"`{v}`" for v in valid),
                )
            )
        updated = await self.bot.db.execute(
            "UPDATE tickets.topics SET claim_effect = $1 WHERE guild_id = $2 AND LOWER(name) = LOWER($3)",
            effect.lower(),
            ctx.guild.id,
            name,
        )
        if updated == "UPDATE 0":
            return await ctx.warn(await ctx.tr("config.ticket.topic_not_found", topic=name))
        await ctx.approve(
            await ctx.tr("config.ticket.topic.claimeffect_set", name=name, effect=effect.lower())
        )

    @ticket_topic.command(
        name="permissions",
        aliases=["perms"],
        description="Set close/delete permissions for a ticket topic.",
        brief="support close support delete admin",
    )
    @FakePerms("administrator")
    async def ticket_topic_permissions(
        self,
        ctx: Context,
        name: str,
        close: str,
        delete: str,
    ):
        valid = ("support", "everyone", "admin")
        if close.lower() not in valid or delete.lower() not in valid:
            return await ctx.warn(
                await ctx.tr(
                    "config.ticket.topic.permissions_invalid",
                    options=", ".join(f"`{v}`" for v in valid),
                )
            )
        updated = await self.bot.db.execute(
            "UPDATE tickets.topics SET close_permission = $1, delete_permission = $2 "
            "WHERE guild_id = $3 AND LOWER(name) = LOWER($4)",
            close.lower(),
            delete.lower(),
            ctx.guild.id,
            name,
        )
        if updated == "UPDATE 0":
            return await ctx.warn(await ctx.tr("config.ticket.topic_not_found", topic=name))
        await ctx.approve(
            await ctx.tr(
                "config.ticket.topic.permissions_set",
                name=name,
                close=close.lower(),
                delete=delete.lower(),
            )
        )

    @ticket_topic.command(
        name="formanswers",
        aliases=["form-answers", "showform"],
        description="Toggle whether form answers are shown in the ticket channel.",
        brief="support",
    )
    @FakePerms("administrator")
    async def ticket_topic_formanswers(
        self,
        ctx: Context,
        name: str,
    ):
        current = await self.bot.db.fetchval(
            "SELECT show_form_answers FROM tickets.topics WHERE guild_id = $1 AND LOWER(name) = LOWER($2)",
            ctx.guild.id,
            name,
        )
        if current is None:
            return await ctx.warn(await ctx.tr("config.ticket.topic_not_found", topic=name))
        new_val = not current
        await self.bot.db.execute(
            "UPDATE tickets.topics SET show_form_answers = $1 WHERE guild_id = $2 AND LOWER(name) = LOWER($3)",
            new_val,
            ctx.guild.id,
            name,
        )
        state = await ctx.tr(
            "config.ticket.value_state_enabled" if new_val else "config.ticket.value_state_disabled"
        )
        await ctx.approve(
            await ctx.tr("config.ticket.topic.formanswers_set", name=name, state=state)
        )

    @ticket_topic.group(
        name="admin",
        description="Manage per-topic admin roles.",
        invoke_without_command=True,
    )
    @FakePerms("administrator")
    async def ticket_topic_admin(self, ctx: Context):
        await ctx.send_help(ctx.command)

    @ticket_topic_admin.command(
        name="add", description="Add an admin role to a topic.", brief="support @Managers"
    )
    @FakePerms("administrator")
    async def ticket_topic_admin_add(self, ctx: Context, name: str, *, role: discord.Role):
        topic_row = await self.bot.db.fetchrow(
            "SELECT id, admin_role_ids FROM tickets.topics WHERE guild_id = $1 AND LOWER(name) = LOWER($2)",
            ctx.guild.id,
            name,
        )
        if not topic_row:
            return await ctx.warn(await ctx.tr("config.ticket.topic_not_found", topic=name))
        ids = list(topic_row["admin_role_ids"] or [])
        if role.id in ids:
            return await ctx.warn(
                await ctx.tr("config.ticket.topic.admin_exists", role=role.mention, name=name)
            )
        ids.append(role.id)
        await self.bot.db.execute(
            "UPDATE tickets.topics SET admin_role_ids = $1 WHERE id = $2",
            ids,
            topic_row["id"],
        )
        await ctx.approve(
            await ctx.tr("config.ticket.topic.admin_added", role=role.mention, name=name)
        )

    @ticket_topic_admin.command(
        name="remove", description="Remove an admin role from a topic.", brief="support @Managers"
    )
    @FakePerms("administrator")
    async def ticket_topic_admin_remove(self, ctx: Context, name: str, *, role: discord.Role):
        topic_row = await self.bot.db.fetchrow(
            "SELECT id, admin_role_ids FROM tickets.topics WHERE guild_id = $1 AND LOWER(name) = LOWER($2)",
            ctx.guild.id,
            name,
        )
        if not topic_row:
            return await ctx.warn(await ctx.tr("config.ticket.topic_not_found", topic=name))
        ids = [r for r in (topic_row["admin_role_ids"] or []) if r != role.id]
        await self.bot.db.execute(
            "UPDATE tickets.topics SET admin_role_ids = $1 WHERE id = $2",
            ids,
            topic_row["id"],
        )
        await ctx.approve(
            await ctx.tr("config.ticket.topic.admin_removed", role=role.mention, name=name)
        )
