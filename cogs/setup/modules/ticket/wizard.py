# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

import re
import secrets

import discord

from bot.slug.compat import COLORS, EMOJIS, role_grant_problem, tr

DASHBOARD_URL = "https://slug.lat/@me/dashboard"

_STYLE_OPTIONS = ["primary", "secondary", "success", "danger"]
_CLAIM_EFFECTS = ["none", "hide", "rename"]
_CLOSE_PERMS = ["everyone", "support", "admin"]


def _e_back() -> str:
    return EMOJIS.PAGINATOR.LEFT


def _e_next() -> str:
    return EMOJIS.PAGINATOR.RIGHT


def _e_edit() -> str:
    return EMOJIS.CONTEXT.ARROW


def _e_new() -> str:
    return EMOJIS.CONTEXT.PLUS


def _e_send() -> str:
    return EMOJIS.CONTEXT.APPROVE


def _e_dash() -> str:
    return EMOJIS.CONTEXT.WEBSITE


def _tick(
    value,
) -> str:
    return EMOJIS.CONTEXT.APPROVE if value else EMOJIS.CONTEXT.DENY


def _yn(
    value,
) -> str:
    if value:
        return f"{EMOJIS.CONTEXT.APPROVE} Enabled"
    return f"{EMOJIS.CONTEXT.DENY} Disabled"


def _cat(
    value,
) -> str:
    return f"<#{value}>" if value else "*not set*"


def _roles(
    ids,
) -> str:
    ids = ids or []
    return " ".join(f"<@&{r}>" for r in ids) if ids else "*none*"


def _first_id(
    select,
) -> int | None:
    vals = getattr(select, "values", None) or []
    if not vals:
        return None
    return getattr(vals[0], "id", None)


def _parse_duration(
    raw: str | None,
) -> int | None:
    if not raw:
        return None
    raw = raw.strip().lower()
    if not raw or raw in {"0", "off", "none", "disable", "disabled"}:
        return 0
    m = re.fullmatch(r"(\d+)\s*([smhdw]?)", raw)
    if not m:
        return None
    n = int(m.group(1))
    return n * {"": 1, "s": 1, "m": 60, "h": 3600, "d": 86400, "w": 604800}[m.group(2)]


def _fmt_duration(
    secs,
) -> str:
    if not secs:
        return "*off*"
    for unit, label in ((86400, "d"), (3600, "h"), (60, "m")):
        if secs % unit == 0 and secs >= unit:
            return f"{secs // unit}{label}"
    return f"{secs}s"


async def _ensure_config(
    bot,
    guild_id: int,
) -> None:
    await bot.db.execute(
        "INSERT INTO tickets.config (guild_id, enabled) VALUES ($1, TRUE) "
        "ON CONFLICT (guild_id) DO UPDATE SET enabled = TRUE",
        guild_id,
    )


class _CategoriesModal(discord.ui.Modal):
    def __init__(
        self,
        wizard: "TicketSetupWizard",
    ):
        super().__init__(
            title="Categories & Logging",
        )
        self.wizard = wizard
        self.open_cat = discord.ui.ChannelSelect(
            channel_types=[discord.ChannelType.category],
            min_values=0,
            max_values=1,
        )
        self.closed_cat = discord.ui.ChannelSelect(
            channel_types=[discord.ChannelType.category],
            min_values=0,
            max_values=1,
        )
        self.log_ch = discord.ui.ChannelSelect(
            channel_types=[discord.ChannelType.text, discord.ChannelType.news],
            min_values=0,
            max_values=1,
        )
        self.add_item(
            discord.ui.Label(
                text="Open tickets category",
                description="Where new tickets are created. Leave blank to keep current.",
                component=self.open_cat,
            )
        )
        self.add_item(
            discord.ui.Label(
                text="Closed tickets category",
                description="Where tickets move when closed.",
                component=self.closed_cat,
            )
        )
        self.add_item(
            discord.ui.Label(
                text="Transcript log channel",
                description="Where transcripts and lifecycle logs are posted.",
                component=self.log_ch,
            )
        )

    async def on_submit(
        self,
        interaction: discord.Interaction,
    ):
        await self.wizard.bot.db.execute(
            """UPDATE tickets.config SET
                 category_id        = COALESCE($1, category_id),
                 closed_category_id = COALESCE($2, closed_category_id),
                 log_channel_id     = COALESCE($3, log_channel_id)
               WHERE guild_id = $4""",
            _first_id(self.open_cat),
            _first_id(self.closed_cat),
            _first_id(self.log_ch),
            self.wizard.guild_id,
        )
        await self.wizard.refresh(
            interaction,
        )


class _RolesModal(discord.ui.Modal):
    def __init__(
        self,
        wizard: "TicketSetupWizard",
    ):
        super().__init__(
            title="Support & Owner Roles",
        )
        self.wizard = wizard
        self.support = discord.ui.RoleSelect(
            min_values=0,
            max_values=25,
        )
        self.owner = discord.ui.RoleSelect(
            min_values=0,
            max_values=1,
        )
        self.add_item(
            discord.ui.Label(
                text="Support roles",
                description="Roles that can view, claim and manage every ticket.",
                component=self.support,
            )
        )
        self.add_item(
            discord.ui.Label(
                text="Ticket owner role",
                description="Auto-granted to a ticket creator while their ticket is open.",
                component=self.owner,
            )
        )

    async def on_submit(
        self,
        interaction: discord.Interaction,
    ):
        support_ids = [r.id for r in (getattr(self.support, "values", None) or [])]
        owner = (getattr(self.owner, "values", None) or [None])[0]
        if isinstance(owner, discord.Role) and (
            problem := role_grant_problem(owner, interaction.user)
        ):
            # Everyone who opens a ticket gets this role, so it must not carry any power.
            return await interaction.response.send_message(
                await tr(problem, role=owner.mention), ephemeral=True
            )
        await self.wizard.bot.db.execute(
            """UPDATE tickets.config SET
                 support_role_ids = COALESCE($1, support_role_ids),
                 owner_role_id    = COALESCE($2, owner_role_id)
               WHERE guild_id = $3""",
            support_ids or None,
            _first_id(self.owner),
            self.wizard.guild_id,
        )
        await self.wizard.refresh(
            interaction,
        )


