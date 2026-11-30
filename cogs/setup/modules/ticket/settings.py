# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

from cogs.setup.modules._header import *
from cogs.setup.modules.ticket._base import BaseTicketMixin


class TicketSettingsMixin(BaseTicketMixin):
    @BaseTicketMixin.ticket.group(
        name="settings",
        description="Configure the ticket system.",
        invoke_without_command=True,
    )
    @FakePerms("manage_guild")
    async def ticket_settings(
        self,
        ctx: Context,
    ):
        await ctx.send_help(ctx.command)

    @ticket_settings.command(
        name="category",
        description="Configure the category where tickets should open.",
        brief="support Open Tickets",
    )
    @FakePerms("manage_guild")
    async def ticket_settings_category(
        self,
        ctx: Context,
        topic: str,
        *,
        category: discord.CategoryChannel,
    ):
        topic_row = await self.bot.db.fetchrow(
            "SELECT id FROM tickets.topics WHERE guild_id = $1 AND LOWER(name) = LOWER($2)",
            ctx.guild.id,
            topic,
        )
        if not topic_row:
            return await ctx.warn(
                await ctx.tr("config.ticket.settings.topic_not_found_hint", topic=topic)
            )
        await self.bot.db.execute(
            "UPDATE tickets.topics SET category_id = $1 WHERE id = $2",
            category.id,
            topic_row["id"],
        )
        await ctx.approve(
            await ctx.tr("config.ticket.settings.category_set", topic=topic, name=category.name)
        )

    @ticket_settings.command(
        name="global",
        description="Set the global default category for tickets without a topic category.",
        brief="Open Tickets",
    )
    @FakePerms("manage_guild")
    async def ticket_settings_global(
        self,
        ctx: Context,
        *,
        category: discord.CategoryChannel,
    ):
        await self.bot.db.execute(
            """INSERT INTO tickets.config (guild_id, category_id) VALUES ($1, $2) ON CONFLICT (guild_id) DO UPDATE SET category_id = EXCLUDED.category_id""",
            ctx.guild.id,
            category.id,
        )
        await ctx.approve(
            await ctx.tr("config.ticket.settings.global_category_set", name=category.name)
        )

    @ticket_settings.command(
        name="closed",
        description="Configure the category for closed tickets.",
        brief="Closed Tickets",
    )
    @FakePerms("manage_guild")
    async def ticket_settings_closed(
        self,
        ctx: Context,
        *,
        category: discord.CategoryChannel,
    ):
        await self.bot.db.execute(
            """INSERT INTO tickets.config (guild_id, closed_category_id) VALUES ($1, $2) ON CONFLICT (guild_id) DO UPDATE SET closed_category_id = EXCLUDED.closed_category_id""",
            ctx.guild.id,
            category.id,
        )
        await ctx.approve(
            await ctx.tr("config.ticket.settings.closed_category_set", name=category.name)
        )

    @ticket_settings.command(
        name="counting",
        description="Enable or disable the ticket counting system.",
        brief="enable",
    )
    @FakePerms("manage_guild")
    async def ticket_settings_counting(
        self,
        ctx: Context,
        option: str,
    ):
        if option.lower() not in ("enable", "disable", "on", "off", "true", "false"):
            return await ctx.warn(await ctx.tr("config.ticket.settings.option_invalid"))
        enabled = option.lower() in ("enable", "on", "true")
        await self.bot.db.execute(
            """INSERT INTO tickets.config (guild_id, counting_enabled) VALUES ($1, $2) ON CONFLICT (guild_id) DO UPDATE SET counting_enabled = EXCLUDED.counting_enabled""",
            ctx.guild.id,
            enabled,
        )
        state = await ctx.tr(
            "config.ticket.value_state_enabled" if enabled else "config.ticket.value_state_disabled"
        )
        await ctx.approve(await ctx.tr("config.ticket.settings.counting_set", state=state))

    @ticket_settings.command(
        name="claiming",
        description="Enable or disable the ticket claiming system.",
        brief="enable",
    )
    @FakePerms("manage_guild")
    async def ticket_settings_claiming(
        self,
        ctx: Context,
        option: str,
    ):
        if option.lower() not in ("enable", "disable", "on", "off", "true", "false"):
            return await ctx.warn(await ctx.tr("config.ticket.settings.option_invalid"))
        enabled = option.lower() in ("enable", "on", "true")
        await self.bot.db.execute(
            """INSERT INTO tickets.config (guild_id, claiming_enabled) VALUES ($1, $2) ON CONFLICT (guild_id) DO UPDATE SET claiming_enabled = EXCLUDED.claiming_enabled""",
            ctx.guild.id,
            enabled,
        )
        state = await ctx.tr(
            "config.ticket.value_state_enabled" if enabled else "config.ticket.value_state_disabled"
        )
        await ctx.approve(await ctx.tr("config.ticket.settings.claiming_set", state=state))

    @ticket_settings.command(
        name="embed",
        description="Set the opening embed for a ticket topic.",
        brief="support {embed}$v{description: Welcome to your ticket!}",
    )
    @FakePerms("manage_guild")
    async def ticket_settings_embed(
        self,
        ctx: Context,
        topic: str,
        *,
        code: str,
    ):
        topic_row = await self.bot.db.fetchrow(
            "SELECT id FROM tickets.topics WHERE guild_id = $1 AND LOWER(name) = LOWER($2)",
            ctx.guild.id,
            topic,
        )
        if not topic_row:
            return await ctx.warn(await ctx.tr("config.ticket.topic_not_found", topic=topic))
        try:

            class _DummyCtx:
                def __init__(self, member, channel):
                    self.author = member
                    self.guild = member.guild
                    self.channel = channel
                    self.bot = member.guild.me._state._get_client()

            script = ActionExecutor._replace_placeholders(code, _DummyCtx(ctx.author, ctx.channel))
            EmbedParser().parse(script)
        except Exception as e:
            return await ctx.error(await ctx.tr("config.ticket.invalid_embed", error=e))
        await self.bot.db.execute(
            "UPDATE tickets.topics SET embed_code = $1 WHERE id = $2",
            code,
            topic_row["id"],
        )
        await ctx.approve(await ctx.tr("config.ticket.settings.embed_set", topic=topic))

    @ticket_settings.command(
        name="logs",
        description="Configure the channel for logging ticket transcripts.",
        brief="#ticket-logs",
    )
    @FakePerms("manage_guild")
    async def ticket_settings_logs(
        self,
        ctx: Context,
        channel: discord.TextChannel,
    ):
        await self.bot.db.execute(
            """INSERT INTO tickets.config (guild_id, log_channel_id) VALUES ($1, $2) ON CONFLICT (guild_id) DO UPDATE SET log_channel_id = EXCLUDED.log_channel_id""",
            ctx.guild.id,
            channel.id,
        )
        await ctx.approve(await ctx.tr("config.ticket.settings.logs_set", channel=channel.mention))

    @ticket_settings.command(
        name="reset",
        aliases=["disable"],
        description="Disable the ticket module in this server.",
    )
    @FakePerms("manage_guild")
    async def ticket_settings_reset(
        self,
        ctx: Context,
    ):
        confirm = await ctx.prompt(
            title=await ctx.tr("config.ticket.reset_prompt_title"),
            description=await ctx.tr("config.ticket.reset_prompt_description"),
            user=ctx.author,
        )
        if not confirm:
            return await ctx.neutral(await ctx.tr("config.ticket.cancelled"))
        await self.bot.db.execute(
            "UPDATE tickets.config SET enabled = FALSE WHERE guild_id = $1",
            ctx.guild.id,
        )
        await ctx.approve(await ctx.tr("config.ticket.settings.reset_done"))

    @ticket_settings.command(
        name="inactivity",
        description="Set the inactivity duration (in hours) after which tickets auto-close. Use 0 to disable.",
        brief="24",
    )
    @FakePerms("manage_guild")
    async def ticket_settings_inactivity(
        self,
        ctx: Context,
        hours: int = None,
    ):
        if hours is None:
            config = await get_ticket_config(self.bot, ctx.guild.id)
            current = (
                config["inactivity_hours"] if config and config.get("inactivity_hours") else None
            )
            if current:
                return await ctx.neutral(
                    await ctx.tr("config.ticket.settings.inactivity_status", hours=current)
                )
            return await ctx.neutral(
                await ctx.tr("config.ticket.settings.inactivity_disabled_status")
            )
        if hours < 0:
            return await ctx.warn(await ctx.tr("config.ticket.settings.inactivity_invalid"))
        value = hours if hours > 0 else None
        await self.bot.db.execute(
            """INSERT INTO tickets.config (guild_id, inactivity_hours) VALUES ($1, $2) ON CONFLICT (guild_id) DO UPDATE SET inactivity_hours = EXCLUDED.inactivity_hours""",
            ctx.guild.id,
            value,
        )
        if value:
            await ctx.approve(await ctx.tr("config.ticket.settings.inactivity_set", hours=value))
        else:
            await ctx.approve(await ctx.tr("config.ticket.settings.inactivity_disabled"))

    @ticket_settings.command(
        name="supportrole",
        aliases=["sr"],
        description="Add or remove a global support role.",
        brief="add @SupportTeam",
    )
    @FakePerms("manage_guild")
    async def ticket_settings_supportrole(
        self,
        ctx: Context,
        action: str,
        role: discord.Role,
    ):
        if action.lower() not in ("add", "remove"):
            return await ctx.warn(await ctx.tr("config.ticket.settings.supportrole_action_invalid"))

        config = await get_ticket_config(self.bot, ctx.guild.id)
        current_ids = (
            list(config["support_role_ids"]) if config and config["support_role_ids"] else []
        )

        if action.lower() == "add":
            if role.id in current_ids:
                return await ctx.warn(
                    await ctx.tr("config.ticket.settings.supportrole_exists", role=role.mention)
                )
            current_ids.append(role.id)
            await self.bot.db.execute(
                """INSERT INTO tickets.config (guild_id, support_role_ids) VALUES ($1, $2) ON CONFLICT (guild_id) DO UPDATE SET support_role_ids = EXCLUDED.support_role_ids""",
                ctx.guild.id,
                current_ids,
            )
            await ctx.approve(
                await ctx.tr("config.ticket.settings.supportrole_added", role=role.mention)
            )
        else:
            if role.id not in current_ids:
                return await ctx.warn(
                    await ctx.tr("config.ticket.settings.supportrole_not_found", role=role.mention)
                )
            current_ids.remove(role.id)
            await self.bot.db.execute(
                """INSERT INTO tickets.config (guild_id, support_role_ids) VALUES ($1, $2) ON CONFLICT (guild_id) DO UPDATE SET support_role_ids = EXCLUDED.support_role_ids""",
                ctx.guild.id,
                current_ids,
            )
            await ctx.approve(
                await ctx.tr("config.ticket.settings.supportrole_removed", role=role.mention)
            )
