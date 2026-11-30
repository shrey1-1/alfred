# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Optional

import discord
from discord import ui, CheckboxGroupOption, RadioGroupOption, SelectOption, TextStyle

from bot.slug.compat import resolve_locale, tr
from bot.slug.compat import COLORS
from cogs.setup.modules.application._base import role_grant_problem
from cogs.setup.modules.application._base import (
    load_config,
    load_responses,
    parse_options,
    resolve_select_bounds,
    file_rules,
)

if TYPE_CHECKING:
    from bot.slug.compat import Slug


async def _forms_for_guild(
    bot: "Slug",
    guild_id: int,
) -> list[dict]:
    rows = await bot.db.fetch(
        "SELECT * FROM applications.forms WHERE guild_id = $1 AND enabled = TRUE ORDER BY name",
        guild_id,
    )
    return [dict(r) for r in rows]


async def _fields_for_form(
    bot: "Slug",
    form_id: int,
) -> list[dict]:
    rows = await bot.db.fetch(
        'SELECT * FROM applications.fields WHERE form_id = $1 ORDER BY "position", id',
        form_id,
    )
    return [dict(r) for r in rows]


class _RenderCtx:
    def __init__(self, guild, member, channel) -> None:
        self.guild = guild
        self.author = member if member is not None else (guild.me if guild else None)
        self.channel = channel
        self.bot = guild.me._state._get_client() if guild and guild.me else None


def render_text(
    text: str,
    *,
    guild=None,
    member=None,
    channel=None,
) -> str:
    if not text:
        return text
    from bot.slug.parser.TagScript.executor import ActionExecutor

    try:
        return ActionExecutor._replace_placeholders(text, _RenderCtx(guild, member, channel))
    except Exception:
        return text


def render_message(
    code: str,
    *,
    guild=None,
    member=None,
    channel=None,
) -> tuple[str | None, list[discord.Embed]] | None:
    from bot.slug.parser.parser import EmbedParser
    from bot.slug.parser.TagScript.executor import ActionExecutor

    code = (code or "").strip()
    if not code:
        return None
    try:
        script = ActionExecutor._replace_placeholders(code, _RenderCtx(guild, member, channel))
        response = EmbedParser().parse(script)
        if response.embeds:
            return response.content, list(response.embeds)
        if response.content:
            return response.content, []
    except Exception:
        pass
    return None


def render_form_message(
    form: dict,
    *,
    guild=None,
    member=None,
    channel=None,
) -> tuple[str | None, list[discord.Embed]]:
    rendered = render_message(
        form.get("description") or "",
        guild=guild,
        member=member,
        channel=channel,
    )
    if rendered is not None:
        return rendered

    fallback = discord.Embed(
        title=(
            render_text(
                form.get("name") or "Application", guild=guild, member=member, channel=channel
            )
        )[:256]
        or "Application",
        color=COLORS.NEUTRAL,
    )
    return None, [fallback]


def _split_fields(
    fields: list[dict],
) -> tuple[list[dict], list[dict]]:
    text_like = [f for f in fields if f["field_type"] in ("short_text", "long_text")]
    component = [f for f in fields if f["field_type"] not in ("short_text", "long_text")]
    return text_like, component


def _emoji(raw):
    if not raw:
        return None
    try:
        return discord.PartialEmoji.from_str(str(raw))
    except Exception:
        return None


def _select_options(
    cfg: dict,
) -> list[SelectOption]:
    return [
        SelectOption(
            label=o["label"],
            value=o["value"],
            description=o.get("description"),
            emoji=_emoji(o.get("emoji")),
        )
        for o in parse_options(cfg)
    ]


def _radio_options(
    cfg: dict,
) -> list[RadioGroupOption]:
    return [
        RadioGroupOption(
            label=o["label"],
            value=o["value"],
            description=o.get("description"),
        )
        for o in parse_options(cfg)
    ]