class _BehaviorModal(discord.ui.Modal):
    FLAGS = [
        ("auto_pin", "Autopin", "Automatically pin the ticket control message."),
        ("claiming_enabled", "Claims", "Let staff claim tickets to handle them one-to-one."),
        ("claiming_public", "Public claims", "Show who claimed instead of hiding the ticket."),
        ("counting_enabled", "Ticket counting", "Use sequential ticket numbers."),
        ("rejoin_reopen", "Reopen on rejoin", "Reopen a ticket if the creator rejoins."),
        (
            "dm_on_delete",
            "DM on delete",
            "DM the creator a transcript when their ticket is deleted.",
        ),
        (
            "staff_limit_bypass",
            "Support ticket limit bypass",
            "Let support staff bypass the max-open limit.",
        ),
    ]

    def __init__(
        self,
        wizard: "TicketSetupWizard",
    ):
        super().__init__(
            title="Ticket Behavior",
        )
        self.wizard = wizard
        cfg = wizard.cfg
        self.delete_delay = discord.ui.TextInput(
            label="Delete delay (seconds, 0 = instant)",
            default=str(cfg.get("delete_delay_secs") or 0),
            required=False,
            max_length=6,
        )
        self.max_open = discord.ui.TextInput(
            label="Max open tickets per user",
            default=str(cfg.get("limit_per_user") or 1),
            required=False,
            max_length=4,
        )
        self.cooldown = discord.ui.TextInput(
            label="Cooldown between tickets (seconds, 0 = off)",
            default=str(cfg.get("cooldown_secs") or 0),
            required=False,
            max_length=6,
        )
        self.flags = discord.ui.CheckboxGroup(
            options=[
                discord.SelectOption(
                    label=label,
                    value=key,
                    description=desc[:100],
                    default=bool(cfg.get(key)),
                )
                for key, label, desc in self.FLAGS
            ],
            required=False,
            min_values=0,
            max_values=len(self.FLAGS),
        )
        self.add_item(self.delete_delay)
        self.add_item(self.max_open)
        self.add_item(self.cooldown)
        self.add_item(
            discord.ui.Label(
                text="Flags",
                description="Tick everything you want on; unticked features are turned off.",
                component=self.flags,
            )
        )

    async def on_submit(
        self,
        interaction: discord.Interaction,
    ):
        cfg = self.wizard.cfg

        def _int(field, default, lo, hi):
            raw = (field.value or "").strip()
            if not raw:
                return default
            try:
                return max(lo, min(int(raw), hi))
            except ValueError:
                return default

        delete_delay = _int(self.delete_delay, cfg.get("delete_delay_secs") or 0, 0, 86400)
        max_open = _int(self.max_open, cfg.get("limit_per_user") or 1, 1, 9999)
        cooldown = _int(self.cooldown, cfg.get("cooldown_secs") or 0, 0, 86400)
        selected = set(getattr(self.flags, "values", None) or [])
        await self.wizard.bot.db.execute(
            """UPDATE tickets.config SET
                 delete_delay_secs = $1, limit_per_user = $2, cooldown_secs = $3,
                 auto_pin = $4, claiming_enabled = $5, claiming_public = $6,
                 counting_enabled = $7, rejoin_reopen = $8, dm_on_delete = $9,
                 staff_limit_bypass = $10
               WHERE guild_id = $11""",
            delete_delay,
            max_open,
            cooldown,
            "auto_pin" in selected,
            "claiming_enabled" in selected,
            "claiming_public" in selected,
            "counting_enabled" in selected,
            "rejoin_reopen" in selected,
            "dm_on_delete" in selected,
            "staff_limit_bypass" in selected,
            self.wizard.guild_id,
        )
        await self.wizard.refresh(
            interaction,
        )


class _LimitsModal(discord.ui.Modal):
    def __init__(
        self,
        wizard: "TicketSetupWizard",
    ):
        super().__init__(
            title="Ticket Limits",
        )
        self.wizard = wizard
        cfg = wizard.cfg
        self.total = discord.ui.TextInput(
            label="Max total open tickets per user",
            placeholder="e.g. 5 (blank = unchanged)",
            default=str(cfg.get("max_total_tickets") or ""),
            required=False,
            max_length=4,
        )
        self.per_topic = discord.ui.TextInput(
            label="Max open tickets per topic per user",
            placeholder="e.g. 1 (blank = unchanged)",
            default=str(cfg.get("max_per_topic_tickets") or ""),
            required=False,
            max_length=4,
        )
        self.add_item(
            self.total,
        )
        self.add_item(
            self.per_topic,
        )

    async def on_submit(
        self,
        interaction: discord.Interaction,
    ):
        def _parse(
            field,
        ) -> int | None:
            raw = (field.value or "").strip()
            if not raw:
                return None
            try:
                return max(1, min(int(raw), 9999))
            except ValueError:
                return None

        await self.wizard.bot.db.execute(
            """UPDATE tickets.config SET
                 max_total_tickets         = COALESCE($1, max_total_tickets),
                 max_total_tickets_enabled = ($1 IS NOT NULL) OR max_total_tickets_enabled,
                 max_per_topic_tickets     = COALESCE($2, max_per_topic_tickets)
               WHERE guild_id = $3""",
            _parse(self.total),
            _parse(self.per_topic),
            self.wizard.guild_id,
        )
        await self.wizard.refresh(
            interaction,
        )


