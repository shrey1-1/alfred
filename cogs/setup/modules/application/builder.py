# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

import json

from cogs.setup.modules._header import *
from cogs.setup.modules.application._base import (
    FIELDS_LIMIT,
    FILE_TYPE_GROUPS,
    resolve_field_type,
    load_config,
    parse_options,
    file_rules,
)
from cogs.setup.modules.application.commands import ApplicationCommandsMixin
from cogs.setup.modules.application.settings import (
    ApplicationSettingsMixin,
    _validate_tagscript,
)
from cogs.setup.modules.application.views import (
    ApplicationPanelView,
    ApplicationFormPanelView,
    ApplicationApplySelect,
    _forms_for_guild,
    render_form_message,
    render_message,
)

_TYPE_LABELS = {
    "short_text": "Short Text",
    "long_text": "Paragraph",
    "radio": "Radio (single)",
    "select": "Dropdown (single)",
    "checkbox": "Checkbox (yes/no)",
    "checkbox_group": "Multi-select",
    "role_select": "Role Picker",
    "user_select": "User Picker",
    "channel_select": "Channel Picker",
    "file_upload": "File Upload",
}

_NEEDS_OPTIONS = ("radio", "select", "checkbox_group")
_CONFIGURABLE = ("file_upload", "role_select", "user_select", "channel_select")
_HAS_SELECT_BOUNDS = ("select", "checkbox_group", "role_select", "user_select", "channel_select")


class _AddFieldModal(discord.ui.Modal, title="Add Question"):
    def __init__(
        self,
        manager: "FormBuilder",
    ) -> None:
        super().__init__()
        self.manager = manager
        self.label = discord.ui.TextInput(
            label="Question / Label",
            max_length=45,
        )
        self.ftype = discord.ui.Select(
            options=[
                discord.SelectOption(
                    label=friendly,
                    value=ftype,
                    default=(ftype == "short_text"),
                )
                for ftype, friendly in _TYPE_LABELS.items()
            ],
            min_values=1,
            max_values=1,
        )
        self.ftype_label = discord.ui.Label(
            text="Type",
            description="What kind of answer this question expects.",
            component=self.ftype,
        )
        self.required = discord.ui.RadioGroup(
            options=[
                discord.RadioGroupOption(label="Yes", value="yes", default=True),
                discord.RadioGroupOption(label="No", value="no"),
            ],
            required=True,
        )
        self.required_label = discord.ui.Label(
            text="Required?",
            description="Must the applicant answer this question?",
            component=self.required,
        )
        self.add_item(self.label)
        self.add_item(self.ftype_label)
        self.add_item(self.required_label)

    async def on_submit(
        self,
        interaction: discord.Interaction,
    ) -> None:
        ft = (
            resolve_field_type(self.ftype.values[0] if self.ftype.values else "short_text")
            or "short_text"
        )
        req = (self.required.value or "yes") == "yes"
        label = self.label.value.strip()[:45]
        key = re.sub(r"[^a-z0-9_]", "", label.lower().replace(" ", "_")) or "field"
        fields = await self.manager._fields()
        new_id = await self.manager.bot.db.fetchval(
            'INSERT INTO applications.fields (form_id, label, key, field_type, required, "position", config) '
            "VALUES ($1, $2, $3, $4, $5, $6, '{}'::jsonb) RETURNING id",
            self.manager.form_id,
            label,
            key,
            ft,
            req,
            len(fields),
        )
        if ft in _NEEDS_OPTIONS or ft in _CONFIGURABLE:
            await interaction.response.send_message(
                f"Added **{label}**. Click **Configure** and pick it to set "
                + ("its options." if ft in _NEEDS_OPTIONS else "its settings."),
                ephemeral=True,
            )
            await self.manager.refresh_from(interaction)
        else:
            await self.manager.refresh(interaction)