def _checkbox_options(
    cfg: dict,
) -> list[CheckboxGroupOption]:
    return [
        CheckboxGroupOption(
            label=o["label"],
            value=o["value"],
            description=o.get("description"),
        )
        for o in parse_options(cfg)
    ]


class ApplicationModal(ui.Modal):
    def __init__(
        self,
        bot: "Slug",
        form: dict,
        fields: list[dict],
    ) -> None:
        super().__init__(
            title=f"Apply: {form['name']}"[:45],
            timeout=900,
        )
        self.bot = bot
        self.form = form
        self.fields_meta: list[dict] = []

        text_like, component = _split_fields(fields)
        room = 5
        chosen: list[dict] = []
        for f in text_like:
            if room <= 0:
                break
            chosen.append(f)
            room -= 1
        for f in component:
            if room <= 0:
                break
            chosen.append(f)
            room -= 1

        for field in chosen:
            self._add_field(field)

    def _add_field(
        self,
        field: dict,
    ) -> None:
        ft = field["field_type"]
        label = field["label"][:45]
        req = bool(field["required"])
        cfg = load_config(field.get("config"))
        desc = cfg.get("placeholder") or cfg.get("description") or None
        meta = {"label": field["label"], "key": field["key"], "type": ft}

        if ft == "long_text":
            self.add_item(
                ui.Label(
                    text=label,
                    description=desc,
                    component=ui.TextInput(
                        style=TextStyle.paragraph,
                        required=req,
                        max_length=1024,
                    ),
                )
            )
        elif ft == "short_text":
            self.add_item(
                ui.Label(
                    text=label,
                    description=desc,
                    component=ui.TextInput(
                        style=TextStyle.short,
                        required=req,
                        max_length=256,
                    ),
                )
            )
        elif ft == "checkbox":
            self.add_item(
                ui.Label(
                    text=label,
                    description=desc,
                    component=ui.Checkbox(default=False),
                )
            )
        elif ft == "checkbox_group":
            opts = _checkbox_options(cfg)
            lo, hi = resolve_select_bounds(cfg=cfg, required=req, option_count=len(opts))
            self.add_item(
                ui.Label(
                    text=label,
                    description=desc,
                    component=ui.CheckboxGroup(
                        options=opts,
                        required=req,
                        min_values=lo,
                        max_values=hi,
                    ),
                )
            )
        elif ft == "radio":
            self.add_item(
                ui.Label(
                    text=label,
                    description=desc,
                    component=ui.RadioGroup(
                        options=_radio_options(cfg),
                        required=req,
                    ),
                )
            )
        elif ft == "select":
            opts = _select_options(cfg)
            lo, hi = resolve_select_bounds(cfg=cfg, required=req, option_count=len(opts))
            self.add_item(
                ui.Label(
                    text=label,
                    description=desc,
                    component=ui.Select(
                        options=opts,
                        min_values=lo,
                        max_values=hi,
                        placeholder=desc or "Select an option",
                    ),
                )
            )
        elif ft == "role_select":
            lo, hi = resolve_select_bounds(cfg=cfg, required=req, option_count=0)
            self.add_item(
                ui.Label(
                    text=label,
                    description=desc,
                    component=ui.RoleSelect(
                        min_values=lo,
                        max_values=hi,
                        placeholder="Select a role",
                    ),
                )
            )
        elif ft == "user_select":
            lo, hi = resolve_select_bounds(cfg=cfg, required=req, option_count=0)
            self.add_item(
                ui.Label(
                    text=label,
                    description=desc,
                    component=ui.UserSelect(
                        min_values=lo,
                        max_values=hi,
                        placeholder="Select a user",
                    ),
                )
            )
        elif ft == "channel_select":
            lo, hi = resolve_select_bounds(cfg=cfg, required=req, option_count=0)
            self.add_item(
                ui.Label(
                    text=label,
                    description=desc,
                    component=ui.ChannelSelect(
                        min_values=lo,
                        max_values=hi,
                        placeholder="Select a channel",
                    ),
                )
            )
        elif ft == "file_upload":
            rules = file_rules(cfg)
            meta["file_rules"] = rules
            self.add_item(
                ui.Label(
                    text=label,
                    description=desc,
                    component=ui.FileUpload(
                        required=req,
                        min_values=rules["min"] if rules["min"] else (1 if req else 0),
                        max_values=rules["max"],
                    ),
                )
            )
        else:
            return
        self.fields_meta.append(meta)

    def _file_attachments(self) -> dict[int, list]:
        out: dict[int, list] = {}
        for i, child in enumerate(self.children):
            if i >= len(self.fields_meta):
                continue
            comp = child.component if isinstance(child, ui.Label) else child
            if isinstance(comp, ui.FileUpload):
                out[i] = list(
                    getattr(comp, "attachments", None) or getattr(comp, "values", None) or []
                )
        return out

    def _collect(self) -> list[dict]:
        out: list[dict] = []
        for i, child in enumerate(self.children):
            if i >= len(self.fields_meta):
                continue
            meta = self.fields_meta[i]
            value = ""
            comp = child.component if isinstance(child, ui.Label) else child
            if isinstance(comp, ui.TextInput):
                value = (comp.value or "").strip()
            elif isinstance(comp, ui.Checkbox):
                value = "Yes" if comp.value else "No"
            elif isinstance(comp, ui.RadioGroup):
                if hasattr(comp, "value"):
                    value = comp.value or ""
                elif hasattr(comp, "values"):
                    vals = getattr(comp, "values", []) or []
                    value = vals[0] if vals else ""
            elif isinstance(comp, ui.FileUpload):
                files = getattr(comp, "attachments", None) or getattr(comp, "values", None) or []
                value = ", ".join(getattr(f, "url", str(f)) for f in files)
            elif hasattr(comp, "values"):
                vals = getattr(comp, "values", []) or []
                value = ", ".join(getattr(v, "name", str(v)) for v in vals)
            out.append({"label": meta["label"], "value": value or "—"})
        return out

    def _validate_files(self) -> Optional[tuple[str, dict]]:
        attachments = self._file_attachments()
        for i, files in attachments.items():
            meta = self.fields_meta[i]
            rules = meta.get("file_rules") or {}
            label = meta["label"]
            allowed = rules.get("types") or []
            image_only = rules.get("image_only")
            max_mb = rules.get("max_mb") or 0
            hi = rules.get("max") or 1
            lo = rules.get("min") or 0

            if len(files) > hi:
                return "config.application.apply.file_too_many", {"field": label, "max": hi}
            if len(files) < lo:
                return "config.application.apply.file_too_few", {"field": label, "min": lo}
            for f in files:
                fname = getattr(f, "filename", "") or ""
                ext = fname.rsplit(".", 1)[-1].lower() if "." in fname else ""
                ctype = (getattr(f, "content_type", "") or "").lower()
                size = getattr(f, "size", 0) or 0
                if image_only and not ctype.startswith("image/"):
                    return "config.application.apply.file_images_only", {"field": label}
                if allowed and ext not in allowed:
                    return "config.application.apply.file_bad_type", {
                        "field": label,
                        "types": ", ".join(allowed),
                    }
        return None

    async def on_submit(
        self,
        interaction: discord.Interaction,
    ) -> None:
        await interaction.response.defer(ephemeral=True)
        guild = interaction.guild
        locale = await resolve_locale(
            self.bot,
            user_id=interaction.user.id,
            guild_id=guild.id if guild else None,
        )

        form = await self.bot.db.fetchrow(
            "SELECT * FROM applications.forms WHERE id = $1",
            self.form["id"],
        )
        if not form or not form["enabled"]:
            return await interaction.followup.send(
                await tr("config.application.apply.unavailable", locale=locale),
                ephemeral=True,
            )
        if not form["review_channel_id"]:
            return await interaction.followup.send(
                await tr("config.application.apply.no_channel", locale=locale),
                ephemeral=True,
            )

        mode = form["resubmit_mode"]
        if mode in ("pending", "once"):
            statuses = ("pending",) if mode == "pending" else ("pending", "approved", "rejected")
            existing = await self.bot.db.fetchval(
                "SELECT 1 FROM applications.submissions WHERE form_id = $1 AND user_id = $2 AND status = ANY($3::text[]) LIMIT 1",
                form["id"],
                interaction.user.id,
                list(statuses),
            )
            if existing:
                key = (
                    "config.application.apply.pending_exists"
                    if mode == "pending"
                    else "config.application.apply.already_applied"
                )
                return await interaction.followup.send(
                    await tr(key, locale=locale),
                    ephemeral=True,
                )

        channel = guild.get_channel(form["review_channel_id"])
        if not isinstance(channel, discord.TextChannel):
            return await interaction.followup.send(
                await tr("config.application.apply.no_channel", locale=locale),
                ephemeral=True,
            )

        file_error = self._validate_files()
        if file_error is not None:
            key, fmt = file_error
            return await interaction.followup.send(
                await tr(key, locale=locale, **fmt),
                ephemeral=True,
            )

        responses = self._collect()
        submission_id = await self.bot.db.fetchval(
            "INSERT INTO applications.submissions (form_id, guild_id, user_id, responses) "
            "VALUES ($1, $2, $3, $4::jsonb) RETURNING id",
            form["id"],
            guild.id,
            interaction.user.id,
            json.dumps(responses),
        )

        title = render_text(form["name"], guild=guild, member=interaction.user, channel=channel)
        container_items = _submission_container_items(
            form, interaction.user, responses, title=title, submission_id=submission_id
        )
        from cogs.setup.modules.application.views import ApplicationReviewView

        view = ApplicationReviewView(submission_id)
        view.add_item(ui.Container(*container_items))

        msg = await channel.send(
            view=view,
        )
        await self.bot.db.execute(
            "UPDATE applications.submissions SET message_id = $1 WHERE id = $2",
            msg.id,
            submission_id,
        )
        await _log_submission(self.bot, dict(form), interaction.user, responses)
        await interaction.followup.send(
            await tr("config.application.apply.submitted", locale=locale, name=form["name"]),
            ephemeral=True,
        )


