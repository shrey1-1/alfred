# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

from cogs.setup.modules._header import *
from cogs.setup.modules.ticket._base import BaseTicketMixin

VALID_FIELD_TYPES = (
    "short_text",
    "long_text",
    "checkbox",
    "checkbox_group",
    "select",
    "role_select",
    "user_select",
    "channel_select",
    "file_upload",
)

FIELD_TYPE_ALIASES = {
    "short": "short_text",
    "text": "short_text",
    "long": "long_text",
    "paragraph": "long_text",
    "checkboxgroup": "checkbox_group",
    "checkboxes": "checkbox_group",
    "dropdown": "select",
    "roleselect": "role_select",
    "role": "role_select",
    "userselect": "user_select",
    "user": "user_select",
    "channelselect": "channel_select",
    "channel": "channel_select",
    "file": "file_upload",
    "files": "file_upload",
    "upload": "file_upload",
}

FORMS_LIMIT = 25
FIELDS_LIMIT = 5


class _EditFormModal(discord.ui.Modal):
    def __init__(self, manager: "FormsManager", form: dict):
        super().__init__(title="Edit Form")
        self.manager = manager
        self.form = form
        self.name = discord.ui.TextInput(
            label="Name (spaces -> _)",
            default=form["name"],
            max_length=80,
        )
        self.title_in = discord.ui.TextInput(
            label="Title",
            default=form.get("title") or "",
            required=False,
            max_length=100,
        )
        self.filtering = discord.ui.TextInput(
            label="Filtering Enabled (true/false)",
            default="true" if form.get("filtering_enabled") else "false",
            max_length=5,
        )
        self.add_item(self.name)
        self.add_item(self.title_in)
        self.add_item(self.filtering)

    async def on_submit(self, interaction: discord.Interaction):
        name = self.name.value.strip().replace(" ", "_")
        filtering = self.filtering.value.strip().lower() in ("true", "yes", "on", "1")
        clash = await self.manager.bot.db.fetchval(
            "SELECT 1 FROM tickets.forms WHERE guild_id = $1 AND LOWER(name) = LOWER($2) AND id <> $3",
            self.manager.guild_id,
            name,
            self.form["id"],
        )
        if clash:
            return await interaction.response.send_message(
                f"A form named **{name}** already exists.", ephemeral=True
            )
        await self.manager.bot.db.execute(
            "UPDATE tickets.forms SET name = $1, title = $2, filtering_enabled = $3 WHERE id = $4",
            name,
            self.title_in.value.strip() or None,
            filtering,
            self.form["id"],
        )
        await self.manager.refresh(interaction)


class _AddFieldModal(discord.ui.Modal):
    def __init__(self, manager: "FormsManager", form_id: int):
        super().__init__(title="Add Field")
        self.manager = manager
        self.form_id = form_id
        self.label = discord.ui.TextInput(
            label="Label",
            placeholder="What is your issue?",
            max_length=45,
        )
        self.key = discord.ui.TextInput(
            label="Key (spaces -> _)",
            placeholder="order_number",
            max_length=45,
        )
        self.field_type = discord.ui.Select(
            options=[discord.SelectOption(label=t, value=t) for t in VALID_FIELD_TYPES],
            min_values=1,
            max_values=1,
        )
        self.required = discord.ui.CheckboxGroup(
            options=[discord.SelectOption(label="Required", value="required")],
            required=False,
            min_values=0,
            max_values=1,
        )
        self.add_item(self.label)
        self.add_item(self.key)
        self.add_item(
            discord.ui.Label(
                text="Field Type",
                description="Choose the kind of input this field collects.",
                component=self.field_type,
            )
        )
        self.add_item(
            discord.ui.Label(
                text="Required",
                description="Require users to complete this field before opening a ticket.",
                component=self.required,
            )
        )

    async def on_submit(self, interaction: discord.Interaction):
        ftype = (getattr(self.field_type, "values", None) or ["short_text"])[0]
        required = bool(getattr(self.required, "values", None))
        key = self.key.value.strip().replace(" ", "_")
        count = await self.manager.bot.db.fetchval(
            "SELECT COUNT(*) FROM tickets.form_fields WHERE form_id = $1",
            self.form_id,
        )
        if count >= FIELDS_LIMIT:
            return await interaction.response.send_message(
                f"Forms can have at most **{FIELDS_LIMIT}** fields.", ephemeral=True
            )
        if await self.manager.bot.db.fetchval(
            "SELECT 1 FROM tickets.form_fields WHERE form_id = $1 AND LOWER(key) = LOWER($2)",
            self.form_id,
            key,
        ):
            return await interaction.response.send_message(
                f"A field with key `{key}` already exists.", ephemeral=True
            )
        await self.manager.bot.db.execute(
            """INSERT INTO tickets.form_fields (form_id, label, key, field_type, required, position)
               VALUES ($1, $2, $3, $4, $5, $6)""",
            self.form_id,
            self.label.value.strip(),
            key,
            ftype,
            required,
            int(count),
        )
        await self.manager.refresh(interaction)


