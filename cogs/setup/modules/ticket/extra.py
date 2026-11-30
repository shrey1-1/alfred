# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

from cogs.setup.modules._header import *
from cogs.setup.modules.ticket._base import BaseTicketMixin


class TicketExtraCommandsMixin(BaseTicketMixin):
    @BaseTicketMixin.ticket.command(
        name="list",
        description="List all open tickets in this server.",
    )
    @FakePerms("manage_guild")
    async def ticket_list(self, ctx: Context):
        rows = await self.bot.db.fetch(
            """
            SELECT o.id, o.channel_id, o.user_id, o.status, o.opened_at, tp.name AS topic_name
            FROM tickets.open o
            LEFT JOIN tickets.topics tp ON tp.id = o.topic_id
            WHERE o.guild_id = $1 AND o.status = 'open'
            ORDER BY o.opened_at DESC
            LIMIT 50
            """,
            ctx.guild.id,
        )
        if not rows:
            return await ctx.neutral("There are no open tickets right now.")
        lines = []
        for row in rows:
            ch = ctx.guild.get_channel(row["channel_id"])
            ch_text = ch.mention if ch else f"`#{row['channel_id']}`"
            topic = row["topic_name"] or "General"
            ts = f"<t:{int(row['opened_at'].timestamp())}:R>"
            lines.append(f"{ch_text} — <@{row['user_id']}> — **{topic}** — {ts}")
        embeds = []
        for chunk in discord.utils.as_chunks(lines, 10):
            embeds.append(
                discord.Embed(
                    title="Open Tickets",
                    description="\n".join(chunk),
                    color=COLORS.NEUTRAL,
                )
            )
        await Paginator(ctx, entries=embeds).start()

    @BaseTicketMixin.ticket.command(
        name="stats",
        description="Show ticket statistics for the server or a specific member.",
        brief="@wanderer",
    )
    @FakePerms("manage_guild")
    async def ticket_stats(self, ctx: Context, member: Optional[discord.Member] = None):
        if member:
            total = await self.bot.db.fetchval(
                "SELECT COUNT(*) FROM tickets.open WHERE guild_id = $1 AND user_id = $2",
                ctx.guild.id,
                member.id,
            )
            open_count = await self.bot.db.fetchval(
                "SELECT COUNT(*) FROM tickets.open WHERE guild_id = $1 AND user_id = $2 AND status = 'open'",
                ctx.guild.id,
                member.id,
            )
            closed_count = await self.bot.db.fetchval(
                "SELECT COUNT(*) FROM tickets.open WHERE guild_id = $1 AND user_id = $2 AND status = 'closed'",
                ctx.guild.id,
                member.id,
            )
            topic_rows = await self.bot.db.fetch(
                """
                SELECT tp.name, COUNT(*) AS cnt
                FROM tickets.open o
                LEFT JOIN tickets.topics tp ON tp.id = o.topic_id
                WHERE o.guild_id = $1 AND o.user_id = $2
                GROUP BY tp.name
                ORDER BY cnt DESC
                LIMIT 5
                """,
                ctx.guild.id,
                member.id,
            )
            embed = discord.Embed(
                title=f"Ticket Stats — {member.display_name}",
                color=COLORS.NEUTRAL,
            )
            embed.set_thumbnail(url=member.display_avatar.url)
            embed.add_field(name="Total", value=str(total), inline=True)
            embed.add_field(name="Open", value=str(open_count), inline=True)
            embed.add_field(name="Closed", value=str(closed_count), inline=True)
            if topic_rows:
                breakdown = "\n".join(
                    f"**{row['name'] or 'General'}** — {row['cnt']}" for row in topic_rows
                )
                embed.add_field(name="By Topic", value=breakdown, inline=False)
        else:
            total = await self.bot.db.fetchval(
                "SELECT COUNT(*) FROM tickets.open WHERE guild_id = $1",
                ctx.guild.id,
            )
            open_count = await self.bot.db.fetchval(
                "SELECT COUNT(*) FROM tickets.open WHERE guild_id = $1 AND status = 'open'",
                ctx.guild.id,
            )
            closed_count = await self.bot.db.fetchval(
                "SELECT COUNT(*) FROM tickets.open WHERE guild_id = $1 AND status = 'closed'",
                ctx.guild.id,
            )
            deleted_count = await self.bot.db.fetchval(
                "SELECT COUNT(*) FROM tickets.open WHERE guild_id = $1 AND status = 'deleted'",
                ctx.guild.id,
            )
            topic_rows = await self.bot.db.fetch(
                """
                SELECT tp.name, COUNT(*) AS cnt
                FROM tickets.open o
                LEFT JOIN tickets.topics tp ON tp.id = o.topic_id
                WHERE o.guild_id = $1
                GROUP BY tp.name
                ORDER BY cnt DESC
                LIMIT 10
                """,
                ctx.guild.id,
            )
            embed = discord.Embed(
                title=f"Ticket Stats — {ctx.guild.name}",
                color=COLORS.NEUTRAL,
            )
            embed.add_field(name="Total", value=str(total), inline=True)
            embed.add_field(name="Open", value=str(open_count), inline=True)
            embed.add_field(name="Closed", value=str(closed_count), inline=True)
            embed.add_field(name="Deleted", value=str(deleted_count), inline=True)
            if topic_rows:
                breakdown = "\n".join(
                    f"**{row['name'] or 'General'}** — {row['cnt']}" for row in topic_rows
                )
                embed.add_field(name="By Topic", value=breakdown, inline=False)
        await ctx.send(embed=embed)

    @BaseTicketMixin.ticket.command(
        name="resend",
        description="Resend the ticket panel to a channel.",
        brief="#support",
    )
    @FakePerms("manage_guild")
    async def ticket_resend(self, ctx: Context, channel: Optional[discord.TextChannel] = None):
        import json as _json

        channel = channel or ctx.channel
        panel_row = await self.bot.db.fetchrow(
            "SELECT * FROM tickets.panels WHERE guild_id = $1 AND channel_id = $2 ORDER BY id DESC LIMIT 1",
            ctx.guild.id,
            channel.id,
        )
        if not panel_row:
            panel_row = await self.bot.db.fetchrow(
                "SELECT * FROM tickets.panels WHERE guild_id = $1 ORDER BY id DESC LIMIT 1",
                ctx.guild.id,
            )

        dropdowns = []
        if panel_row and panel_row.get("items"):
            try:
                raw_items = panel_row["items"]
                if isinstance(raw_items, str):
                    raw_items = _json.loads(raw_items)
                dropdowns = [it for it in raw_items if it.get("type") == "dropdown"]
            except Exception:
                dropdowns = []

        if dropdowns:
            view = TicketPanelView(self.bot, panel_row["id"], dropdowns)
        else:
            view = TicketOpenView(self.bot)

        embed_code = panel_row["code"] if panel_row and panel_row.get("code") else None

        if embed_code:
            try:

                class _DummyCtx:
                    def __init__(self, member, chan):
                        self.author = member
                        self.guild = member.guild
                        self.channel = chan
                        self.bot = member.guild.me._state._get_client()

                script = ActionExecutor._replace_placeholders(
                    embed_code, _DummyCtx(ctx.author, channel)
                )
                response = EmbedParser().parse(script)
            except Exception as e:
                return await ctx.error(f"Invalid embed code: {e}")

            if response.embeds:
                msg = await channel.send(
                    content=response.content, embeds=response.embeds, view=view
                )
            else:
                msg = await channel.send(content=response.content or None, view=view)
        else:
            embed = discord.Embed(
                title="Support Tickets",
                description="Click the button below to open a ticket.",
                color=COLORS.NEUTRAL,
            )
            if ctx.guild.icon:
                embed.set_footer(text=ctx.guild.name, icon_url=ctx.guild.icon.url)
            msg = await channel.send(embed=embed, view=view)

        await self.bot.db.execute(
            """INSERT INTO tickets.panels (guild_id, channel_id, message_id, code) VALUES ($1, $2, $3, $4)""",
            ctx.guild.id,
            channel.id,
            msg.id,
            embed_code or "",
        )
        if channel.id != ctx.channel.id:
            await ctx.approve(f"Panel resent to {channel.mention}.")
        else:
            try:
                await ctx.message.delete()
            except discord.HTTPException:
                pass

    @BaseTicketMixin.ticket.group(
        name="panelconfig",
        aliases=["pconfig", "panelcfg"],
        description="Manage panel configurations (panel_configs).",
        invoke_without_command=True,
    )
    @FakePerms("manage_guild")
    async def ticket_panelconfig(self, ctx: Context):
        await ctx.send_help(ctx.command)

    @ticket_panelconfig.command(
        name="list",
        description="List all panel configurations.",
    )
    @FakePerms("manage_guild")
    async def ticket_panelconfig_list(self, ctx: Context):
        rows = await self.bot.db.fetch(
            "SELECT id, name, channel_id, mode, claims_enabled, max_open FROM tickets.panel_configs WHERE guild_id = $1 ORDER BY id",
            ctx.guild.id,
        )
        if not rows:
            return await ctx.neutral("No panel configurations found.")
        lines = []
        for row in rows:
            ch_str = f"<#{row['channel_id']}>" if row.get("channel_id") else "*no channel*"
            badges = [f"`{row['mode']}`"]
            if row.get("claims_enabled"):
                badges.append("`claiming`")
            if row.get("max_open"):
                badges.append(f"`max:{row['max_open']}`")
            lines.append(f"`#{row['id']}` **{row['name']}** — {ch_str} — {' '.join(badges)}")
        embed = discord.Embed(
            title="Panel Configurations",
            description="\n".join(lines),
            color=COLORS.NEUTRAL,
        )
        await ctx.send(embed=embed)

    @ticket_panelconfig.command(
        name="create",
        description="Create a new panel configuration.",
        brief="Main",
    )
    @FakePerms("manage_guild")
    async def ticket_panelconfig_create(self, ctx: Context, *, name: str):
        if await self.bot.db.fetchval(
            "SELECT 1 FROM tickets.panel_configs WHERE guild_id = $1 AND LOWER(name) = LOWER($2)",
            ctx.guild.id,
            name,
        ):
            return await ctx.warn(f"A panel config named **{name}** already exists.")
        await self.bot.db.execute(
            "INSERT INTO tickets.panel_configs (guild_id, name) VALUES ($1, $2)",
            ctx.guild.id,
            name,
        )
        await ctx.approve(f"Panel config **{name}** created.")

    @ticket_panelconfig.command(
        name="delete",
        description="Delete a panel configuration.",
        brief="Main",
    )
    @FakePerms("manage_guild")
    async def ticket_panelconfig_delete(self, ctx: Context, *, name: str):
        confirm = await ctx.prompt(
            title="Delete Panel Config",
            description=f"Delete panel config **{name}**?",
            user=ctx.author,
        )
        if not confirm:
            return await ctx.neutral("Cancelled.")
        deleted = await self.bot.db.execute(
            "DELETE FROM tickets.panel_configs WHERE guild_id = $1 AND LOWER(name) = LOWER($2)",
            ctx.guild.id,
            name,
        )
        if deleted == "DELETE 0":
            return await ctx.warn(f"No panel config named **{name}** found.")
        await ctx.approve(f"Panel config **{name}** deleted.")

    @ticket_panelconfig.command(
        name="channel",
        description="Set the channel for a panel config.",
        brief="Main #support",
    )
    @FakePerms("manage_guild")
    async def ticket_panelconfig_channel(
        self, ctx: Context, name: str, channel: discord.TextChannel
    ):
        updated = await self.bot.db.execute(
            "UPDATE tickets.panel_configs SET channel_id = $1 WHERE guild_id = $2 AND LOWER(name) = LOWER($3)",
            channel.id,
            ctx.guild.id,
            name,
        )
        if updated == "UPDATE 0":
            return await ctx.warn(f"No panel config named **{name}** found.")
        await ctx.approve(f"Panel config **{name}** channel set to {channel.mention}.")

    @ticket_panelconfig.command(
        name="mode",
        description="Set the display mode for a panel config.",
        brief="Main button",
    )
    @FakePerms("manage_guild")
    async def ticket_panelconfig_mode(self, ctx: Context, name: str, mode: str):
        if mode.lower() not in ("button", "dropdown"):
            return await ctx.warn("Mode must be `button` or `dropdown`.")
        updated = await self.bot.db.execute(
            "UPDATE tickets.panel_configs SET mode = $1 WHERE guild_id = $2 AND LOWER(name) = LOWER($3)",
            mode.lower(),
            ctx.guild.id,
            name,
        )
        if updated == "UPDATE 0":
            return await ctx.warn(f"No panel config named **{name}** found.")
        await ctx.approve(f"Panel config **{name}** mode set to `{mode.lower()}`.")

    @ticket_panelconfig.command(
        name="claiming",
        description="Enable or disable claiming for a panel config.",
        brief="Main on",
    )
    @FakePerms("manage_guild")
    async def ticket_panelconfig_claiming(self, ctx: Context, name: str, toggle: str):
        enabled = toggle.lower() in ("on", "enable", "true", "yes")
        updated = await self.bot.db.execute(
            "UPDATE tickets.panel_configs SET claims_enabled = $1 WHERE guild_id = $2 AND LOWER(name) = LOWER($3)",
            enabled,
            ctx.guild.id,
            name,
        )
        if updated == "UPDATE 0":
            return await ctx.warn(f"No panel config named **{name}** found.")
        state = "enabled" if enabled else "disabled"
        await ctx.approve(f"Claiming **{state}** for panel config **{name}**.")

    @ticket_panelconfig.command(
        name="maxopen",
        description="Set the max open tickets per user for a panel config.",
        brief="Main 3",
    )
    @FakePerms("manage_guild")
    async def ticket_panelconfig_maxopen(self, ctx: Context, name: str, n: int):
        if n < 0 or n > 50:
            return await ctx.warn("Max open must be between 0 and 50 (0 = unlimited).")
        value = n if n > 0 else None
        updated = await self.bot.db.execute(
            "UPDATE tickets.panel_configs SET max_open = $1 WHERE guild_id = $2 AND LOWER(name) = LOWER($3)",
            value,
            ctx.guild.id,
            name,
        )
        if updated == "UPDATE 0":
            return await ctx.warn(f"No panel config named **{name}** found.")
        msg = f"Max open set to **{n}**" if value else "Max open limit removed (unlimited)"
        await ctx.approve(f"{msg} for panel config **{name}**.")

    @ticket_panelconfig.command(
        name="category",
        description="Set the default category for a panel config.",
        brief="Main Open Tickets",
    )
    @FakePerms("manage_guild")
    async def ticket_panelconfig_category(
        self, ctx: Context, name: str, *, category: discord.CategoryChannel
    ):
        updated = await self.bot.db.execute(
            "UPDATE tickets.panel_configs SET default_category_id = $1 WHERE guild_id = $2 AND LOWER(name) = LOWER($3)",
            category.id,
            ctx.guild.id,
            name,
        )
        if updated == "UPDATE 0":
            return await ctx.warn(f"No panel config named **{name}** found.")
        await ctx.approve(
            f"Default category for panel config **{name}** set to **{category.name}**."
        )

    @ticket_panelconfig.command(
        name="send",
        description="Send the panel to its configured channel (or a specified one).",
        brief="Main #support",
    )
    @FakePerms("manage_guild")
    async def ticket_panelconfig_send(
        self,
        ctx: Context,
        name: str,
        channel: Optional[discord.TextChannel] = None,
    ):
        cfg_row = await self.bot.db.fetchrow(
            "SELECT * FROM tickets.panel_configs WHERE guild_id = $1 AND LOWER(name) = LOWER($2)",
            ctx.guild.id,
            name,
        )
        if not cfg_row:
            return await ctx.warn(f"No panel config named **{name}** found.")

        target_channel = channel or (
            ctx.guild.get_channel(cfg_row["channel_id"]) if cfg_row.get("channel_id") else None
        )
        if not target_channel:
            return await ctx.warn(
                "No channel configured. Set one with `ticket panelconfig channel`."
            )

        view = TicketOpenView(self.bot)
        embed = discord.Embed(
            title="Support Tickets",
            description="Click the button below to open a ticket.",
            color=COLORS.NEUTRAL,
        )
        if ctx.guild.icon:
            embed.set_footer(text=ctx.guild.name, icon_url=ctx.guild.icon.url)

        panel_msg = cfg_row.get("panel_message")
        if panel_msg:
            from cogs.setup.tickets.utils import resolve_embed_template

            panel_msg = (
                await resolve_embed_template(self.bot, ctx.guild.id, panel_msg)
            ) or panel_msg
        if panel_msg:
            try:

                class _DummyCtx:
                    def __init__(self, member, chan):
                        self.author = member
                        self.guild = member.guild
                        self.channel = chan
                        self.bot = member.guild.me._state._get_client()

                script = ActionExecutor._replace_placeholders(
                    panel_msg, _DummyCtx(ctx.author, target_channel)
                )
                response = EmbedParser().parse(script)
                if response.embeds:
                    msg = await target_channel.send(
                        content=response.content, embeds=response.embeds, view=view
                    )
                else:
                    msg = await target_channel.send(content=response.content or None, view=view)
            except Exception:
                msg = await target_channel.send(embed=embed, view=view)
        else:
            msg = await target_channel.send(embed=embed, view=view)

        await self.bot.db.execute(
            "UPDATE tickets.panel_configs SET channel_id = $1, message_id = $2 WHERE id = $3",
            target_channel.id,
            msg.id,
            cfg_row["id"],
        )
        await self.bot.db.execute(
            """INSERT INTO tickets.panels (guild_id, channel_id, message_id, code) VALUES ($1, $2, $3, $4)""",
            ctx.guild.id,
            target_channel.id,
            msg.id,
            panel_msg or "",
        )
        if target_channel.id != ctx.channel.id:
            await ctx.approve(f"Panel **{name}** sent to {target_channel.mention}.")
        else:
            try:
                await ctx.message.delete()
            except discord.HTTPException:
                pass