def _submission_container_items(
    form: dict,
    user,
    responses: list[dict],
    *,
    status: str = "pending",
    reviewer=None,
    title: str | None = None,
    submission_id: int | None = None,
) -> list:
    heading = title or form.get("name") or "Application"

    items = []
    items.append(ui.TextDisplay(f"### 📩 {heading}"))
    items.append(ui.Separator())

    items.append(ui.TextDisplay(f"**Applicant:** {user.mention} (`{user.id}`)"))
    items.append(ui.Separator())

    gallery_urls = []

    for item in responses[:23]:
        val = item.get("value") or "—"
        is_url_only = False
        urls = []
        if val.startswith("http://") or val.startswith("https://"):
            urls = val.split(", ")
            if all(u.startswith("http") for u in urls):
                is_url_only = True
                for u in urls:
                    clean_u = u.split("?")[0].lower()
                    if any(
                        clean_u.endswith(ext)
                        for ext in [".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp"]
                    ):
                        gallery_urls.append(u)

        label = item.get("label", "—")[:256]
        if is_url_only:
            all_images = all(
                any(
                    u.split("?")[0].lower().endswith(ext)
                    for ext in [".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp"]
                )
                for u in urls
            )
            if all_images and urls:
                items.append(ui.TextDisplay(f"**{label}**"))
            else:
                items.append(ui.TextDisplay(f"**{label}**\n" + "\n".join(urls)[:1000]))
        else:
            items.append(ui.TextDisplay(f"**{label}**\n```\n{val[:1000]}\n```"))

    if gallery_urls:
        gallery_items = [
            discord.MediaGalleryItem(media=discord.UnfurledMediaItem(url=u)) for u in gallery_urls
        ]
        items.append(ui.MediaGallery(*gallery_items))

    if status == "approved" and reviewer:
        items.append(ui.Separator())
        items.append(ui.TextDisplay(f"✅ *Approved by {reviewer.mention}*"))
    elif status == "rejected" and reviewer:
        items.append(ui.Separator())
        items.append(ui.TextDisplay(f"❌ *Rejected by {reviewer.mention}*"))
    elif status == "pending" and submission_id is not None:
        items.append(ui.Separator())
        items.append(
            ui.ActionRow(
                ApplicationDecision(submission_id, "approve"),
                ApplicationDecision(submission_id, "reject"),
            )
        )

    return items