def _config_summary(field: dict) -> str:
    from ._base import load_config, resolve_select_bounds, file_rules

    cfg = load_config(field.get("config"))
    ft = field["field_type"]
    if ft in ("radio", "select", "checkbox_group"):
        opts = cfg.get("options", [])
        if isinstance(opts, str):
            opts = [o.strip() for o in opts.split(",") if o.strip()]
        count = len(opts)
        if ft in ("select", "checkbox_group"):
            lo, hi = resolve_select_bounds(cfg, required=field["required"], option_count=count)
            return f"{count} options (min: {lo}, max: {hi})"
        return f"{count} options"
    elif ft == "file_upload":
        rules = file_rules(cfg)
        types_str = ", ".join(rules["types"]) if rules["types"] else "any"
        max_mb_str = f", max {rules['max_mb']}MB" if rules["max_mb"] else ""
        return f"files: {rules['min']}-{rules['max']} ({types_str}{max_mb_str})"
    elif ft in ("role_select", "user_select", "channel_select"):
        lo, hi = resolve_select_bounds(cfg, required=field["required"], option_count=0)
        return f"select bounds (min: {lo}, max: {hi})"
    return ""


class _FieldEditorModal(discord.ui.Modal):
    def __init__(self, manager: "FormBuilder", field: dict) -> None:
        super().__init__(title="Configure Question")
        self.manager = manager
        self.field = field

        from ._base import load_config

        self.cfg = load_config(field.get("config"))

        self.placeholder_input = discord.ui.TextInput(
            label="Placeholder / Description",
            placeholder="Helpful hint for applicants...",
            default=self.cfg.get("placeholder") or self.cfg.get("description") or "",
            required=False,
            max_length=200,
        )
        self.add_item(self.placeholder_input)

        ft = field["field_type"]
        if ft in ("radio", "select", "checkbox_group"):
            existing_opts = self.cfg.get("options", [])
            if isinstance(existing_opts, list):
                raw_opts = []
                for o in existing_opts:
                    if isinstance(o, dict):
                        raw_opts.append(o.get("label") or o.get("value"))
                    else:
                        raw_opts.append(str(o))
                existing_opts = ", ".join(raw_opts)

            self.options_input = discord.ui.TextInput(
                label="Options (comma-separated)",
                placeholder="Option 1, Option 2, Option 3",
                default=existing_opts or "",
                required=True,
                max_length=400,
            )
            self.add_item(self.options_input)

            if ft in ("select", "checkbox_group"):
                sel_cfg = self.cfg.get("select") or {}
                self.bounds_input = discord.ui.TextInput(
                    label="Min & Max selections (comma-separated)",
                    placeholder="1, 1",
                    default=f"{sel_cfg.get('min', 1)}, {sel_cfg.get('max', 1)}",
                    required=False,
                    max_length=15,
                )
                self.add_item(self.bounds_input)

        elif ft == "file_upload":
            file_cfg = self.cfg.get("file") or {}
            existing_types = file_cfg.get("types", [])
            if isinstance(existing_types, list):
                existing_types = ", ".join(existing_types)

            self.file_types = discord.ui.TextInput(
                label="Allowed extensions (comma-separated)",
                placeholder="png, jpg, pdf OR images, documents",
                default=existing_types or "",
                required=False,
                max_length=150,
            )
            self.file_bounds = discord.ui.TextInput(
                label="Min & Max files, Max size MB (comma-separated)",
                placeholder="1, 3, 8",
                default=f"{file_cfg.get('min', 1)}, {file_cfg.get('max', 1)}, {file_cfg.get('max_mb', 8)}",
                required=False,
                max_length=30,
            )
            self.add_item(self.file_types)
            self.add_item(self.file_bounds)

        elif ft in ("role_select", "user_select", "channel_select"):
            sel_cfg = self.cfg.get("select") or {}
            self.bounds_input = discord.ui.TextInput(
                label="Min & Max selections (comma-separated)",
                placeholder="1, 1",
                default=f"{sel_cfg.get('min', 1)}, {sel_cfg.get('max', 1)}",
                required=False,
                max_length=15,
            )
            self.add_item(self.bounds_input)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        self.cfg["placeholder"] = self.placeholder_input.value.strip() or None
        self.cfg["description"] = self.placeholder_input.value.strip() or None

        ft = self.field["field_type"]
        if ft in ("radio", "select", "checkbox_group"):
            opts = [o.strip() for o in self.options_input.value.split(",") if o.strip()]
            self.cfg["options"] = opts

            if ft in ("select", "checkbox_group"):
                bounds = [b.strip() for b in self.bounds_input.value.split(",") if b.strip()]
                try:
                    lo = int(bounds[0])
                except (IndexError, ValueError):
                    lo = 1
                try:
                    hi = int(bounds[1])
                except (IndexError, ValueError):
                    hi = lo
                self.cfg["select"] = {"min": lo, "max": hi}

        elif ft == "file_upload":
            types = [
                t.strip().lower().lstrip(".") for t in self.file_types.value.split(",") if t.strip()
            ]
            bounds = [b.strip() for b in self.file_bounds.value.split(",") if b.strip()]
            try:
                lo = int(bounds[0])
            except (IndexError, ValueError):
                lo = 1
            try:
                hi = int(bounds[1])
            except (IndexError, ValueError):
                hi = lo
            try:
                max_mb = int(bounds[2])
            except (IndexError, ValueError):
                max_mb = 8

            self.cfg["file"] = {
                "types": types,
                "min": lo,
                "max": hi,
                "max_mb": max_mb,
                "image_only": any(t in ("png", "jpg", "jpeg", "gif", "images") for t in types),
            }

        elif ft in ("role_select", "user_select", "channel_select"):
            bounds = [b.strip() for b in self.bounds_input.value.split(",") if b.strip()]
            try:
                lo = int(bounds[0])
            except (IndexError, ValueError):
                lo = 1
            try:
                hi = int(bounds[1])
            except (IndexError, ValueError):
                hi = lo
            self.cfg["select"] = {"min": lo, "max": hi}

        await self.manager.bot.db.execute(
            "UPDATE applications.fields SET config = $1 WHERE id = $2",
            json.dumps(self.cfg),
            self.field["id"],
        )

        if not interaction.response.is_done():
            await interaction.response.send_message(
                f"Configured **{self.field['label']}**.", ephemeral=True
            )
        else:
            await interaction.followup.send(
                f"Configured **{self.field['label']}**.", ephemeral=True
            )
        await self.manager.refresh(interaction)