class _NewTopicModal(discord.ui.Modal):
    def __init__(
        self,
        wizard: "TicketSetupWizard",
    ):
        super().__init__(
            title="Create Topic",
        )
        self.wizard = wizard
        self.name = discord.ui.TextInput(
            label="Topic name",
            max_length=80,
            required=True,
        )
        self.description = discord.ui.TextInput(
            label="Description",
            style=discord.TextStyle.paragraph,
            required=False,
            max_length=200,
        )
        self.emoji = discord.ui.TextInput(
            label="Emoji (optional)",
            required=False,
            max_length=64,
        )
        self.add_item(
            self.name,
        )
        self.add_item(
            self.description,
        )
        self.add_item(
            self.emoji,
        )

    async def on_submit(
        self,
        interaction: discord.Interaction,
    ):
        name = self.name.value.strip()
        exists = await self.wizard.bot.db.fetchval(
            "SELECT 1 FROM tickets.topics WHERE guild_id = $1 AND LOWER(name) = LOWER($2)",
            self.wizard.guild_id,
            name,
        )
        if exists:
            return await interaction.response.send_message(
                f"A topic named **{name}** already exists.",
                ephemeral=True,
            )
        await self.wizard.bot.db.execute(
            """INSERT INTO tickets.topics (guild_id, name, description, emoji, hash)
               VALUES ($1, $2, $3, $4, $5)""",
            self.wizard.guild_id,
            name,
            self.description.value.strip() or None,
            self.emoji.value.strip() or None,
            secrets.token_hex(8),
        )
        await self.wizard.refresh(
            interaction,
        )


class _TopicBasicsModal(discord.ui.Modal):
    def __init__(
        self,
        wizard: "TopicWizard",
    ):
        super().__init__(
            title="Topic · Basics",
        )
        self.wizard = wizard
        t = wizard.topic
        self.name = discord.ui.TextInput(
            label="Name",
            default=t.get("name") or "",
            max_length=80,
        )
        self.description = discord.ui.TextInput(
            label="Description",
            style=discord.TextStyle.paragraph,
            default=t.get("description") or "",
            required=False,
            max_length=200,
        )
        self.emoji = discord.ui.TextInput(
            label="Emoji",
            default=t.get("emoji") or "",
            required=False,
            max_length=64,
        )
        self.category = discord.ui.ChannelSelect(
            channel_types=[discord.ChannelType.category],
            min_values=0,
            max_values=1,
        )
        self.add_item(
            self.name,
        )
        self.add_item(
            self.description,
        )
        self.add_item(
            self.emoji,
        )
        self.add_item(
            discord.ui.Label(
                text="Open category (blank = keep current)",
                component=self.category,
            )
        )

    async def on_submit(
        self,
        interaction: discord.Interaction,
    ):
        await self.wizard.bot.db.execute(
            """UPDATE tickets.topics SET
                 name = $1, description = $2, emoji = $3,
                 category_id = COALESCE($4, category_id)
               WHERE id = $5""",
            self.name.value.strip(),
            self.description.value.strip() or None,
            self.emoji.value.strip() or None,
            _first_id(self.category),
            self.wizard.topic_id,
        )
        await self.wizard.refresh(
            interaction,
        )


class _TopicAccessModal(discord.ui.Modal):
    def __init__(
        self,
        wizard: "TopicWizard",
    ):
        super().__init__(
            title="Topic · Roles & Access",
        )
        self.wizard = wizard
        t = wizard.topic
        self.support = discord.ui.RoleSelect(
            min_values=0,
            max_values=25,
        )
        self.required = discord.ui.RoleSelect(
            min_values=0,
            max_values=25,
        )
        self.trainees = discord.ui.RoleSelect(
            min_values=0,
            max_values=25,
        )
        self.require_all = discord.ui.CheckboxGroup(
            options=[
                discord.SelectOption(
                    label="Require ALL roles (instead of any)",
                    value="all",
                    default=bool(t.get("require_all_roles")),
                )
            ],
            required=False,
            min_values=0,
            max_values=1,
        )
        self.trainee_perms = discord.ui.CheckboxGroup(
            options=[
                discord.SelectOption(
                    label="Trainees can claim",
                    value="claim",
                    default=bool(t.get("trainees_can_claim")),
                ),
                discord.SelectOption(
                    label="Trainees can close",
                    value="close",
                    default=bool(t.get("trainees_can_close")),
                ),
                discord.SelectOption(
                    label="Trainees can speak",
                    value="speak",
                    default=bool(t.get("trainees_can_speak")),
                ),
            ],
            required=False,
            min_values=0,
            max_values=3,
        )
        self.add_item(
            discord.ui.Label(
                text="Support roles (added to topic_support_roles)",
                component=self.support,
            )
        )
        self.add_item(
            discord.ui.Label(
                text="Required roles to open",
                component=self.required,
            )
        )
        self.add_item(
            discord.ui.Label(
                text="Required-role mode",
                component=self.require_all,
            )
        )
        self.add_item(
            discord.ui.Label(
                text="Trainee roles",
                component=self.trainees,
            )
        )
        self.add_item(
            discord.ui.Label(
                text="Trainee permissions",
                component=self.trainee_perms,
            )
        )

    async def on_submit(
        self,
        interaction: discord.Interaction,
    ):
        db = self.wizard.bot.db
        tid = self.wizard.topic_id
        required = [r.id for r in (getattr(self.required, "values", None) or [])]
        trainees = [r.id for r in (getattr(self.trainees, "values", None) or [])]
        support = [r.id for r in (getattr(self.support, "values", None) or [])]
        tperms = set(getattr(self.trainee_perms, "values", None) or [])
        await db.execute(
            """UPDATE tickets.topics SET
                 required_role_ids = COALESCE($1, required_role_ids),
                 require_all_roles = $2,
                 trainee_role_ids  = COALESCE($3, trainee_role_ids),
                 trainees_can_claim = $4, trainees_can_close = $5, trainees_can_speak = $6
               WHERE id = $7""",
            required or None,
            bool(getattr(self.require_all, "values", None)),
            trainees or None,
            "claim" in tperms,
            "close" in tperms,
            "speak" in tperms,
            tid,
        )
        if support:
            await db.execute(
                "DELETE FROM tickets.topic_support_roles WHERE topic_id = $1",
                tid,
            )
            for rid in support:
                await db.execute(
                    "INSERT INTO tickets.topic_support_roles (topic_id, role_id) "
                    "VALUES ($1, $2) ON CONFLICT DO NOTHING",
                    tid,
                    rid,
                )
        await self.wizard.refresh(
            interaction,
        )