async def _log_submission(
    bot: "Slug",
    form: dict,
    applicant,
    responses: list[dict],
) -> None:
    if not form.get("log_channel_id"):
        return
    guild = bot.get_guild(form["guild_id"])
    if not guild:
        return
    channel = guild.get_channel(form["log_channel_id"])
    if not isinstance(channel, discord.TextChannel):
        return
    embed = discord.Embed(
        title="Application Submitted",
        description=f"**Form:** {form['name']}",
        color=COLORS.NEUTRAL,
        timestamp=datetime.now(timezone.utc),
    )
    embed.add_field(
        name="Applicant",
        value=f"{applicant} (`{applicant.id}`)",
        inline=True,
    )
    for item in responses[:24]:
        label = item.get("label", "—")[:256]
        val = item.get("value") or "—"
        embed.add_field(name=label, value=val[:1024], inline=False)
    try:
        await channel.send(embed=embed)
    except discord.HTTPException:
        pass


async def _log_decision(
    bot: "Slug",
    form: dict,
    submission: dict,
    applicant,
    reviewer,
    approved: bool,
) -> None:
    if not form.get("log_channel_id"):
        return
    guild = bot.get_guild(form["guild_id"])
    if not guild:
        return
    channel = guild.get_channel(form["log_channel_id"])
    if not isinstance(channel, discord.TextChannel):
        return
    color = 0x57F287 if approved else 0xE74C3C
    verb = "Approved" if approved else "Rejected"
    embed = discord.Embed(
        title=f"Application {verb}",
        description=f"**Form:** {form['name']}",
        color=color,
        timestamp=datetime.now(timezone.utc),
    )
    embed.add_field(
        name="Applicant",
        value=f"{applicant} (`{applicant.id if hasattr(applicant, 'id') else '?'}`)",
        inline=True,
    )
    embed.add_field(
        name="Reviewer",
        value=f"{reviewer} (`{reviewer.id}`)",
        inline=True,
    )
    from cogs.setup.modules.application._base import load_responses

    responses = load_responses(submission.get("responses"))
    for item in responses[:23]:
        label = item.get("label", "—")[:256]
        val = item.get("value") or "—"
        embed.add_field(name=label, value=val[:1024], inline=False)
    try:
        await channel.send(embed=embed)
    except discord.HTTPException:
        pass