class _FieldEditorView:
    @classmethod
    async def open(
        cls, interaction: discord.Interaction, manager: "FormBuilder", field: dict
    ) -> None:
        modal = _FieldEditorModal(manager, field)
        await interaction.response.send_modal(modal)


class FormBuilder(discord.ui.View):
    def __init__(
        self,
        bot: "Slug",
        form: dict,
        author_id: int,
    ) -> None:
        super().__init__(timeout=300)
        self.bot = bot
        self.form_id = form["id"]
        self.form = form
        self.author_id = author_id
        self.message: discord.Message | None = None

    async def interaction_check(
        self,
        interaction: discord.Interaction,
    ) -> bool:
        if interaction.user.id != self.author_id:
            await interaction.response.send_message(
                "This isn't your builder.",
                ephemeral=True,
            )
            return False
        return True

    async def _fields(self) -> list[dict]:
        rows = await self.bot.db.fetch(
            'SELECT * FROM applications.fields WHERE form_id = $1 ORDER BY "position", id',
            self.form_id,
        )
        return [dict(r) for r in rows]

    async def embed(self) -> discord.Embed:
        fields = await self._fields()
        lines = []
        for i, f in enumerate(fields, 1):
            req = "" if f["required"] else " *(optional)*"
            summary = _config_summary(f)
            extra = f" — {summary}" if summary else ""
            lines.append(
                f"`{i}.` **{f['label']}** — {_TYPE_LABELS.get(f['field_type'], f['field_type'])}{req}{extra}"
            )
        embed = discord.Embed(
            title=f"Form Builder — {self.form['name']}",
            description="\n".join(lines) or "*No questions yet. Use **Add Question**.*",
            color=COLORS.NEUTRAL,
        )
        embed.set_footer(text=f"{len(fields)}/{FIELDS_LIMIT} questions")
        self._build_remove_select(fields)
        self._build_configure_select(fields)
        return embed

    async def refresh_from(
        self,
        interaction: discord.Interaction,
    ) -> None:
        embed = await self.embed()
        if self.message is not None:
            try:
                await self.message.edit(embed=embed, view=self)
            except discord.HTTPException:
                pass

    def _build_remove_select(
        self,
        fields: list[dict],
    ) -> None:
        for child in list(self.children):
            if (
                isinstance(child, discord.ui.Select)
                and getattr(child, "custom_id", "") == "builder_remove"
            ):
                self.remove_item(child)
        if not fields:
            return
        select = discord.ui.Select(
            placeholder="Remove a question…",
            min_values=1,
            max_values=1,
            custom_id="builder_remove",
            options=[
                discord.SelectOption(
                    label=f["label"][:100],
                    value=str(f["id"]),
                    description=_TYPE_LABELS.get(f["field_type"]),
                )
                for f in fields[:25]
            ],
        )
        select.callback = self._remove_callback
        self.add_item(select)

    def _build_configure_select(
        self,
        fields: list[dict],
    ) -> None:
        for child in list(self.children):
            if (
                isinstance(child, discord.ui.Select)
                and getattr(child, "custom_id", "") == "builder_configure"
            ):
                self.remove_item(child)
        configurable = [
            f
            for f in fields
            if f["field_type"] in _NEEDS_OPTIONS or f["field_type"] in _CONFIGURABLE
        ]
        if not configurable:
            return
        select = discord.ui.Select(
            placeholder="Configure a question…",
            min_values=1,
            max_values=1,
            custom_id="builder_configure",
            options=[
                discord.SelectOption(
                    label=f["label"][:100],
                    value=str(f["id"]),
                    description=_TYPE_LABELS.get(f["field_type"]),
                )
                for f in configurable[:25]
            ],
        )
        select.callback = self._configure_callback
        self.add_item(select)

    async def _configure_callback(
        self,
        interaction: discord.Interaction,
    ) -> None:
        select = discord.utils.get(self.children, custom_id="builder_configure")
        if not (select and select.values):
            return await interaction.response.defer()
        field = await self.bot.db.fetchrow(
            "SELECT * FROM applications.fields WHERE id = $1 AND form_id = $2",
            int(select.values[0]),
            self.form_id,
        )
        if not field:
            return await interaction.response.send_message(
                "That question no longer exists.", ephemeral=True
            )
        await _FieldEditorView.open(interaction, self, dict(field))

    async def refresh(
        self,
        interaction: discord.Interaction,
    ) -> None:
        embed = await self.embed()
        if interaction.response.is_done():
            await interaction.edit_original_response(embed=embed, view=self)
        else:
            await interaction.response.edit_message(embed=embed, view=self)

    @discord.ui.button(label="Add Question", style=discord.ButtonStyle.success, emoji="➕")
    async def add(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button,
    ) -> None:
        fields = await self._fields()
        if len(fields) >= FIELDS_LIMIT:
            return await interaction.response.send_message(
                f"Forms are capped at {FIELDS_LIMIT} questions.",
                ephemeral=True,
            )
        await interaction.response.send_modal(_AddFieldModal(self))

    @discord.ui.button(label="Done", style=discord.ButtonStyle.secondary)
    async def done(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button,
    ) -> None:
        for child in self.children:
            child.disabled = True
        await interaction.response.edit_message(view=self)
        self.stop()

    async def _remove_callback(
        self,
        interaction: discord.Interaction,
    ) -> None:
        select = discord.utils.get(self.children, custom_id="builder_remove")
        if select and select.values:
            await self.bot.db.execute(
                "DELETE FROM applications.fields WHERE id = $1 AND form_id = $2",
                int(select.values[0]),
                self.form_id,
            )
        await self.refresh(interaction)


