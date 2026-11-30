# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

import logging
from cogs.setup.modules._header import *
from bot.slug.compat import role_grant_problem
from cogs.setup.tickets.views import TicketPanelView, TicketOpenView
import json as _json
from cogs.setup.modules.ticket.wizard import TicketSetupWizard

log = logging.getLogger(__name__)


async def _enrich_dropdown_descriptions(bot, dropdowns) -> None:
    """Fill each dropdown option's description from its topic when missing.

    Panel dropdown options live in panel.items and may not carry a per-option
    description, so fall back to the topic's own ``description`` column.
    """
    if not isinstance(dropdowns, list):
        return
    needed = set()
    for d in dropdowns:
        if not isinstance(d, dict):
            continue
        for opt in d.get("options") or []:
            if isinstance(opt, dict) and opt.get("topic_id") and not opt.get("description"):
                try:
                    needed.add(int(opt["topic_id"]))
                except (TypeError, ValueError):
                    continue
    if not needed:
        return
    try:
        rows = await bot.db.fetch(
            "SELECT id, description FROM tickets.topics WHERE id = ANY($1::int[])",
            list(needed),
        )
    except Exception:
        return
    desc_map = {r["id"]: r["description"] for r in rows if r.get("description")}
    if not desc_map:
        return
    for d in dropdowns:
        if not isinstance(d, dict):
            continue
        for opt in d.get("options") or []:
            if not isinstance(opt, dict) or opt.get("description"):
                continue
            try:
                tid = int(opt["topic_id"])
            except (TypeError, ValueError, KeyError):
                continue
            if tid in desc_map:
                opt["description"] = desc_map[tid]