class _NewFormModal(discord.ui.Modal):
    def __init__(self, manager: "FormsManager"):
        super().__init__(title="New Form")
        self.manager = manager
        self.name = discord.ui.TextInput(label="Name (spaces -> _)", max_length=80)
        self.title_in = discord.ui.TextInput(
            label="Title",
            required=False,
            max_length=100,
            placeholder="Help desk",
        )
        self.add_item(self.name)
        self.add_item(self.title_in)

    async def on_submit(self, interaction: discord.Interaction):
        name = self.name.value.strip().replace(" ", "_")
        count = await self.manager.bot.db.fetchval(
            "SELECT COUNT(*) FROM tickets.forms WHERE guild_id = $1",
            self.manager.guild_id,
        )
        if count >= FORMS_LIMIT:
            return await interaction.response.send_message(
                f"You have reached the maximum of **{FORMS_LIMIT}** forms.", ephemeral=True
            )
        if await self.manager.bot.db.fetchval(
            "SELECT 1 FROM tickets.forms WHERE guild_id = $1 AND LOWER(name) = LOWER($2)",
            self.manager.guild_id,
            name,
        ):
            return await interaction.response.send_message(
                f"A form named **{name}** already exists.", ephemeral=True
            )
        new_id = await self.manager.bot.db.fetchval(
            "INSERT INTO tickets.forms (guild_id, name, title) VALUES ($1, $2, $3) RETURNING id",
            self.manager.guild_id,
            name,
            self.title_in.value.strip() or None,
        )
        self.manager.selected_id = new_id
        await self.manager.refresh(interaction)