class _TopicBehaviorModal(discord.ui.Modal):
    OPTIONS = [
        ("creator_can_close", "Creator can close"),
        ("close_on_leave", "Auto-close when creator leaves"),
        ("keep_creator_visible", "Keep creator visible after claim"),
        ("keep_staff_visible_on_claim", "Keep staff visible after claim"),
        ("staff_can_speak_on_claim", "Staff can speak after claim"),
        ("allow_claim_takeovers", "Allow claim takeovers"),
    ]

    def __init__(
        self,
        wizard: "TopicWizard",
    ):
        super().__init__(
            title="Topic · Behavior",
        )
        self.wizard = wizard
        t = wizard.topic
        self.toggles = discord.ui.CheckboxGroup(
            options=[
                discord.SelectOption(
                    label=label,
                    value=key,
                    default=bool(t.get(key)),
                )
                for key, label in self.OPTIONS
            ],
            required=False,
            min_values=0,
            max_values=len(self.OPTIONS),
        )
        self.claim_effect = discord.ui.Select(
            options=[
                discord.SelectOption(
                    label=e.title(),
                    value=e,
                    default=(t.get("claim_effect") == e),
                )
                for e in _CLAIM_EFFECTS
            ],
            min_values=1,
            max_values=1,
        )
        self.close_perm = discord.ui.Select(
            options=[
                discord.SelectOption(
                    label=e.title(),
                    value=e,
                    default=(t.get("close_permission") == e),
                )
                for e in _CLOSE_PERMS
            ],
            min_values=1,
            max_values=1,
        )
        self.add_item(
            discord.ui.Label(
                text="Toggles",
                component=self.toggles,
            )
        )
        self.add_item(
            discord.ui.Label(
                text="Claim effect",
                component=self.claim_effect,
            )
        )
        self.add_item(
            discord.ui.Label(
                text="Who can close",
                component=self.close_perm,
            )
        )

    async def on_submit(
        self,
        interaction: discord.Interaction,
    ):
        selected = set(getattr(self.toggles, "values", None) or [])
        effect = (getattr(self.claim_effect, "values", None) or ["none"])[0]
        perm = (getattr(self.close_perm, "values", None) or ["support"])[0]
        await self.wizard.bot.db.execute(
            """UPDATE tickets.topics SET
                 creator_can_close = $1, close_on_leave = $2, keep_creator_visible = $3,
                 keep_staff_visible_on_claim = $4, staff_can_speak_on_claim = $5,
                 allow_claim_takeovers = $6, claim_effect = $7, close_permission = $8
               WHERE id = $9""",
            "creator_can_close" in selected,
            "close_on_leave" in selected,
            "keep_creator_visible" in selected,
            "keep_staff_visible_on_claim" in selected,
            "staff_can_speak_on_claim" in selected,
            "allow_claim_takeovers" in selected,
            effect,
            perm,
            self.wizard.topic_id,
        )
        await self.wizard.refresh(
            interaction,
        )


class _TopicAutomationModal(discord.ui.Modal):
    def __init__(
        self,
        wizard: "TopicWizard",
    ):
        super().__init__(
            title="Topic · Automation",
        )
        self.wizard = wizard
        t = wizard.topic
        self.inactivity = discord.ui.TextInput(
            label="Inactivity reminder (e.g. 12h, 0=off)",
            default=_fmt_duration(t.get("inactivity_secs")).replace("*off*", ""),
            required=False,
            max_length=8,
        )
        self.autoclose = discord.ui.TextInput(
            label="Auto-close after (e.g. 24h, 0=off)",
            default=_fmt_duration(t.get("auto_close_secs")).replace("*off*", ""),
            required=False,
            max_length=8,
        )
        self.autodelete = discord.ui.TextInput(
            label="Auto-delete after close (e.g. 48h, 0=off)",
            default=_fmt_duration(t.get("auto_delete_after_close_secs")).replace("*off*", ""),
            required=False,
            max_length=8,
        )
        self.add_item(
            self.inactivity,
        )
        self.add_item(
            self.autoclose,
        )
        self.add_item(
            self.autodelete,
        )

    async def on_submit(
        self,
        interaction: discord.Interaction,
    ):
        await self.wizard.bot.db.execute(
            """UPDATE tickets.topics SET
                 inactivity_secs = COALESCE($1, inactivity_secs),
                 auto_close_secs = COALESCE($2, auto_close_secs),
                 auto_delete_after_close_secs = COALESCE($3, auto_delete_after_close_secs)
               WHERE id = $4""",
            _parse_duration(self.inactivity.value),
            _parse_duration(self.autoclose.value),
            _parse_duration(self.autodelete.value),
            self.wizard.topic_id,
        )
        await self.wizard.refresh(
            interaction,
        )