class ApplicationReviewView(ui.LayoutView):
    def __init__(
        self,
        submission_id: int,
    ) -> None:
        super().__init__(timeout=None)


class ApplicationDecision(
    ui.DynamicItem[ui.Button],
    template=r"^app:review:(?P<sid>\d+):(?P<action>approve|reject)$",
):
    def __init__(
        self,
        submission_id: int,
        action: str,
    ) -> None:
        approve = action == "approve"
        super().__init__(
            ui.Button(
                style=discord.ButtonStyle.secondary,
                label="Approve" if approve else "Reject",
                emoji="✅" if approve else "❌",
                custom_id=f"app:review:{submission_id}:{action}",
            )
        )
        self.submission_id = submission_id
        self.action = action

    @classmethod
    async def from_custom_id(
        cls,
        interaction,
        item,
        match,
        /,
    ):
        return cls(int(match["sid"]), match["action"])

    async def callback(
        self,
        interaction: discord.Interaction,
    ) -> None:
        bot = interaction.client
        locale = await resolve_locale(
            bot,
            user_id=interaction.user.id,
            guild_id=interaction.guild.id if interaction.guild else None,
        )

        perms = interaction.user.guild_permissions
        if not (perms.manage_guild or perms.administrator):
            return await interaction.response.send_message(
                await tr("config.application.review.no_perms", locale=locale),
                ephemeral=True,
            )

        # Scoped to this server: the id comes from the button, so never trust it alone.
        sub = await bot.db.fetchrow(
            "SELECT * FROM applications.submissions WHERE id = $1 AND guild_id = $2",
            self.submission_id,
            interaction.guild.id,
        )
        if not sub:
            return await interaction.response.send_message(
                await tr("config.application.review.not_found", locale=locale),
                ephemeral=True,
            )
        if sub["status"] != "pending":
            return await interaction.response.send_message(
                await tr(
                    "config.application.review.already_decided", locale=locale, status=sub["status"]
                ),
                ephemeral=True,
            )

        form = await bot.db.fetchrow(
            "SELECT * FROM applications.forms WHERE id = $1 AND guild_id = $2",
            sub["form_id"],
            interaction.guild.id,
        )
        approved = self.action == "approve"
        member = interaction.guild.get_member(sub["user_id"])
        if member is None:
            try:
                member = await interaction.guild.fetch_member(sub["user_id"])
            except discord.HTTPException:
                member = None

        granted_role = None  # only what was actually given; the DM says so
        if approved and form and form["role_id"] and member:
            role = interaction.guild.get_role(form["role_id"])
            # Checked again here: the role's permissions may have changed since it was set.
            if role and not role_grant_problem(role, interaction.user):
                try:
                    await member.add_roles(
                        role,
                        reason=f"Application approved by {interaction.user}",
                    )
                    granted_role = role
                except discord.HTTPException:
                    pass

        await bot.db.execute(
            "UPDATE applications.submissions SET status = $1, reviewer_id = $2, decided_at = NOW()"
            " WHERE id = $3 AND guild_id = $4",
            "approved" if approved else "rejected",
            interaction.user.id,
            self.submission_id,
            interaction.guild.id,
        )

        responses = load_responses(sub["responses"])
        applicant = member or interaction.guild.get_member(sub["user_id"])
        display = applicant or (await bot.fetch_user(sub["user_id"]))
        title = render_text(
            form["name"], guild=interaction.guild, member=display, channel=interaction.channel
        )
        container_items = _submission_container_items(
            dict(form),
            display,
            responses,
            status="approved" if approved else "rejected",
            reviewer=interaction.user,
            title=title,
        )

        new_view = ui.LayoutView(timeout=None)
        new_view.add_item(ui.Container(*container_items))

        try:
            await interaction.response.edit_message(embed=None, view=new_view)
        except discord.HTTPException:
            pass

        if member:
            try:
                msg_content = ""
                if approved and granted_role:
                    msg_content = await tr(
                        "config.application.review.dm_approved",
                        locale=locale,
                        form=form["name"],
                        role=granted_role.name,
                    )
                elif approved:
                    msg_content = await tr(
                        "config.application.review.dm_approved_norole",
                        locale=locale,
                        form=form["name"],
                    )
                else:
                    msg_content = await tr(
                        "config.application.review.dm_rejected",
                        locale=locale,
                        form=form["name"],
                    )

                dm_color = 0x57F287 if approved else 0xE74C3C
                dm_embed = discord.Embed(description=msg_content, color=dm_color)

                dm_view = ui.View()
                dm_view.add_item(
                    ui.Button(
                        style=discord.ButtonStyle.secondary,
                        label=f"Sent from - {interaction.guild.name}",
                        disabled=True,
                    )
                )
                await member.send(embed=dm_embed, view=dm_view)
            except discord.HTTPException:
                pass

        await _log_decision(
            bot,
            dict(form),
            dict(sub),
            display,
            interaction.user,
            approved,
        )