class FormsManager(discord.ui.LayoutView):
    def __init__(self, cog, ctx):
        super().__init__(timeout=300)
        self.cog = cog
        self.ctx = ctx
        self.bot = ctx.bot
        self.guild_id = ctx.guild.id
        self.author_id = ctx.author.id
        self.forms: list[dict] = []
        self.selected_id: int | None = None

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.author_id:
            await interaction.response.send_message("This panel isn't yours.", ephemeral=True)
            return False
        return True

    async def load(self) -> None:
        self.forms = [
            dict(r)
            for r in await self.bot.db.fetch(
                """SELECT f.*, COUNT(ff.id) AS field_count
                   FROM tickets.forms f
                   LEFT JOIN tickets.form_fields ff ON ff.form_id = f.id
                   WHERE f.guild_id = $1 GROUP BY f.id ORDER BY f.id""",
                self.guild_id,
            )
        ]
        if self.selected_id and not any(f["id"] == self.selected_id for f in self.forms):
            self.selected_id = None
        if self.selected_id is None and self.forms:
            self.selected_id = self.forms[0]["id"]

    def _selected(self) -> dict | None:
        return next((f for f in self.forms if f["id"] == self.selected_id), None)

    def build(self) -> None:
        self.clear_items()
        c = discord.ui.Container(accent_colour=COLORS.NEUTRAL)
        c.add_item(discord.ui.TextDisplay("## Ticket Forms"))
        c.add_item(discord.ui.Separator())
        f = self._selected()
        if not self.forms:
            c.add_item(discord.ui.TextDisplay("*No forms yet — press **New** to create one.*"))
        else:
            status = "enabled" if f.get("enabled", True) else "disabled"
            c.add_item(
                discord.ui.TextDisplay(
                    f"**{f['name']}**"
                    + (f" — *{f['title']}*" if f.get("title") else "")
                    + f"\nStatus: `{status}` · Filtering: `{'on' if f.get('filtering_enabled') else 'off'}`"
                    f" · `{f['field_count']}` field(s)"
                )
            )
            opts = [
                discord.SelectOption(
                    label=x["name"][:100],
                    value=str(x["id"]),
                    default=(x["id"] == self.selected_id),
                )
                for x in self.forms[:25]
            ]
            sel = discord.ui.Select(
                placeholder="Select a form…", options=opts, min_values=1, max_values=1
            )
            sel.callback = self._select
            c.add_item(discord.ui.ActionRow(sel))

        new_btn = discord.ui.Button(
            label="New", style=discord.ButtonStyle.success, emoji=EMOJIS.CONTEXT.PLUS
        )
        new_btn.callback = self._new
        row1 = [new_btn]
        if f:
            for label, cb, style in (
                ("Edit", self._edit, discord.ButtonStyle.primary),
                ("Fields", self._fields, discord.ButtonStyle.primary),
                ("Preview", self._preview, discord.ButtonStyle.secondary),
                ("Usage", self._usage, discord.ButtonStyle.secondary),
            ):
                b = discord.ui.Button(label=label, style=style)
                b.callback = cb
                row1.append(b)
        c.add_item(discord.ui.ActionRow(*row1))

        if f:
            disable_btn = discord.ui.Button(
                label="Enable" if not f.get("enabled", True) else "Disable",
                style=discord.ButtonStyle.secondary,
            )
            disable_btn.callback = self._toggle
            del_btn = discord.ui.Button(label="Delete", style=discord.ButtonStyle.danger)
            del_btn.callback = self._delete
            c.add_item(discord.ui.ActionRow(disable_btn, del_btn))

        self.add_item(c)

    async def refresh(self, interaction: discord.Interaction) -> None:
        await self.load()
        self.build()
        await interaction.response.edit_message(view=self)

    async def _select(self, interaction: discord.Interaction):
        self.selected_id = int(interaction.data["values"][0])
        self.build()
        await interaction.response.edit_message(view=self)

    async def _new(self, interaction: discord.Interaction):
        await interaction.response.send_modal(_NewFormModal(self))

    async def _edit(self, interaction: discord.Interaction):
        f = self._selected()
        if not f:
            return await interaction.response.defer()
        await interaction.response.send_modal(_EditFormModal(self, f))

    async def _fields(self, interaction: discord.Interaction):
        f = self._selected()
        if not f:
            return await interaction.response.defer()
        await interaction.response.send_modal(_AddFieldModal(self, f["id"]))

    async def _preview(self, interaction: discord.Interaction):
        f = self._selected()
        if not f:
            return await interaction.response.defer()
        fields = await self.bot.db.fetch(
            "SELECT label, key, field_type, required FROM tickets.form_fields WHERE form_id = $1 ORDER BY position, id",
            f["id"],
        )
        embed = discord.Embed(title=f.get("title") or f["name"], color=COLORS.NEUTRAL)
        embed.add_field(name="Form Name", value=f"`{f['name']}`")
        embed.add_field(
            name="Status", value=f"`{'active' if f.get('enabled', True) else 'disabled'}`"
        )
        embed.add_field(
            name="Filtering", value=f"`{'enabled' if f.get('filtering_enabled') else 'off'}`"
        )
        if fields:
            embed.add_field(
                name="Fields",
                value="\n".join(
                    f"`{i + 1}.` **{x['label']}** (`{x['key']}`) — `{x['field_type']}`"
                    f" {'✅' if x['required'] else '—'}"
                    for i, x in enumerate(fields)
                ),
                inline=False,
            )
        else:
            embed.add_field(name="Fields", value="No fields configured.", inline=False)
        await interaction.response.send_message(embed=embed, ephemeral=True)

    async def _usage(self, interaction: discord.Interaction):
        f = self._selected()
        if not f:
            return await interaction.response.defer()
        topics = await self.bot.db.fetch(
            "SELECT name FROM tickets.topics WHERE form_id = $1 ORDER BY name",
            f["id"],
        )
        if topics:
            body = "\n".join(f"- {t['name']}" for t in topics)
        else:
            body = "This form is not attached to any options."
        embed = discord.Embed(title=f"Usage: {f['name']}", description=body, color=COLORS.NEUTRAL)
        await interaction.response.send_message(embed=embed, ephemeral=True)

    async def _toggle(self, interaction: discord.Interaction):
        f = self._selected()
        if not f:
            return await interaction.response.defer()
        await self.bot.db.execute(
            "UPDATE tickets.forms SET enabled = NOT enabled WHERE id = $1",
            f["id"],
        )
        await self.refresh(interaction)

    async def _delete(self, interaction: discord.Interaction):
        f = self._selected()
        if not f:
            return await interaction.response.defer()
        await self.bot.db.execute("DELETE FROM tickets.forms WHERE id = $1", f["id"])
        self.selected_id = None
        await self.refresh(interaction)

    async def start(self) -> None:
        await self.load()
        self.build()
        await self.ctx.send(view=self)