class _TopicNamingModal(discord.ui.Modal):
    def __init__(
        self,
        wizard: "TopicWizard",
    ):
        super().__init__(
            title="Topic · Naming & Category",
        )
        self.wizard = wizard
        t = wizard.topic
        self.naming = discord.ui.TextInput(
            label="Channel name format",
            placeholder="ticket-{user}-{number}",
            default=t.get("channel_name_format_override") or t.get("naming_pattern") or "",
            required=False,
            max_length=100,
        )
        self.claim_rename = discord.ui.TextInput(
            label="Rename on claim",
            placeholder="claimed-{user}",
            default=t.get("claim_rename_template") or "",
            required=False,
            max_length=100,
        )
        self.close_rename = discord.ui.TextInput(
            label="Rename on close",
            placeholder="closed-{user}",
            default=t.get("close_rename_template") or "",
            required=False,
            max_length=100,
        )
        self.close_cat = discord.ui.ChannelSelect(
            channel_types=[discord.ChannelType.category],
            min_values=0,
            max_values=1,
        )
        self.add_item(
            self.naming,
        )
        self.add_item(
            self.claim_rename,
        )
        self.add_item(
            self.close_rename,
        )
        self.add_item(
            discord.ui.Label(
                text="Closed category (blank = keep)",
                component=self.close_cat,
            )
        )

    async def on_submit(
        self,
        interaction: discord.Interaction,
    ):
        await self.wizard.bot.db.execute(
            """UPDATE tickets.topics SET
                 channel_name_format_override = $1, naming_pattern = $1,
                 claim_rename_template = $2, close_rename_template = $3,
                 close_category_id = COALESCE($4, close_category_id)
               WHERE id = $5""",
            self.naming.value.strip() or None,
            self.claim_rename.value.strip() or None,
            self.close_rename.value.strip() or None,
            _first_id(self.close_cat),
            self.wizard.topic_id,
        )
        await self.wizard.refresh(
            interaction,
        )