class ApplicationBuilderMixin(ApplicationSettingsMixin):
    @ApplicationCommandsMixin.application.command(
        name="manage",
        aliases=["build", "builder", "edit"],
        description="Open the interactive question builder for a form.",
        brief="staff",
    )
    @FakePerms("manage_guild")
    async def application_manage(
        self,
        ctx: Context,
        *,
        name: str,
    ) -> None:
        form = await self._app_form(ctx.guild.id, name)
        if not form:
            return await ctx.warn(await ctx.tr("config.application.not_found", name=name))
        view = FormBuilder(self.bot, form, ctx.author.id)
        embed = await view.embed()
        view.message = await ctx.send(embed=embed, view=view)

    @ApplicationCommandsMixin.application.group(
        name="panel",
        description="Post an apply panel to a channel. Pass a form name for a single-form panel.",
        brief="#apply-here staff",
        invoke_without_command=True,
    )
    @FakePerms("manage_guild")
    async def application_panel(
        self,
        ctx: Context,
        channel: discord.TextChannel,
        *,
        name: str = None,
    ) -> None:
        if name:
            form = await self._app_form(ctx.guild.id, name)
            if not form:
                return await ctx.warn(await ctx.tr("config.application.not_found", name=name))
            content, embeds = render_form_message(
                form,
                guild=ctx.guild,
                member=ctx.author,
                channel=channel,
            )
            await channel.send(
                content=content,
                embeds=embeds,
                view=ApplicationFormPanelView(form["id"]),
            )
            return await ctx.approve(
                await ctx.tr("config.application.panel.success", channel=channel.mention)
            )

        forms = await _forms_for_guild(self.bot, ctx.guild.id)
        if not forms:
            return await ctx.warn(await ctx.tr("config.application.panel.no_forms"))

        custom_code = await self.bot.db.fetchval(
            "SELECT message FROM applications.panel_config WHERE guild_id = $1",
            ctx.guild.id,
        )
        rendered = render_message(
            custom_code or "",
            guild=ctx.guild,
            member=ctx.author,
            channel=channel,
        )
        if rendered is not None:
            content, embeds = rendered
        else:
            content, embeds = (
                None,
                [
                    discord.Embed(
                        title=await ctx.tr("config.application.panel.embed_title"),
                        description=await ctx.tr("config.application.panel.embed_description"),
                        color=COLORS.NEUTRAL,
                    )
                ],
            )
        await channel.send(
            content=content,
            embeds=embeds,
            view=ApplicationPanelView(self.bot, forms, guild=ctx.guild),
        )
        await ctx.approve(await ctx.tr("config.application.panel.success", channel=channel.mention))

    @application_panel.command(
        name="message",
        aliases=["msg", "embed"],
        description="Set the all-forms picker panel's message. Plain text or embed code; 'reset' to clear.",
        brief="{embed}$v{description: Pick an application below!}",
    )
    @FakePerms("manage_guild")
    async def application_panel_message(
        self,
        ctx: Context,
        *,
        code: str,
    ) -> None:
        if code.strip().lower() in ("reset", "clear", "none", "default"):
            await self.bot.db.execute(
                "DELETE FROM applications.panel_config WHERE guild_id = $1",
                ctx.guild.id,
            )
            return await ctx.approve(
                await ctx.tr("config.application.settings.panel_message_reset")
            )
        if not _validate_tagscript(code):
            return await ctx.warn(await ctx.tr("config.application.settings.invalid_tagscript"))
        await self.bot.db.execute(
            """
            INSERT INTO applications.panel_config (guild_id, message)
            VALUES ($1, $2)
            ON CONFLICT (guild_id) DO UPDATE SET message = EXCLUDED.message
            """,
            ctx.guild.id,
            code[:4000],
        )
        await ctx.approve(await ctx.tr("config.application.settings.panel_message_set"))

    @command(
        name="apply",
        description="Apply for one of this server's applications.",
    )
    async def apply(
        self,
        ctx: Context,
    ) -> None:
        forms = await _forms_for_guild(self.bot, ctx.guild.id)
        if not forms:
            return await ctx.warn(await ctx.tr("config.application.apply.none_available"))
        view = discord.ui.View(timeout=180)
        view.add_item(ApplicationApplySelect(forms, guild=ctx.guild))
        embed = discord.Embed(
            description=await ctx.tr(
                "config.application.apply.pick_prefixed", user=ctx.author.mention
            ),
            color=COLORS.NEUTRAL,
        )
        await ctx.send(embed=embed, view=view)