class TicketFormsMixin(BaseTicketMixin):
    @BaseTicketMixin.ticket.group(
        name="forms",
        description="Manage reusable ticket forms.",
        invoke_without_command=True,
    )
    @FakePerms("administrator")
    async def ticket_forms(self, ctx: Context):
        await FormsManager(self, ctx).start()

    @ticket_forms.command(
        name="create",
        description="Create a new reusable form.",
        brief="Feedback",
    )
    @FakePerms("administrator")
    async def ticket_forms_create(self, ctx: Context, *, name: str):
        count = await self.bot.db.fetchval(
            "SELECT COUNT(*) FROM tickets.forms WHERE guild_id = $1",
            ctx.guild.id,
        )
        if count >= FORMS_LIMIT:
            return await ctx.warn(f"You have reached the maximum of **{FORMS_LIMIT}** forms.")
        if await self.bot.db.fetchval(
            "SELECT 1 FROM tickets.forms WHERE guild_id = $1 AND LOWER(name) = LOWER($2)",
            ctx.guild.id,
            name,
        ):
            return await ctx.warn(f"A form named **{name}** already exists.")
        await self.bot.db.execute(
            "INSERT INTO tickets.forms (guild_id, name) VALUES ($1, $2)",
            ctx.guild.id,
            name,
        )
        await ctx.approve(f"Form **{name}** created. Use `ticket forms field add` to add fields.")

    @ticket_forms.command(
        name="list",
        description="List all forms in this server.",
    )
    @FakePerms("administrator")
    async def ticket_forms_list(self, ctx: Context):
        rows = await self.bot.db.fetch(
            """
            SELECT f.id, f.name, f.title, f.filtering_enabled,
                   COUNT(ff.id) AS field_count
            FROM tickets.forms f
            LEFT JOIN tickets.form_fields ff ON ff.form_id = f.id
            WHERE f.guild_id = $1
            GROUP BY f.id
            ORDER BY f.id
            """,
            ctx.guild.id,
        )
        if not rows:
            return await ctx.neutral("No forms found. Create one with `ticket forms create`.")
        lines = []
        for row in rows:
            title_part = f" — *{row['title']}*" if row.get("title") else ""
            filter_part = " `[filtering]`" if row.get("filtering_enabled") else ""
            lines.append(
                f"`#{row['id']}` **{row['name']}**{title_part} — {row['field_count']} field(s){filter_part}"
            )
        embed = discord.Embed(
            title="Ticket Forms",
            description="\n".join(lines),
            color=COLORS.NEUTRAL,
        )
        await ctx.send(embed=embed)

    @ticket_forms.command(
        name="delete",
        description="Delete a form.",
        brief="Feedback",
    )
    @FakePerms("administrator")
    async def ticket_forms_delete(self, ctx: Context, *, name: str):
        form_row = await self.bot.db.fetchrow(
            "SELECT id FROM tickets.forms WHERE guild_id = $1 AND LOWER(name) = LOWER($2)",
            ctx.guild.id,
            name,
        )
        if not form_row:
            return await ctx.warn(f"No form named **{name}** found.")
        confirm = await ctx.prompt(
            title="Delete Form",
            description=f"Are you sure you want to delete the form **{name}**? This will also remove all its fields.",
            user=ctx.author,
        )
        if not confirm:
            return await ctx.neutral("Cancelled.")
        await self.bot.db.execute(
            "DELETE FROM tickets.forms WHERE id = $1",
            form_row["id"],
        )
        await ctx.approve(f"Form **{name}** deleted.")

    @ticket_forms.command(
        name="rename",
        description="Rename a form.",
        brief="OldName NewName",
    )
    @FakePerms("administrator")
    async def ticket_forms_rename(self, ctx: Context, old: str, *, new: str):
        updated = await self.bot.db.execute(
            "UPDATE tickets.forms SET name = $1 WHERE guild_id = $2 AND LOWER(name) = LOWER($3)",
            new,
            ctx.guild.id,
            old,
        )
        if updated == "UPDATE 0":
            return await ctx.warn(f"No form named **{old}** found.")
        await ctx.approve(f"Form **{old}** renamed to **{new}**.")

    @ticket_forms.command(
        name="title",
        description="Set the modal title of a form.",
        brief="Feedback Submit Your Feedback",
    )
    @FakePerms("administrator")
    async def ticket_forms_title(self, ctx: Context, name: str, *, title: str):
        updated = await self.bot.db.execute(
            "UPDATE tickets.forms SET title = $1 WHERE guild_id = $2 AND LOWER(name) = LOWER($3)",
            title,
            ctx.guild.id,
            name,
        )
        if updated == "UPDATE 0":
            return await ctx.warn(f"No form named **{name}** found.")
        await ctx.approve(f"Form **{name}** title set to **{title}**.")

    @ticket_forms.command(
        name="filtering",
        description="Toggle filtering_enabled on a form.",
        brief="Feedback on",
    )
    @FakePerms("administrator")
    async def ticket_forms_filtering(self, ctx: Context, name: str, toggle: str):
        if toggle.lower() in ("on", "enable", "true", "yes"):
            enabled = True
        elif toggle.lower() in ("off", "disable", "false", "no"):
            enabled = False
        else:
            return await ctx.warn("Please specify `on` or `off`.")
        updated = await self.bot.db.execute(
            "UPDATE tickets.forms SET filtering_enabled = $1 WHERE guild_id = $2 AND LOWER(name) = LOWER($3)",
            enabled,
            ctx.guild.id,
            name,
        )
        if updated == "UPDATE 0":
            return await ctx.warn(f"No form named **{name}** found.")
        state = "enabled" if enabled else "disabled"
        await ctx.approve(f"Filtering **{state}** for form **{name}**.")

    @ticket_forms.command(
        name="fields",
        description="List all fields in a form.",
        brief="Feedback",
    )
    @FakePerms("administrator")
    async def ticket_forms_fields(self, ctx: Context, *, name: str):
        form_row = await self.bot.db.fetchrow(
            "SELECT id, title FROM tickets.forms WHERE guild_id = $1 AND LOWER(name) = LOWER($2)",
            ctx.guild.id,
            name,
        )
        if not form_row:
            return await ctx.warn(f"No form named **{name}** found.")
        fields = await self.bot.db.fetch(
            "SELECT label, key, field_type, required, position FROM tickets.form_fields WHERE form_id = $1 ORDER BY position, id",
            form_row["id"],
        )
        if not fields:
            return await ctx.neutral(f"Form **{name}** has no fields yet.")
        lines = [
            f"`{i + 1}.` **{f['label']}** (`{f['key']}`) — `{f['field_type']}` {'✅ required' if f['required'] else '— optional'}"
            for i, f in enumerate(fields)
        ]
        embed = discord.Embed(
            title=f"Fields for form: {name}",
            description="\n".join(lines),
            color=COLORS.NEUTRAL,
        )
        if form_row.get("title"):
            embed.set_footer(text=f"Modal title: {form_row['title']}")
        await ctx.send(embed=embed)

    @ticket_forms.group(
        name="field",
        description="Manage individual fields in a form.",
        invoke_without_command=True,
    )
    @FakePerms("administrator")
    async def ticket_forms_field(self, ctx: Context):
        await ctx.send_help(ctx.command)

    @ticket_forms_field.command(
        name="add",
        description="Add a field to a form.",
        brief='Feedback "Your Name" name short_text yes',
    )
    @FakePerms("administrator")
    async def ticket_forms_field_add(
        self,
        ctx: Context,
        form_name: str,
        label: str,
        key: str,
        field_type: str = "short_text",
        required: str = "no",
    ):
        form_row = await self.bot.db.fetchrow(
            "SELECT id FROM tickets.forms WHERE guild_id = $1 AND LOWER(name) = LOWER($2)",
            ctx.guild.id,
            form_name,
        )
        if not form_row:
            return await ctx.warn(f"No form named **{form_name}** found.")

        count = await self.bot.db.fetchval(
            "SELECT COUNT(*) FROM tickets.form_fields WHERE form_id = $1",
            form_row["id"],
        )
        if count >= FIELDS_LIMIT:
            return await ctx.warn(f"Forms can have at most **{FIELDS_LIMIT}** fields.")

        field_type = field_type.lower()
        field_type = FIELD_TYPE_ALIASES.get(field_type, field_type)
        if field_type not in VALID_FIELD_TYPES:
            types_str = ", ".join(f"`{t}`" for t in VALID_FIELD_TYPES)
            return await ctx.warn(f"Invalid field type. Choose from: {types_str}")

        is_required = required.lower() in ("yes", "true", "on", "1", "required")

        if await self.bot.db.fetchval(
            "SELECT 1 FROM tickets.form_fields WHERE form_id = $1 AND LOWER(key) = LOWER($2)",
            form_row["id"],
            key,
        ):
            return await ctx.warn(f"A field with key `{key}` already exists in this form.")

        await self.bot.db.execute(
            """INSERT INTO tickets.form_fields (form_id, label, key, field_type, required, position)
               VALUES ($1, $2, $3, $4, $5, $6)""",
            form_row["id"],
            label,
            key,
            field_type,
            is_required,
            int(count),
        )
        req_str = "required" if is_required else "optional"
        await ctx.approve(
            f"Field **{label}** (`{key}`, `{field_type}`, {req_str}) added to form **{form_name}**."
        )

    @ticket_forms_field.command(
        name="remove",
        description="Remove a field from a form by key.",
        brief="Feedback name",
    )
    @FakePerms("administrator")
    async def ticket_forms_field_remove(self, ctx: Context, form_name: str, key: str):
        form_row = await self.bot.db.fetchrow(
            "SELECT id FROM tickets.forms WHERE guild_id = $1 AND LOWER(name) = LOWER($2)",
            ctx.guild.id,
            form_name,
        )
        if not form_row:
            return await ctx.warn(f"No form named **{form_name}** found.")
        deleted = await self.bot.db.execute(
            "DELETE FROM tickets.form_fields WHERE form_id = $1 AND LOWER(key) = LOWER($2)",
            form_row["id"],
            key,
        )
        if deleted == "DELETE 0":
            return await ctx.warn(f"No field with key `{key}` found in form **{form_name}**.")
        await ctx.approve(f"Field `{key}` removed from form **{form_name}**.")

    @ticket_forms.command(
        name="attach",
        description="Attach a form to a topic.",
        brief="Support Feedback",
    )
    @FakePerms("administrator")
    async def ticket_forms_attach(self, ctx: Context, topic: str, form_name: str):
        topic_row = await self.bot.db.fetchrow(
            "SELECT id FROM tickets.topics WHERE guild_id = $1 AND LOWER(name) = LOWER($2)",
            ctx.guild.id,
            topic,
        )
        if not topic_row:
            return await ctx.warn(f"No topic named **{topic}** found.")
        form_row = await self.bot.db.fetchrow(
            "SELECT id FROM tickets.forms WHERE guild_id = $1 AND LOWER(name) = LOWER($2)",
            ctx.guild.id,
            form_name,
        )
        if not form_row:
            return await ctx.warn(f"No form named **{form_name}** found.")
        await self.bot.db.execute(
            "UPDATE tickets.topics SET form_id = $1 WHERE id = $2",
            form_row["id"],
            topic_row["id"],
        )
        await ctx.approve(f"Form **{form_name}** attached to topic **{topic}**.")

    @ticket_forms.command(
        name="detach",
        description="Detach the form from a topic.",
        brief="Support",
    )
    @FakePerms("administrator")
    async def ticket_forms_detach(self, ctx: Context, *, topic: str):
        updated = await self.bot.db.execute(
            "UPDATE tickets.topics SET form_id = NULL WHERE guild_id = $1 AND LOWER(name) = LOWER($2)",
            ctx.guild.id,
            topic,
        )
        if updated == "UPDATE 0":
            return await ctx.warn(f"No topic named **{topic}** found.")
        await ctx.approve(f"Form detached from topic **{topic}**.")