class TopicWizard(discord.ui.LayoutView):
    PAGES = 5

    def __init__(
        self,
        cog,
        ctx,
        topic_id: int,
    ):
        super().__init__(
            timeout=300,
        )
        self.cog = cog
        self.ctx = ctx
        self.bot = ctx.bot
        self.guild_id = ctx.guild.id
        self.author_id = ctx.author.id
        self.topic_id = topic_id
        self.page = 0
        self.topic: dict = {}
        self.support_role_ids: list[int] = []

    async def interaction_check(
        self,
        interaction: discord.Interaction,
    ) -> bool:
        if interaction.user.id != self.author_id:
            await interaction.response.send_message(
                "Not your panel.",
                ephemeral=True,
            )
            return False
        return True

    async def load(
        self,
    ) -> None:
        row = await self.bot.db.fetchrow(
            "SELECT * FROM tickets.topics WHERE id = $1",
            self.topic_id,
        )
        self.topic = dict(row) if row else {}
        rows = await self.bot.db.fetch(
            "SELECT role_id FROM tickets.topic_support_roles WHERE topic_id = $1",
            self.topic_id,
        )
        self.support_role_ids = [r["role_id"] for r in rows]

    def _body(
        self,
    ) -> tuple[str, str]:
        t = self.topic
        name = t.get("name") or "Topic"
        if self.page == 0:
            return f"Topic · {name} — Basics", (
                f"**Name:** {name}\n"
                f"**Description:** {t.get('description') or '*none*'}\n"
                f"**Emoji:** {t.get('emoji') or '*none*'}\n"
                f"**Open category:** {_cat(t.get('category_id'))}"
            )
        if self.page == 1:
            return f"Topic · {name} — Roles & Access", (
                f"**Support roles:** {_roles(self.support_role_ids)}\n"
                f"**Required roles:** {_roles(t.get('required_role_ids'))} "
                f"({'all' if t.get('require_all_roles') else 'any'})\n"
                f"**Trainee roles:** {_roles(t.get('trainee_role_ids'))}\n"
                f"**Trainees:** claim {_tick(t.get('trainees_can_claim'))} · "
                f"close {_tick(t.get('trainees_can_close'))} · speak {_tick(t.get('trainees_can_speak'))}"
            )
        if self.page == 2:
            return f"Topic · {name} — Behavior", (
                f"**Creator can close:** {_yn(t.get('creator_can_close'))}\n"
                f"**Close on leave:** {_yn(t.get('close_on_leave'))}\n"
                f"**Keep creator visible:** {_yn(t.get('keep_creator_visible'))}\n"
                f"**Keep staff visible:** {_yn(t.get('keep_staff_visible_on_claim'))}\n"
                f"**Staff can speak after claim:** {_yn(t.get('staff_can_speak_on_claim'))}\n"
                f"**Claim takeovers:** {_yn(t.get('allow_claim_takeovers'))}\n"
                f"**Claim effect:** `{t.get('claim_effect') or 'none'}` · "
                f"**Who can close:** `{t.get('close_permission') or 'support'}`"
            )
        if self.page == 3:
            return f"Topic · {name} — Automation", (
                f"**Inactivity reminder:** {_fmt_duration(t.get('inactivity_secs'))}\n"
                f"**Auto-close:** {_fmt_duration(t.get('auto_close_secs'))}\n"
                f"**Auto-delete after close:** {_fmt_duration(t.get('auto_delete_after_close_secs'))}"
            )
        return f"Topic · {name} — Naming & Category", (
            f"**Name format:** `{t.get('channel_name_format_override') or t.get('naming_pattern') or 'ticket-{user}'}`\n"
            f"**Rename on claim:** `{t.get('claim_rename_template') or '*none*'}`\n"
            f"**Rename on close:** `{t.get('close_rename_template') or '*none*'}`\n"
            f"**Closed category:** {_cat(t.get('close_category_id'))}"
        )

    def _modal_for_page(
        self,
    ):
        return {
            0: _TopicBasicsModal,
            1: _TopicAccessModal,
            2: _TopicBehaviorModal,
            3: _TopicAutomationModal,
            4: _TopicNamingModal,
        }.get(self.page)

    def build(
        self,
    ) -> None:
        self.clear_items()
        title, body = self._body()
        c = discord.ui.Container(
            accent_colour=COLORS.NEUTRAL,
        )
        c.add_item(
            discord.ui.TextDisplay(
                f"## {title}",
            )
        )
        c.add_item(
            discord.ui.TextDisplay(
                f"-# Page {self.page + 1} of {self.PAGES}",
            )
        )
        c.add_item(
            discord.ui.Separator(),
        )
        c.add_item(
            discord.ui.TextDisplay(
                body,
            )
        )
        c.add_item(
            discord.ui.Separator(),
        )

        prev_btn = discord.ui.Button(
            label="Back",
            style=discord.ButtonStyle.secondary,
            emoji=_e_back(),
            disabled=self.page == 0,
        )
        prev_btn.callback = self._prev
        next_btn = discord.ui.Button(
            label="Next",
            style=discord.ButtonStyle.primary,
            emoji=_e_next(),
            disabled=self.page >= self.PAGES - 1,
        )
        next_btn.callback = self._next
        edit_btn = discord.ui.Button(
            label="Edit",
            style=discord.ButtonStyle.success,
            emoji=_e_edit(),
        )
        edit_btn.callback = self._edit
        c.add_item(
            discord.ui.ActionRow(
                prev_btn,
                next_btn,
                edit_btn,
            )
        )
        c.add_item(
            discord.ui.ActionRow(
                discord.ui.Button(
                    label="Open Dashboard",
                    style=discord.ButtonStyle.link,
                    # emoji=_e_dash(),
                    url=DASHBOARD_URL,
                )
            )
        )
        self.add_item(
            c,
        )

    async def refresh(
        self,
        interaction: discord.Interaction,
    ) -> None:
        await self.load()
        self.build()
        await interaction.response.edit_message(
            view=self,
        )

    async def _prev(
        self,
        interaction: discord.Interaction,
    ):
        self.page = max(0, self.page - 1)
        self.build()
        await interaction.response.edit_message(
            view=self,
        )

    async def _next(
        self,
        interaction: discord.Interaction,
    ):
        self.page = min(self.PAGES - 1, self.page + 1)
        self.build()
        await interaction.response.edit_message(
            view=self,
        )

    async def _edit(
        self,
        interaction: discord.Interaction,
    ):
        await interaction.response.send_modal(
            self._modal_for_page()(self),
        )

    async def start_from(
        self,
        interaction: discord.Interaction,
    ) -> None:
        await self.load()
        self.build()
        sent = False
        if not interaction.response.is_done():
            try:
                await interaction.response.send_message(
                    view=self,
                    ephemeral=True,
                )
                sent = True
            except discord.HTTPException:
                pass
        if not sent:
            try:
                await interaction.followup.send(
                    view=self,
                    ephemeral=True,
                )
            except discord.HTTPException:
                pass


