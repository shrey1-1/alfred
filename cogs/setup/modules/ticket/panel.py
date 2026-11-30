# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

from cogs.setup.modules._header import *
from cogs.setup.modules.ticket._base import BaseTicketMixin


class TicketPanelMixin(BaseTicketMixin):
    @BaseTicketMixin.ticket.group(
        name="panel",
        description="Manage per-panel configuration.",
        invoke_without_command=True,
    )
    @FakePerms("manage_guild")
    async def ticket_panel(self, ctx: Context):
        await ctx.send_help(ctx.command)

    @ticket_panel.command(
        name="list",
        description="List all ticket panels in this server.",
    )
    @FakePerms("manage_guild")
    async def ticket_panel_list(self, ctx: Context):
        rows = await self.bot.db.fetch(
            "SELECT id, channel_id, pin_controls, max_open, claiming_enabled, category_id "
            "FROM tickets.panels WHERE guild_id = $1 ORDER BY id DESC",
            ctx.guild.id,
        )
        if not rows:
            return await ctx.error(await ctx.tr("config.ticket.panel.list_empty"))

        lines = []
        for row in rows:
            channel = ctx.guild.get_channel(row["channel_id"])
            ch_str = (
                channel.mention
                if channel
                else await ctx.tr(
                    "config.ticket.panel.deleted_channel", channel_id=row["channel_id"]
                )
            )
            badges = []
            if row.get("max_open"):
                badges.append(
                    await ctx.tr("config.ticket.panel.badge_limit", limit=row["max_open"])
                )
            if row.get("claiming_enabled") is not None:
                badges.append(
                    await ctx.tr(
                        "config.ticket.panel.badge_claiming_on"
                        if row["claiming_enabled"]
                        else "config.ticket.panel.badge_claiming_off"
                    )
                )
            if row.get("pin_controls"):
                badges.append(await ctx.tr("config.ticket.panel.badge_pin_on"))
            if row.get("category_id"):
                cat = ctx.guild.get_channel(row["category_id"])
                if cat:
                    badges.append(await ctx.tr("config.ticket.panel.badge_category", name=cat.name))
            badge_str = f"  `[{', '.join(badges)}]`" if badges else ""
            lines.append(f"**`#{row['id']}`** {ch_str}{badge_str}")

        embed = discord.Embed(
            title=await ctx.tr("config.ticket.panel.list_title"),
            description="\n".join(lines),
            color=COLORS.NEUTRAL,
        )
        await ctx.send(embed=embed)

    @ticket_panel.command(
        name="config",
        description="View configuration for the panel in a channel.",
        brief="#support",
    )
    @FakePerms("manage_guild")
    async def ticket_panel_config(
        self, ctx: Context, channel: Optional[discord.TextChannel] = None
    ):
        channel = channel or ctx.channel
        row = await self.bot.db.fetchrow(
            "SELECT * FROM tickets.panels WHERE guild_id = $1 AND channel_id = $2 ORDER BY id DESC LIMIT 1",
            ctx.guild.id,
            channel.id,
        )
        if not row:
            return await ctx.error(
                await ctx.tr("config.ticket.panel.config_not_found", channel=channel.mention)
            )

        category = ctx.guild.get_channel(row["category_id"]) if row.get("category_id") else None
        global_default = await ctx.tr("config.ticket.value_global_default")
        enabled_text = await ctx.tr("config.ticket.value_enabled")
        disabled_text = await ctx.tr("config.ticket.value_disabled")

        embed = discord.Embed(
            title=await ctx.tr("config.ticket.panel.config_title", channel=channel.name),
            color=COLORS.NEUTRAL,
        )
        embed.add_field(
            name=await ctx.tr("config.ticket.panel.field_id"),
            value=f"`{row['id']}`",
            inline=True,
        )
        embed.add_field(
            name=await ctx.tr("config.ticket.panel.field_channel"),
            value=channel.mention,
            inline=True,
        )
        embed.add_field(
            name=await ctx.tr("config.ticket.panel.field_limit"),
            value=str(row["max_open"]) if row.get("max_open") else global_default,
            inline=True,
        )
        embed.add_field(
            name=await ctx.tr("config.ticket.panel.field_claiming"),
            value=(
                (enabled_text if row["claiming_enabled"] else disabled_text)
                if row.get("claiming_enabled") is not None
                else global_default
            ),
            inline=True,
        )
        embed.add_field(
            name=await ctx.tr("config.ticket.panel.field_pin"),
            value=enabled_text if row.get("pin_controls") else disabled_text,
            inline=True,
        )
        embed.add_field(
            name=await ctx.tr("config.ticket.panel.field_category"),
            value=category.mention if category else global_default,
            inline=True,
        )
        await ctx.send(embed=embed)

    @ticket_panel.command(
        name="limit",
        description="Override the max open tickets per user for this panel.",
        brief="#support 3",
    )
    @FakePerms("manage_guild")
    async def ticket_panel_limit(self, ctx: Context, channel: discord.TextChannel, limit: str):
        row = await self.bot.db.fetchrow(
            "SELECT id FROM tickets.panels WHERE guild_id = $1 AND channel_id = $2 ORDER BY id DESC LIMIT 1",
            ctx.guild.id,
            channel.id,
        )
        if not row:
            return await ctx.error(
                await ctx.tr("config.ticket.panel.not_found", channel=channel.mention)
            )

        if limit.lower() in ("reset", "none"):
            await self.bot.db.execute(
                "UPDATE tickets.panels SET max_open = NULL WHERE id = $1",
                row["id"],
            )
            return await ctx.approve(
                await ctx.tr("config.ticket.panel.limit_reset", channel=channel.mention)
            )

        try:
            n = int(limit)
            if not 1 <= n <= 20:
                raise ValueError
        except ValueError:
            return await ctx.error(await ctx.tr("config.ticket.panel.limit_invalid"))

        await self.bot.db.execute(
            "UPDATE tickets.panels SET max_open = $1 WHERE id = $2",
            n,
            row["id"],
        )
        await ctx.approve(
            await ctx.tr("config.ticket.panel.limit_set", channel=channel.mention, limit=n)
        )

    @ticket_panel.command(
        name="claiming",
        description="Override claiming on or off for this panel.",
        brief="#support enable",
    )
    @FakePerms("manage_guild")
    async def ticket_panel_claiming(self, ctx: Context, channel: discord.TextChannel, option: str):
        row = await self.bot.db.fetchrow(
            "SELECT id FROM tickets.panels WHERE guild_id = $1 AND channel_id = $2 ORDER BY id DESC LIMIT 1",
            ctx.guild.id,
            channel.id,
        )
        if not row:
            return await ctx.error(
                await ctx.tr("config.ticket.panel.not_found", channel=channel.mention)
            )

        if option.lower() in ("reset", "global"):
            await self.bot.db.execute(
                "UPDATE tickets.panels SET claiming_enabled = NULL WHERE id = $1",
                row["id"],
            )
            return await ctx.approve(
                await ctx.tr("config.ticket.panel.claiming_reset", channel=channel.mention)
            )

        if option.lower() in ("enable", "on", "true", "yes"):
            enabled = True
        elif option.lower() in ("disable", "off", "false", "no"):
            enabled = False
        else:
            return await ctx.error(await ctx.tr("config.ticket.panel.claiming_invalid"))

        await self.bot.db.execute(
            "UPDATE tickets.panels SET claiming_enabled = $1 WHERE id = $2",
            enabled,
            row["id"],
        )
        state = await ctx.tr(
            "config.ticket.value_state_enabled" if enabled else "config.ticket.value_state_disabled"
        )
        await ctx.approve(
            await ctx.tr("config.ticket.panel.claiming_set", state=state, channel=channel.mention)
        )

    @ticket_panel.command(
        name="pin",
        description="Auto-pin the opening message in tickets from this panel.",
        brief="#support enable",
    )
    @FakePerms("manage_guild")
    async def ticket_panel_pin(self, ctx: Context, channel: discord.TextChannel, option: str):
        row = await self.bot.db.fetchrow(
            "SELECT id FROM tickets.panels WHERE guild_id = $1 AND channel_id = $2 ORDER BY id DESC LIMIT 1",
            ctx.guild.id,
            channel.id,
        )
        if not row:
            return await ctx.error(
                await ctx.tr("config.ticket.panel.not_found", channel=channel.mention)
            )

        if option.lower() in ("enable", "on", "true", "yes"):
            enabled = True
        elif option.lower() in ("disable", "off", "false", "no"):
            enabled = False
        else:
            return await ctx.error(await ctx.tr("config.ticket.panel.pin_invalid"))

        await self.bot.db.execute(
            "UPDATE tickets.panels SET pin_controls = $1 WHERE id = $2",
            enabled,
            row["id"],
        )
        state = await ctx.tr(
            "config.ticket.value_state_enabled" if enabled else "config.ticket.value_state_disabled"
        )
        await ctx.approve(
            await ctx.tr("config.ticket.panel.pin_set", state=state, channel=channel.mention)
        )

    @ticket_panel.command(
        name="category",
        description="Set the default open category for tickets from this panel.",
        brief="#support Open Tickets",
    )
    @FakePerms("manage_guild")
    async def ticket_panel_category(
        self,
        ctx: Context,
        channel: discord.TextChannel,
        *,
        category: discord.CategoryChannel,
    ):
        row = await self.bot.db.fetchrow(
            "SELECT id FROM tickets.panels WHERE guild_id = $1 AND channel_id = $2 ORDER BY id DESC LIMIT 1",
            ctx.guild.id,
            channel.id,
        )
        if not row:
            return await ctx.error(
                await ctx.tr("config.ticket.panel.not_found", channel=channel.mention)
            )

        await self.bot.db.execute(
            "UPDATE tickets.panels SET category_id = $1 WHERE id = $2",
            category.id,
            row["id"],
        )
        await ctx.approve(
            await ctx.tr(
                "config.ticket.panel.category_set", channel=channel.mention, name=category.name
            )
        )