class BaseTicketMixin(MixinMeta):
    async def _access_change_problem(
        self, ctx: Context, target: discord.Member | discord.Role, *, removing: bool
    ) -> str | None:
        """Why `ticket allow/unallow` must refuse `target` (a locale key), or None.

        slug let a ticket's owner add whole roles (even @everyone) to their ticket and
        remove Alfred or staff from it. Owners may now only add or remove people.
        """
        if target == ctx.guild.default_role or target == ctx.guild.me:
            return "config.ticket.access_target_refused"
        ticket = await get_ticket(self.bot, ctx.channel.id)
        topic_id = ticket.get("topic_id") if ticket else None
        staff = await is_ticket_support(self.bot, ctx.guild, ctx.author, topic_id)
        if not staff and (isinstance(target, discord.Role) or target.bot):
            return "config.ticket.access_staff_only"
        if removing and isinstance(target, discord.Role):
            config = await self.bot.db.fetchrow(
                "SELECT support_role_ids FROM tickets.config WHERE guild_id = $1", ctx.guild.id
            )
            support_ids = set(config["support_role_ids"] or []) if config else set()
            if topic_id:
                rows = await self.bot.db.fetch(
                    "SELECT role_id FROM tickets.topic_support_roles WHERE topic_id = $1",
                    topic_id,
                )
                support_ids.update(r["role_id"] for r in rows)
            if target.id in support_ids:
                return "config.ticket.access_target_refused"
        return None

    def _register_ticket_panel_ipc(self) -> None:
        if not hasattr(self.bot, "ipc") or self.bot.ipc is None:
            return
        self.bot.ipc.add_handler("ticket_panel_sync", self._h_ticket_panel_sync)
        self.bot.ipc.add_handler("ticket_panel_delete_message", self._h_ticket_panel_delete_message)

    async def _startup_sync_ticket_panels(self):
        try:
            panels = await self.bot.db.fetch(
                "SELECT * FROM tickets.panels WHERE message_id IS NOT NULL"
            )
            if not panels:
                return

            guild_panels = {}
            for p in panels:
                guild_panels.setdefault(p["guild_id"], []).append(p)

            for guild_id, g_panels in guild_panels.items():
                topics_rows = await self.bot.db.fetch(
                    "SELECT * FROM tickets.topics WHERE guild_id = $1 AND status = 'open' ORDER BY weight DESC, name ASC",
                    guild_id,
                )
                topics = [dict(t) for t in topics_rows]

                for panel in g_panels:
                    mode = None
                    dropdown_placeholder = "Choose a topic..."
                    effective_code = panel.get("code")
                    panel_topics = list(topics)

                    if effective_code:
                        cfg = await self.bot.db.fetchrow(
                            "SELECT mode, dropdown_placeholder, template, topic_ids FROM tickets.panel_configs WHERE guild_id = $1 AND name = $2",
                            guild_id,
                            effective_code,
                        )
                        if cfg:
                            mode = cfg["mode"]
                            if cfg.get("dropdown_placeholder"):
                                dropdown_placeholder = cfg["dropdown_placeholder"]
                            if cfg.get("topic_ids"):
                                valid_ids = set(cfg["topic_ids"])
                                panel_topics = [t for t in panel_topics if t["id"] in valid_ids]

                    if mode:
                        if not panel_topics:
                            view = TicketOpenView(self.bot)
                        else:
                            view = TicketPanelView(
                                self.bot,
                                panel["id"],
                                mode="button" if len(panel_topics) == 1 else mode,
                                topics=panel_topics,
                                dropdown_placeholder=dropdown_placeholder,
                            )
                    else:
                        dropdowns = []
                        if panel.get("items"):
                            try:
                                raw_items = panel["items"]
                                if isinstance(raw_items, str):
                                    raw_items = _json.loads(raw_items)
                                dropdowns = [it for it in raw_items if it.get("type") == "dropdown"]
                            except Exception:
                                dropdowns = []

                        if dropdowns:
                            await _enrich_dropdown_descriptions(self.bot, dropdowns)
                            view = TicketPanelView(self.bot, panel["id"], dropdowns=dropdowns)
                        else:
                            view = TicketOpenView(self.bot)

                    self.bot.add_view(view, message_id=panel["message_id"])
        except Exception as e:
            log.exception("Failed to sync ticket panels on startup")

    async def _h_ticket_panel_delete_message(self, data: dict) -> dict:
        try:
            channel_id = data.get("channel_id")
            message_id = data.get("message_id")
            if not channel_id or not message_id:
                return {"ok": False}
            channel = self.bot.get_channel(int(channel_id))
            if channel:
                try:
                    message = await channel.fetch_message(int(message_id))
                    await message.delete()
                except Exception:
                    pass
            return {"ok": True}
        except Exception as e:
            log.warning("[ticket-ipc] ticket_panel_delete_message failed: %s", e)
            return {"ok": False, "error": str(e)}

    async def _h_ticket_panel_sync(self, data: dict) -> dict:
        try:
            guild_id = int(data["guild_id"])
            panels = await self.bot.db.fetch(
                "SELECT * FROM tickets.panels WHERE guild_id = $1", guild_id
            )
            if not panels:
                return {"ok": True}

            topics_rows = await self.bot.db.fetch(
                "SELECT * FROM tickets.topics WHERE guild_id = $1 AND status = 'open' ORDER BY weight DESC, name ASC",
                guild_id,
            )
            topics = [dict(t) for t in topics_rows]

            for panel in panels:
                try:
                    channel = self.bot.get_channel(panel["channel_id"])
                    if not channel:
                        continue

                    if panel.get("message_id"):
                        try:
                            message = await channel.fetch_message(panel["message_id"])
                        except Exception:
                            message = None
                    else:
                        message = None

                    mode = None
                    dropdown_placeholder = "Choose a topic..."
                    effective_code = panel.get("code")
                    panel_topics = list(topics)

                    if effective_code:
                        cfg = await self.bot.db.fetchrow(
                            "SELECT mode, dropdown_placeholder, template, panel_message, topic_ids FROM tickets.panel_configs WHERE guild_id = $1 AND name = $2",
                            guild_id,
                            effective_code,
                        )
                        if cfg:
                            mode = cfg["mode"]
                            from cogs.setup.tickets.utils import resolve_embed_template

                            raw_msg = cfg["panel_message"] or cfg["template"] or ""
                            effective_code = (
                                await resolve_embed_template(self.bot, guild_id, raw_msg)
                            ) or raw_msg
                            if cfg.get("dropdown_placeholder"):
                                dropdown_placeholder = cfg["dropdown_placeholder"]
                            if cfg.get("topic_ids"):
                                valid_ids = set(cfg["topic_ids"])
                                panel_topics = [t for t in panel_topics if t["id"] in valid_ids]

                    if mode:
                        if not panel_topics:
                            view = TicketOpenView(self.bot)
                        else:
                            view = TicketPanelView(
                                self.bot,
                                panel["id"],
                                mode="button" if len(panel_topics) == 1 else mode,
                                topics=panel_topics,
                                dropdown_placeholder=dropdown_placeholder,
                            )
                    else:
                        dropdowns = []
                        if panel.get("items"):
                            try:
                                raw_items = panel["items"]
                                if isinstance(raw_items, str):
                                    raw_items = _json.loads(raw_items)
                                dropdowns = [it for it in raw_items if it.get("type") == "dropdown"]
                            except Exception:
                                dropdowns = []

                        if dropdowns:
                            await _enrich_dropdown_descriptions(self.bot, dropdowns)
                            view = TicketPanelView(self.bot, panel["id"], dropdowns=dropdowns)
                        else:
                            view = TicketOpenView(self.bot)

                    if message:
                        await message.edit(view=view)
                        self.bot.add_view(view, message_id=panel["message_id"])
                    else:

                        class _DummyCtx:
                            def __init__(self, guild, channel):
                                self.author = guild.me
                                self.guild = guild
                                self.channel = channel
                                self.bot = guild.me._state._get_client()

                        script = ActionExecutor._replace_placeholders(
                            effective_code or "", _DummyCtx(channel.guild, channel)
                        )
                        response = EmbedParser().parse(script)

                        if not response.content and not response.embeds:
                            embed = discord.Embed(
                                title="Support Panel",
                                description="Please select an option below to open a ticket.",
                                color=COLORS.NEUTRAL,
                            )
                            embed.set_footer(
                                text=channel.guild.name,
                                icon_url=channel.guild.icon.url if channel.guild.icon else None,
                            )
                            msg = await channel.send(embed=embed, view=view)
                        elif response.embeds:
                            msg = await channel.send(
                                content=response.content, embeds=response.embeds, view=view
                            )
                        else:
                            msg = await channel.send(content=response.content or None, view=view)

                        await self.bot.db.execute(
                            "UPDATE tickets.panels SET message_id = $1 WHERE id = $2",
                            msg.id,
                            panel["id"],
                        )
                        self.bot.add_view(view, message_id=msg.id)
                except Exception as e:
                    log.warning(f"[ticket-ipc] Failed to sync panel {panel['id']}: {e}")

            return {"ok": True}
        except Exception as e:
            log.warning("[ticket-ipc] ticket_panel_sync failed: %s", e)
            return {"ok": False, "error": str(e)}

    @group(
        name="ticket",
        aliases=["t", "tickets"],
        description="Ticket commands.",
        invoke_without_command=True,
    )
    async def ticket(
        self,
        ctx: Context,
    ):
        await ctx.send_help(ctx.command)

    @ticket.before_invoke
    async def _ticket_ensure_enabled(self, ctx: Context):
        bypass = {"setup", "reset", "config"}
        cmd = ctx.command
        if cmd and cmd.name in bypass:
            return

        config = await get_ticket_config(self.bot, ctx.guild.id)
        if not config or not config["enabled"]:
            await ctx.warn(await ctx.tr("config.ticket.system_not_enabled"))
            raise commands.CheckFailure("Ticket system not enabled")

    @ticket.command(
        name="reset",
        aliases=["disable"],
        description="Disable the ticket system for this server.",
    )
    @FakePerms("manage_guild")
    async def ticket_reset(
        self,
        ctx: Context,
    ):
        config = await get_ticket_config(self.bot, ctx.guild.id)
        if not config or not config["enabled"]:
            return await ctx.warn(await ctx.tr("config.ticket.not_enabled"))
        confirm = await ctx.prompt(
            title=await ctx.tr("config.ticket.reset_prompt_title"),
            description=await ctx.tr("config.ticket.reset_prompt_description"),
        )
        if not confirm:
            return await ctx.neutral(await ctx.tr("config.ticket.cancelled"))
        await self.bot.db.execute(
            "UPDATE tickets.config SET enabled = FALSE WHERE guild_id = $1",
            ctx.guild.id,
        )
        await ctx.approve(await ctx.tr("config.ticket.reset_done"))

    @ticket.command(
        name="allow",
        aliases=["add"],
        description="Add a user or role to the current ticket.",
        brief="@wanderer",
    )
    @ticket_participant()
    @in_ticket()
    async def ticket_allow(
        self,
        ctx: Context,
        *,
        target: Union[discord.Member, discord.Role],
    ):
        from cogs.setup.tickets.utils import participant_overwrite

        if problem := await self._access_change_problem(ctx, target, removing=False):
            return await ctx.warn(await ctx.tr(problem, target=target.mention))
        try:
            await ctx.channel.set_permissions(
                target,
                overwrite=participant_overwrite(),
                reason=f"Ticket access granted by {ctx.author}",
            )
        except discord.HTTPException as e:
            return await ctx.error(await ctx.tr("config.ticket.allow_failed", error=e))
        await ctx.approve(await ctx.tr("config.ticket.allow_added", target=target.mention))
        await log_ticket_member_change(
            self.bot, ctx.channel, target, action="add", actor=ctx.author
        )

    @ticket.command(
        name="allowed",
        description="List all members and roles with explicit access in this ticket.",
    )
    @ticket_participant()
    @in_ticket()
    async def ticket_allowed(
        self,
        ctx: Context,
    ):
        ticket = await get_ticket(self.bot, ctx.channel.id)
        owner_id = ticket["user_id"] if ticket else None

        config = await self.bot.db.fetchrow(
            "SELECT support_role_ids FROM tickets.config WHERE guild_id = $1", ctx.guild.id
        )
        support_ids = set(config["support_role_ids"] or []) if config else set()
        if ticket and ticket.get("topic_id"):
            topic_roles = await self.bot.db.fetch(
                "SELECT role_id FROM tickets.topic_support_roles WHERE topic_id = $1",
                ticket["topic_id"],
            )
            support_ids.update(r["role_id"] for r in topic_roles)

        lines = []
        for target, overwrite in ctx.channel.overwrites.items():
            if overwrite.view_channel is not True:
                continue
            if isinstance(target, discord.Member):
                if target.id == owner_id:
                    continue
                lines.append(f"`{len(lines) + 1}` {target.mention} (member)")
            elif isinstance(target, discord.Role):
                if target.id == ctx.guild.default_role.id or target.id in support_ids:
                    continue
                lines.append(f"`{len(lines) + 1}` {target.mention} (role)")

        if not lines:
            return await ctx.neutral(await ctx.tr("config.ticket.allowed_empty"))

        embeds = []
        for chunk in discord.utils.as_chunks(lines, 10):
            embeds.append(
                discord.Embed(
                    title=await ctx.tr("config.ticket.allowed_title"),
                    description="\n".join(chunk),
                    color=COLORS.NEUTRAL,
                )
            )
        paginator = Paginator(ctx, entries=embeds)
        await paginator.start()

    @ticket.command(
        name="unallow",
        aliases=["deny", "remove"],
        description="Remove a user or role from the current ticket.",
        brief="@wanderer",
    )
    @ticket_participant()
    @in_ticket()
    async def ticket_unallow(
        self,
        ctx: Context,
        *,
        target: Union[discord.Member, discord.Role],
    ):
        ticket = await get_ticket(self.bot, ctx.channel.id)
        if ticket and isinstance(target, discord.Member) and target.id == ticket["user_id"]:
            return await ctx.warn(await ctx.tr("config.ticket.cannot_remove_owner"))
        if problem := await self._access_change_problem(ctx, target, removing=True):
            return await ctx.warn(await ctx.tr(problem, target=target.mention))
        try:
            await ctx.channel.set_permissions(target, overwrite=None)
        except discord.HTTPException as e:
            return await ctx.error(await ctx.tr("config.ticket.unallow_failed", error=e))
        await ctx.approve(await ctx.tr("config.ticket.unallow_done", target=target.mention))
        await log_ticket_member_change(
            self.bot, ctx.channel, target, action="remove", actor=ctx.author
        )

    @ticket.command(
        name="blacklist",
        description="Blacklist a member from creating tickets.",
        brief="@wanderer spamming",
    )
    @FakePerms("manage_guild")
    async def ticket_blacklist(
        self,
        ctx: Context,
        user: discord.Member,
        *,
        reason: str = None,
    ):
        if reason is None:
            reason = await ctx.tr("config.ticket.blacklist_default_reason")
        if await self.bot.db.fetchval(
            "SELECT 1 FROM tickets.blacklist WHERE guild_id = $1 AND user_id = $2",
            ctx.guild.id,
            user.id,
        ):
            return await ctx.warn(await ctx.tr("config.ticket.blacklist_exists", user=user.mention))
        await self.bot.db.execute(
            "INSERT INTO tickets.blacklist (guild_id, user_id, reason, added_by) VALUES ($1, $2, $3, $4)",
            ctx.guild.id,
            user.id,
            reason,
            ctx.author.id,
        )
        await ctx.approve(await ctx.tr("config.ticket.blacklist_added", user=user.mention))

    @ticket.command(
        name="unblacklist",
        description="Unblacklist a member from creating tickets.",
        brief="@wanderer mistakely blacklisted",
    )
    @FakePerms("manage_guild")
    async def ticket_unblacklist(
        self,
        ctx: Context,
        user: discord.Member,
    ):
        deleted = await self.bot.db.execute(
            "DELETE FROM tickets.blacklist WHERE guild_id = $1 AND user_id = $2",
            ctx.guild.id,
            user.id,
        )
        if deleted == "DELETE 0":
            return await ctx.warn(
                await ctx.tr("config.ticket.blacklist_not_found", user=user.mention)
            )
        await ctx.approve(await ctx.tr("config.ticket.blacklist_removed", user=user.mention))

    @ticket.command(
        name="blacklisted", description="List all blacklisted users from creating tickets."
    )
    @FakePerms("manage_guild")
    async def ticket_blacklisted(
        self,
        ctx: Context,
    ):
        rows = await self.bot.db.fetch(
            "SELECT user_id, reason, added_at FROM tickets.blacklist WHERE guild_id = $1 ORDER BY added_at DESC",
            ctx.guild.id,
        )
        if not rows:
            return await ctx.neutral(await ctx.tr("config.ticket.blacklist_empty"))
        lines = [
            f"<@{row['user_id']}> — {row['reason']} (<t:{int(row['added_at'].timestamp())}:R>)"
            for row in rows
        ]
        pages = [lines[i : i + 10] for i in range(0, len(lines), 10)]
        embeds = [
            discord.Embed(
                title=await ctx.tr("config.ticket.blacklist_title"),
                description="\n".join(page),
                color=COLORS.NEUTRAL,
            )
            for page in pages
        ]
        await Paginator(ctx, entries=embeds).start()

    @ticket.command(name="close", description="Close the current ticket.")
    @ticket_support()
    @in_ticket()
    async def ticket_close(
        self,
        ctx: Context,
    ):
        ticket = await get_ticket(self.bot, ctx.channel.id)
        if ticket["status"] != "open":
            return await ctx.warn(await ctx.tr("config.ticket.not_open"))
        await ctx.message.delete()
        await close_ticket(self.bot, ctx.channel, ctx.author)

    @ticket.command(
        name="closerequest",
        aliases=["cr"],
        description="Request to close the current ticket.",
    )
    @ticket_support()
    @in_ticket()
    async def ticket_closerequest(
        self,
        ctx: Context,
    ):
        ticket = await get_ticket(self.bot, ctx.channel.id)
        if ticket["status"] != "open":
            return await ctx.warn(await ctx.tr("config.ticket.not_open"))
        embed = discord.Embed(
            description=await ctx.tr(
                "config.ticket.close_request_description", user=ctx.author.mention
            ),
            color=COLORS.NEUTRAL,
        )
        view = _CloseRequestView(self.bot, ctx.author)
        view.message = await ctx.send(embed=embed, view=view)

    @ticket.command(name="config", description="Check the server's ticket settings.")
    async def ticket_config(
        self,
        ctx: Context,
    ):
        config = await get_ticket_config(self.bot, ctx.guild.id)
        if not config:
            return await ctx.neutral(await ctx.tr("config.ticket.config_unconfigured"))
        not_set = await ctx.tr("config.ticket.value_not_set")
        none_text = await ctx.tr("config.ticket.value_none")
        disabled_text = await ctx.tr("config.ticket.value_disabled")
        embed = discord.Embed(
            title=await ctx.tr("config.ticket.config_title"), color=COLORS.NEUTRAL
        )
        embed.add_field(
            name=await ctx.tr("config.ticket.config_field_enabled"),
            value=str(config["enabled"]),
            inline=True,
        )
        embed.add_field(
            name=await ctx.tr("config.ticket.config_field_ticket_count"),
            value=str(config["ticket_count"]),
            inline=True,
        )
        embed.add_field(
            name=await ctx.tr("config.ticket.config_field_limit"),
            value=str(config["limit_per_user"]),
            inline=True,
        )
        embed.add_field(
            name=await ctx.tr("config.ticket.config_field_global_category"),
            value=f"<#{config['category_id']}>" if config["category_id"] else not_set,
            inline=True,
        )
        embed.add_field(
            name=await ctx.tr("config.ticket.config_field_closed_category"),
            value=f"<#{config['closed_category_id']}>" if config["closed_category_id"] else not_set,
            inline=True,
        )
        embed.add_field(
            name=await ctx.tr("config.ticket.config_field_log_channel"),
            value=f"<#{config['log_channel_id']}>" if config["log_channel_id"] else not_set,
            inline=True,
        )
        embed.add_field(
            name=await ctx.tr("config.ticket.config_field_support_roles"),
            value=" ".join(f"<@&{r}>" for r in config["support_role_ids"]) or none_text,
            inline=False,
        )
        embed.add_field(
            name=await ctx.tr("config.ticket.config_field_claiming"),
            value=str(config["claiming_enabled"]),
            inline=True,
        )
        embed.add_field(
            name=await ctx.tr("config.ticket.config_field_counting"),
            value=str(config["counting_enabled"]),
            inline=True,
        )
        inactivity = config.get("inactivity_hours")
        embed.add_field(
            name=await ctx.tr("config.ticket.config_field_inactivity"),
            value=await ctx.tr("config.ticket.value_hours", hours=inactivity)
            if inactivity
            else disabled_text,
            inline=True,
        )
        embed.add_field(
            name=await ctx.tr("config.ticket.config_field_owner_role"),
            value=f"<@&{config['owner_role_id']}>" if config.get("owner_role_id") else not_set,
            inline=True,
        )
        await ctx.send(embed=embed)

    @ticket.command(
        name="info",
        description="View all tickets from a given user.",
        brief="@wanderer",
    )
    @FakePerms("manage_guild")
    async def ticket_info(
        self,
        ctx: Context,
        user: discord.Member,
    ):
        rows = await self.bot.db.fetch(
            """SELECT t.channel_id, t.status, t.opened_at, t.closed_at, tp.name AS topic FROM tickets.open t LEFT JOIN tickets.topics tp ON tp.id = t.topic_id WHERE t.guild_id = $1 AND t.user_id = $2 ORDER BY t.opened_at DESC""",
            ctx.guild.id,
            user.id,
        )
        if not rows:
            return await ctx.neutral(
                await ctx.tr("config.ticket.info_no_tickets", user=user.mention)
            )
        status_labels = {
            "open": await ctx.tr("config.ticket.status_open"),
            "closed": await ctx.tr("config.ticket.status_closed"),
            "deleted": await ctx.tr("config.ticket.status_deleted"),
        }
        general_topic = await ctx.tr("config.ticket.topic_general")
        lines = []
        for row in rows:
            ch = ctx.guild.get_channel(row["channel_id"])
            ch_text = ch.mention if ch else f"`#{row['channel_id']}`"
            topic = row["topic"] or general_topic
            status = status_labels.get(row["status"], row["status"].title())
            lines.append(
                f"{ch_text} — **{topic}** — `{status}` — <t:{int(row['opened_at'].timestamp())}:R>"
            )
        embeds = []
        info_title = await ctx.tr("config.ticket.info_title", user=user.display_name)
        for chunk in discord.utils.as_chunks(lines, 10):
            embeds.append(
                discord.Embed(
                    title=info_title,
                    description="\n".join(chunk),
                    color=COLORS.NEUTRAL,
                )
            )
        await Paginator(ctx, entries=embeds).start()

    @ticket.command(
        name="leaderboard",
        aliases=["lb"],
        description="View the ticket leaderboard.",
    )
    async def ticket_leaderboard(
        self,
        ctx: Context,
    ):
        rows = await self.bot.db.fetch(
            """SELECT user_id, COUNT(*) AS total FROM tickets.open WHERE guild_id = $1 GROUP BY user_id ORDER BY total DESC LIMIT 10""",
            ctx.guild.id,
        )
        if not rows:
            return await ctx.neutral(await ctx.tr("config.ticket.leaderboard_empty"))
        medals = ["🥇", "🥈", "🥉"]
        lines = []
        for i, row in enumerate(rows):
            prefix = medals[i] if i < 3 else f"`{i + 1}.`"
            lines.append(
                await ctx.tr(
                    "config.ticket.leaderboard_entry",
                    prefix=prefix,
                    user_id=row["user_id"],
                    total=row["total"],
                )
            )
        embed = discord.Embed(
            title=await ctx.tr("config.ticket.leaderboard_title"),
            description="\n".join(lines),
            color=COLORS.NEUTRAL,
        )
        await ctx.send(embed=embed)

    @ticket.command(
        name="limit",
        description="Set the maximum number of tickets a user can have open.",
        brief="2",
    )
    @FakePerms("manage_guild")
    async def ticket_limit(
        self,
        ctx: Context,
        limit: int,
    ):
        if limit < 1 or limit > 20:
            return await ctx.warn(await ctx.tr("config.ticket.limit_range"))
        await self.bot.db.execute(
            """INSERT INTO tickets.config (guild_id, limit_per_user) VALUES ($1, $2) ON CONFLICT (guild_id) DO UPDATE SET limit_per_user = EXCLUDED.limit_per_user""",
            ctx.guild.id,
            limit,
        )
        await ctx.approve(await ctx.tr("config.ticket.limit_set", limit=limit))

    @ticket.command(
        name="move",
        description="Move the ticket to another category.",
        brief="Support",
    )
    @ticket_support()
    @in_ticket()
    async def ticket_move(
        self,
        ctx: Context,
        *,
        name: str,
    ):
        await self.tm(ctx, name=name)

    @ticket.command(
        name="remind",
        aliases=["r"],
        description="Remind the ticket owner.",
        brief="Please respond to your ticket.",
    )
    @ticket_support()
    @in_ticket()
    async def ticket_remind(
        self,
        ctx: Context,
        *,
        reason: str = None,
    ):
        if reason is None:
            reason = await ctx.tr("config.ticket.remind_default_reason")
        ticket = await get_ticket(self.bot, ctx.channel.id)
        owner = ctx.guild.get_member(ticket["user_id"])
        owner_text = owner.mention if owner else await ctx.tr("config.ticket.remind_owner_fallback")
        embed = discord.Embed(
            description=await ctx.tr(
                "config.ticket.remind_description", owner=owner_text, reason=reason
            ),
            color=COLORS.NEUTRAL,
        )
        embed.set_footer(
            text=await ctx.tr("config.ticket.remind_footer", user=ctx.author.display_name)
        )
        await ctx.send(embed=embed)

    @ticket.command(
        name="rename",
        description="Rename the current ticket channel.",
        brief="my-issue",
    )
    @ticket_support()
    @in_ticket()
    async def ticket_rename(
        self,
        ctx: Context,
        *,
        name: str,
    ):
        await self.trn(ctx, name=name)

    @ticket.group(
        name="role",
        description="Manage the ticket owner role.",
        invoke_without_command=True,
    )
    @FakePerms("manage_guild")
    async def ticket_role(
        self,
        ctx: Context,
    ):
        await ctx.send_help(ctx.command)

    @ticket_role.command(
        name="set", description="Set a role as the ticket owner role.", brief="@Ticket Owner"
    )
    @FakePerms("manage_guild")
    async def ticket_role_set(
        self,
        ctx: Context,
        role: discord.Role,
    ):
        # Everyone who opens a ticket gets this role, so it must not carry any power.
        if problem := role_grant_problem(role, ctx.author):
            return await ctx.warn(await ctx.tr(problem, role=role.mention))
        await self.bot.db.execute(
            """INSERT INTO tickets.config (guild_id, owner_role_id) VALUES ($1, $2) ON CONFLICT (guild_id) DO UPDATE SET owner_role_id = EXCLUDED.owner_role_id""",
            ctx.guild.id,
            role.id,
        )
        await ctx.approve(await ctx.tr("config.ticket.role_set", role=role.mention))

    @ticket_role.command(name="remove", description="Remove the ticket owner role.")
    @FakePerms("manage_guild")
    async def ticket_role_remove(
        self,
        ctx: Context,
    ):
        await self.bot.db.execute(
            "UPDATE tickets.config SET owner_role_id = NULL WHERE guild_id = $1",
            ctx.guild.id,
        )
        await ctx.approve(await ctx.tr("config.ticket.role_removed"))

    @ticket.command(
        name="send",
        description="Send the ticket panel to a channel.",
        brief="#support {embed}$v{description: Click below to open a ticket.}",
    )
    @FakePerms("manage_guild")
    async def ticket_send(
        self,
        ctx: Context,
        channel: discord.TextChannel = None,
        *,
        code: str = None,
    ):
        import json as _json

        channel = channel or ctx.channel

        panel_row = await self.bot.db.fetchrow(
            "SELECT * FROM tickets.panels WHERE guild_id = $1 ORDER BY id DESC LIMIT 1",
            ctx.guild.id,
        )
        dropdowns = []
        mode = None
        dropdown_placeholder = "Choose a topic..."

        effective_code = code or (
            panel_row["code"] if panel_row and panel_row.get("code") else None
        )

        if effective_code:
            cfg = await self.bot.db.fetchrow(
                "SELECT mode, dropdown_placeholder, template, topic_ids FROM tickets.panel_configs WHERE guild_id = $1 AND name = $2",
                ctx.guild.id,
                effective_code,
            )
            if cfg:
                mode = cfg["mode"]
                effective_code = cfg["template"] or ""
                if cfg.get("dropdown_placeholder"):
                    dropdown_placeholder = cfg["dropdown_placeholder"]
                topic_ids = set(cfg["topic_ids"]) if cfg.get("topic_ids") else None
        else:
            topic_ids = None

        if mode:
            topics = await self.bot.db.fetch(
                "SELECT * FROM tickets.topics WHERE guild_id = $1 AND status = 'open' ORDER BY weight DESC, name ASC",
                ctx.guild.id,
            )
            panel_topics = [dict(t) for t in topics]
            if topic_ids:
                panel_topics = [t for t in panel_topics if t["id"] in topic_ids]

            if not panel_topics:
                view = TicketOpenView(self.bot)
            else:
                view = TicketPanelView(
                    self.bot,
                    panel_row["id"],
                    mode="button" if len(panel_topics) == 1 else mode,
                    topics=panel_topics,
                    dropdown_placeholder=dropdown_placeholder,
                )
        else:
            if panel_row and panel_row.get("items"):
                try:
                    raw_items = panel_row["items"]
                    if isinstance(raw_items, str):
                        raw_items = _json.loads(raw_items)
                    dropdowns = [it for it in raw_items if it.get("type") == "dropdown"]
                except Exception:
                    dropdowns = []

            if dropdowns:
                await _enrich_dropdown_descriptions(self.bot, dropdowns)
                view = TicketPanelView(self.bot, panel_row["id"], dropdowns=dropdowns)
            else:
                view = TicketOpenView(self.bot)

        if effective_code:
            try:

                class _DummyCtx:
                    def __init__(self, member, channel):
                        self.author = member
                        self.guild = member.guild
                        self.channel = channel
                        self.bot = member.guild.me._state._get_client()

                script = ActionExecutor._replace_placeholders(
                    effective_code, _DummyCtx(ctx.author, channel)
                )
                response = EmbedParser().parse(script)
            except Exception as e:
                return await ctx.error(await ctx.tr("config.ticket.invalid_embed", error=e))

            from cogs.setup.tickets.utils import attach_template_links

            attach_template_links(view, response)

            if response.embeds:
                msg = await channel.send(
                    content=response.content, embeds=response.embeds, view=view
                )
            else:
                msg = await channel.send(content=response.content or None, view=view)
        else:
            description_key = (
                "config.ticket.panel_default_description_dropdown"
                if dropdowns
                else "config.ticket.panel_default_description_button"
            )
            embed = discord.Embed(
                title=await ctx.tr("config.ticket.panel_default_title"),
                description=await ctx.tr(description_key),
                color=COLORS.NEUTRAL,
            )
            embed.set_footer(
                text=ctx.guild.name, icon_url=ctx.guild.icon.url if ctx.guild.icon else None
            )
            msg = await channel.send(embed=embed, view=view)

        await self.bot.db.execute(
            """INSERT INTO tickets.panels (guild_id, channel_id, message_id, code) VALUES ($1, $2, $3, $4)""",
            ctx.guild.id,
            channel.id,
            msg.id,
            effective_code or "",
        )
        if channel.id != ctx.channel.id:
            await ctx.approve(await ctx.tr("config.ticket.panel_sent", channel=channel.mention))
        else:
            await ctx.message.delete()

    @ticket.command(name="setup", description="Setup the ticket system interactively.")
    @FakePerms("manage_guild")
    async def ticket_setup(
        self,
        ctx: Context,
    ):
        await TicketSetupWizard(self, ctx).start()

    @ticket.command(
        name="priority",
        description="Set the priority of the current ticket.",
        brief="urgent",
    )
    @ticket_support()
    @in_ticket()
    async def ticket_priority(
        self,
        ctx: Context,
        priority: str = None,
    ):
        VALID = {"urgent", "high", "medium", "low"}
        if not priority:
            ticket = await get_ticket(self.bot, ctx.channel.id)
            current = ticket["priority"] if ticket else None
            current_text = current or await ctx.tr("config.ticket.value_none")
            return await ctx.neutral(
                await ctx.tr(
                    "config.ticket.priority_status",
                    current=current_text,
                    options="|".join(VALID),
                )
            )
        if priority.lower() == "none":
            priority = None
        elif priority.lower() not in VALID:
            return await ctx.warn(
                await ctx.tr("config.ticket.priority_invalid", options="`, `".join(VALID))
            )
        else:
            priority = priority.lower()
        await update_ticket_priority(self.bot, ctx.channel, priority)
        if priority:
            await ctx.approve(await ctx.tr("config.ticket.priority_set", priority=priority.upper()))
        else:
            await ctx.approve(await ctx.tr("config.ticket.priority_cleared"))

    @ticket.command(
        name="topics",
        description="View all ticket topics with pagination.",
    )
    async def ticket_topics_list(
        self,
        ctx: Context,
    ):
        rows = await self.bot.db.fetch(
            "SELECT * FROM tickets.topics WHERE guild_id = $1 ORDER BY weight DESC, name ASC",
            ctx.guild.id,
        )
        if not rows:
            return await ctx.neutral(await ctx.tr("config.ticket.topics_empty"))
        global_cat = await ctx.tr("config.ticket.value_global")
        lines = []
        for row in rows:
            emoji_str = f"{row['emoji']} " if row.get("emoji") else ""
            cat_text = f"<#{row['category_id']}>" if row.get("category_id") else global_cat
            lines.append(
                await ctx.tr(
                    "config.ticket.topics_entry",
                    emoji=emoji_str,
                    name=row["name"],
                    category=cat_text,
                    weight=row["weight"],
                    status=row["status"],
                )
            )
        pages = [lines[i : i + 10] for i in range(0, len(lines), 10)]
        topics_title = await ctx.tr("config.ticket.topics_title")
        embeds = []
        for idx, page in enumerate(pages):
            footer = await ctx.tr(
                "config.ticket.topics_footer",
                page=idx + 1,
                total=len(pages),
                count=len(rows),
            )
            embeds.append(
                discord.Embed(
                    title=topics_title,
                    description="\n".join(page),
                    color=COLORS.NEUTRAL,
                ).set_footer(text=footer)
            )
        await Paginator(ctx, entries=embeds).start()