async def _load_applyable_form(
    bot: "Slug",
    form_id: int,
    guild_id: int,
) -> tuple[dict | None, list[dict], str | None]:
    form = await bot.db.fetchrow(
        "SELECT * FROM applications.forms WHERE id = $1",
        form_id,
    )
    if not form or not form["enabled"] or form["guild_id"] != guild_id:
        return None, [], "config.application.apply.unavailable"
    fields = await _fields_for_form(bot, form["id"])
    if not fields:
        return dict(form), [], "config.application.apply.no_questions"
    return dict(form), fields, None


async def _open_form_modal(
    interaction: discord.Interaction,
    form_id: int,
) -> None:
    """Validate a form and open its application modal directly."""
    bot = interaction.client
    locale = await resolve_locale(
        bot,
        user_id=interaction.user.id,
        guild_id=interaction.guild.id if interaction.guild else None,
    )
    form, fields, error_key = await _load_applyable_form(bot, form_id, interaction.guild.id)
    if error_key:
        return await interaction.response.send_message(
            await tr(error_key, locale=locale),
            ephemeral=True,
        )
    await interaction.response.send_modal(ApplicationModal(bot, form, fields))


def _form_option(
    form: dict,
    *,
    guild=None,
) -> SelectOption:
    label = render_text(form.get("panel_label") or form.get("name") or "Application", guild=guild)
    desc = render_text(form.get("panel_description") or "", guild=guild)
    emoji = None
    raw_emoji = form.get("panel_emoji")
    if raw_emoji:
        try:
            emoji = discord.PartialEmoji.from_str(raw_emoji)
        except Exception:
            emoji = None
    return SelectOption(
        label=(label or "Application")[:100],
        value=str(form["id"]),
        description=(desc[:100] or None),
        emoji=emoji,
    )