class TicketSetupWizard(discord.ui.LayoutView):
    PAGES = 7

    def __init__(
        self,
        cog,
        ctx,
    ):
        super().__init__(
            timeout=300,
        )
        self.cog = cog
        self.ctx = ctx
        self.bot = ctx.bot
        self.guild_id = ctx.guild.id
        self.author_id = ctx.author.id
        self.page = 0
        self.cfg: dict = {}
        self.topics: list[dict] = []
        self.blacklist: list[dict] = []
        self.selected_topic_id: int | None = None
        self._opening_topic: bool = False

    async def interaction_check(
        self,
        interaction: discord.Interaction,
    ) -> bool:
        if interaction.user.id != self.author_id:
            await interaction.response.send_message(
                "This setup panel isn't yours.",
                ephemeral=True,
            )
            return False
        return True

    async def load(
        self,
    ) -> None:
        row = await self.bot.db.fetchrow(
            "SELECT * FROM tickets.config WHERE guild_id = $1",
            self.guild_id,
        )
        self.cfg = dict(row) if row else {}
        self.topics = [
            dict(r)
            for r in await self.bot.db.fetch(
                "SELECT * FROM tickets.topics WHERE guild_id = $1 ORDER BY weight DESC, name ASC",
                self.guild_id,
            )
        ]
        self.blacklist = [
            dict(r)
            for r in await self.bot.db.fetch(
                "SELECT user_id, reason FROM tickets.blacklist WHERE guild_id = $1 "
                "ORDER BY added_at DESC LIMIT 25",
                self.guild_id,
            )
        ]
        if self.selected_topic_id and not any(
            t["id"] == self.selected_topic_id for t in self.topics
        ):
            self.selected_topic_id = None

    def _page_body(
        self,
    ) -> tuple[str, str]:
        cfg = self.cfg
        if self.page == 0:
            return "Ticket Setup — Overview", (
                f"**Open category:** {_cat(cfg.get('category_id'))}\n"
                f"**Closed category:** {_cat(cfg.get('closed_category_id'))}\n"
                f"**Log channel:** {_cat(cfg.get('log_channel_id'))}\n"
                f"**Support roles:** {_roles(cfg.get('support_role_ids'))}\n"
                f"**Owner role:** {('<@&%s>' % cfg['owner_role_id']) if cfg.get('owner_role_id') else '*none*'}\n"
                f"**Claiming:** {_yn(cfg.get('claiming_enabled'))} "
                f"({'public' if cfg.get('claiming_public') else 'private'})\n"
                f"**Counting:** {_yn(cfg.get('counting_enabled'))}\n"
                f"**Topics:** {len(self.topics)} · **Blacklisted:** {len(self.blacklist)}"
            )
        if self.page == 1:
            return "Step 1 · Categories & Logging", (
                f"**Open category:** {_cat(cfg.get('category_id'))}\n"
                f"**Closed category:** {_cat(cfg.get('closed_category_id'))}\n"
                f"**Log channel:** {_cat(cfg.get('log_channel_id'))}\n\n"
                f"Press **Edit** to pick them."
            )
        if self.page == 2:
            return "Step 2 · Roles", (
                f"**Support roles:** {_roles(cfg.get('support_role_ids'))}\n"
                f"**Owner role:** {('<@&%s>' % cfg['owner_role_id']) if cfg.get('owner_role_id') else '*none*'}\n\n"
                f"Press **Edit** to choose roles."
            )
        if self.page == 3:
            return "Step 3 · Behavior", (
                f"**Delete delay:** {_fmt_duration(cfg.get('delete_delay_secs'))}\n"
                f"**Max open per user:** {cfg.get('limit_per_user') or 1}\n"
                f"**Cooldown:** {_fmt_duration(cfg.get('cooldown_secs'))}\n"
                f"**Autopin:** {_yn(cfg.get('auto_pin'))}\n"
                f"**Claiming:** {_yn(cfg.get('claiming_enabled'))} "
                f"({'public' if cfg.get('claiming_public') else 'private'})\n"
                f"**Counting:** {_yn(cfg.get('counting_enabled'))}\n"
                f"**Reopen on rejoin:** {_yn(cfg.get('rejoin_reopen'))}\n"
                f"**DM on delete:** {_yn(cfg.get('dm_on_delete'))}\n"
                f"**Support limit bypass:** {_yn(cfg.get('staff_limit_bypass'))}\n\n"
                f"Press **Edit** for the controls."
            )
        if self.page == 4:
            return "Step 4 · Limits", (
                f"**Max total per user:** {cfg.get('max_total_tickets') or '*unlimited*'}\n"
                f"**Max per topic per user:** {cfg.get('max_per_topic_tickets') or '*unlimited*'}\n\n"
                f"Press **Edit** to set limits."
            )
        if self.page == 5:
            lines = (
                "\n".join(
                    f"- {(t.get('emoji') + ' ') if t.get('emoji') else ''}**{t['name']}** — {_cat(t.get('category_id'))}"
                    for t in self.topics
                )
                or "*No topics yet — create one below.*"
            )
            return "Step 5 · Topics", (
                f"Create a topic, then select it and press **Edit Topic** to configure its "
                f"roles, trainees, automation, naming and behavior.\n\n{lines}"
            )
        bl = "\n".join(f"- <@{b['user_id']}>" for b in self.blacklist) or "*No one is blacklisted.*"
        return "Step 6 · Blacklist", (
            f"Pick members to block from opening tickets, or remove existing ones.\n\n{bl}"
        )

    def _modal_for_page(
        self,
    ):
        return {
            1: _CategoriesModal,
            2: _RolesModal,
            3: _BehaviorModal,
            4: _LimitsModal,
        }.get(self.page)

    def build(
        self,
    ) -> None:
        self.clear_items()
        title, body = self._page_body()
        c = discord.ui.Container(
            accent_colour=COLORS.NEUTRAL,
        )
        c.add_item(
            discord.ui.TextDisplay(
                f"## {title}",
            )
        )
        c.add_item(
            discord.ui.TextDisplay(
                f"-# Page {self.page + 1} of {self.PAGES}",
            )
        )
        c.add_item(
            discord.ui.Separator(),
        )
        c.add_item(
            discord.ui.TextDisplay(
                body,
            )
        )
        c.add_item(
            discord.ui.Separator(),
        )

        if self.page == 5 and self.topics:
            opts = [
                discord.SelectOption(
                    label=t["name"][:100],
                    value=str(t["id"]),
                    default=(t["id"] == self.selected_topic_id),
                    emoji=(t.get("emoji") or None),
                )
                for t in self.topics[:25]
            ]
            topic_select = discord.ui.Select(
                placeholder="Select a topic to edit...",
                options=opts,
                min_values=1,
                max_values=1,
            )
            topic_select.callback = self._select_topic
            c.add_item(
                discord.ui.ActionRow(
                    topic_select,
                )
            )
        if self.page == 6:
            add_select = discord.ui.UserSelect(
                placeholder="Add members to the blacklist...",
                min_values=0,
                max_values=25,
            )
            add_select.callback = self._blacklist_add
            c.add_item(
                discord.ui.ActionRow(
                    add_select,
                )
            )
            if self.blacklist:
                rem = discord.ui.Select(
                    placeholder="Remove someone from the blacklist...",
                    options=[
                        discord.SelectOption(
                            label=str(b["user_id"]),
                            value=str(b["user_id"]),
                        )
                        for b in self.blacklist[:25]
                    ],
                    min_values=0,
                    max_values=1,
                )
                rem.callback = self._blacklist_remove
                c.add_item(
                    discord.ui.ActionRow(
                        rem,
                    )
                )

        prev_btn = discord.ui.Button(
            label="Back",
            style=discord.ButtonStyle.secondary,
            emoji=_e_back(),
            disabled=self.page == 0,
        )
        prev_btn.callback = self._prev
        next_btn = discord.ui.Button(
            label="Next",
            style=discord.ButtonStyle.primary,
            emoji=_e_next(),
            disabled=self.page >= self.PAGES - 1,
        )
        next_btn.callback = self._next
        nav = [
            prev_btn,
            next_btn,
        ]
        if self._modal_for_page() is not None:
            edit_btn = discord.ui.Button(
                label="Edit",
                style=discord.ButtonStyle.success,
                emoji=_e_edit(),
            )
            edit_btn.callback = self._edit
            nav.append(
                edit_btn,
            )
        if self.page == 5:
            new_btn = discord.ui.Button(
                label="New Topic",
                style=discord.ButtonStyle.success,
                emoji=_e_new(),
            )
            new_btn.callback = self._new_topic
            nav.append(
                new_btn,
            )
            edit_topic = discord.ui.Button(
                label="Edit Topic",
                style=discord.ButtonStyle.primary,
                emoji=_e_edit(),
                disabled=not self.topics,
            )
            edit_topic.callback = self._edit_topic
            nav.append(
                edit_topic,
            )
        c.add_item(
            discord.ui.ActionRow(
                *nav,
            )
        )

        action = [
            discord.ui.Button(
                label="Open Dashboard",
                style=discord.ButtonStyle.link,
                # emoji=_e_dash(),
                url=DASHBOARD_URL,
            )
        ]
        if self.page == 0:
            send_btn = discord.ui.Button(
                label="Send Panel Here",
                style=discord.ButtonStyle.success,
                emoji=_e_send(),
            )
            send_btn.callback = self._send_panel
            action.append(
                send_btn,
            )
        c.add_item(
            discord.ui.ActionRow(
                *action,
            )
        )

        self.add_item(
            c,
        )

    async def refresh(
        self,
        interaction: discord.Interaction,
    ) -> None:
        await self.load()
        self.build()
        await interaction.response.edit_message(
            view=self,
        )

    async def _prev(
        self,
        interaction: discord.Interaction,
    ):
        self.page = max(0, self.page - 1)
        self.build()
        await interaction.response.edit_message(
            view=self,
        )

    async def _next(
        self,
        interaction: discord.Interaction,
    ):
        self.page = min(self.PAGES - 1, self.page + 1)
        self.build()
        await interaction.response.edit_message(
            view=self,
        )

    async def _edit(
        self,
        interaction: discord.Interaction,
    ):
        modal_cls = self._modal_for_page()
        if modal_cls is None:
            return await interaction.response.defer()
        await interaction.response.send_modal(
            modal_cls(self),
        )

    async def _select_topic(
        self,
        interaction: discord.Interaction,
    ):
        self.selected_topic_id = int(interaction.data["values"][0])
        try:
            await interaction.response.defer()
        except discord.HTTPException:
            pass

    async def _new_topic(
        self,
        interaction: discord.Interaction,
    ):
        await interaction.response.send_modal(
            _NewTopicModal(self),
        )

    async def _edit_topic(
        self,
        interaction: discord.Interaction,
    ):
        if not self.selected_topic_id:
            return await interaction.response.send_message(
                "Select a topic first.",
                ephemeral=True,
            )
        if self._opening_topic:
            try:
                await interaction.response.defer()
            except discord.HTTPException:
                pass
            return
        self._opening_topic = True
        try:
            await TopicWizard(
                self.cog,
                self.ctx,
                self.selected_topic_id,
            ).start_from(
                interaction,
            )
        finally:
            self._opening_topic = False

    async def _blacklist_add(
        self,
        interaction: discord.Interaction,
    ):
        for user in interaction.data.get("values") or []:
            try:
                uid = int(user)
            except (TypeError, ValueError):
                continue
            await self.bot.db.execute(
                """INSERT INTO tickets.blacklist (guild_id, user_id, reason, added_by)
                   VALUES ($1, $2, $3, $4) ON CONFLICT (guild_id, user_id) DO NOTHING""",
                self.guild_id,
                uid,
                "Added via setup wizard",
                self.author_id,
            )
        await self.refresh(
            interaction,
        )

    async def _blacklist_remove(
        self,
        interaction: discord.Interaction,
    ):
        vals = interaction.data.get("values") or []
        if vals:
            await self.bot.db.execute(
                "DELETE FROM tickets.blacklist WHERE guild_id = $1 AND user_id = $2",
                self.guild_id,
                int(vals[0]),
            )
        await self.refresh(
            interaction,
        )

    async def _send_panel(
        self,
        interaction: discord.Interaction,
    ):
        await interaction.response.defer()
        try:
            await self.cog.ticket_send(
                self.ctx,
                self.ctx.channel,
                code=None,
            )
            await interaction.followup.send(
                f"{EMOJIS.CONTEXT.APPROVE} Panel sent.",
                ephemeral=True,
            )
        except Exception as exc:
            await interaction.followup.send(
                f"Couldn't send the panel: {exc}",
                ephemeral=True,
            )

    async def start(
        self,
    ) -> None:
        await _ensure_config(
            self.bot,
            self.guild_id,
        )
        await self.load()
        self.build()
        await self.ctx.send(
            view=self,
        )