class ApplicationApplySelect(ui.Select):
    def __init__(
        self,
        forms: list[dict] | None = None,
        *,
        guild=None,
    ) -> None:
        if forms:
            options = [_form_option(f, guild=guild) for f in forms[:25]]
        else:
            options = [SelectOption(label="…", value="0")]
        super().__init__(
            placeholder="Select an application to apply for…",
            min_values=1,
            max_values=1,
            options=options,
            custom_id="application:apply_select",
        )

    async def callback(
        self,
        interaction: discord.Interaction,
    ) -> None:
        await _open_form_modal(interaction, int(self.values[0]))


class ApplicationPanelView(ui.View):
    def __init__(
        self,
        bot: "Slug",
        forms: list[dict] | None = None,
        *,
        guild=None,
    ) -> None:
        super().__init__(timeout=None)
        self.bot = bot
        self.add_item(ApplicationApplySelect(forms, guild=guild))


class ApplicationFormPanelView(ui.View):
    def __init__(
        self,
        form_id: int,
    ) -> None:
        super().__init__(timeout=None)
        self.add_item(ApplicationFormApply(form_id))


class ApplicationFormApply(
    ui.DynamicItem[ui.Button],
    template=r"^app:apply:(?P<fid>\d+)$",
):
    def __init__(
        self,
        form_id: int,
    ) -> None:
        super().__init__(
            ui.Button(
                label="Apply",
                style=discord.ButtonStyle.primary,
                emoji="📝",
                custom_id=f"app:apply:{form_id}",
            )
        )
        self.form_id = form_id

    @classmethod
    async def from_custom_id(
        cls,
        interaction,
        item,
        match,
        /,
    ):
        return cls(int(match["fid"]))

    async def callback(
        self,
        interaction: discord.Interaction,
    ) -> None:
        await _open_form_modal(interaction, self.form_id)
