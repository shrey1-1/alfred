# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

import asyncio
import json
from contextlib import suppress
from typing import TYPE_CHECKING, Optional

import discord
from discord import (
    Embed,
    TextChannel,
    Message,
    Member,
    Guild,
    Interaction,
    HTTPException,
    NotFound,
    InteractionResponded,
    ButtonStyle,
    TextStyle,
    SelectOption,
    PartialEmoji,
    CategoryChannel,
    ui,
)

from bot.slug.compat import log
from bot.slug.compat import tr, resolve_locale
from cogs.setup.tickets.utils import (
    create_ticket,
    is_ticket_support,
    get_ticket,
    participant_overwrite,
    close_ticket,
    reopen_ticket,
    delete_ticket,
    send_rating_log,
    get_ticket_config,
    build_ticket_extras,
    render_lifecycle_message,
)
from bot.slug.compat import COLORS

if TYPE_CHECKING:
    from bot.slug.compat import Slug

_STAR_FILLED = "★"
_STAR_EMPTY = "☆"

_STAR_OPTIONS = [
    SelectOption(label="⭐ 1 Star — Very poor", value="1"),
    SelectOption(label="⭐⭐ 2 Stars — Poor", value="2"),
    SelectOption(label="⭐⭐⭐ 3 Stars — Okay", value="3"),
    SelectOption(label="⭐⭐⭐⭐ 4 Stars — Good", value="4"),
    SelectOption(label="⭐⭐⭐⭐⭐ 5 Stars — Excellent", value="5"),
]


def _star_bar(n: int) -> str:
    return _STAR_FILLED * n + _STAR_EMPTY * (5 - n)


def _clean_emoji(emoji_str: str | None) -> str | None:
    if not emoji_str:
        return None
    if (emoji_str.startswith("<") and emoji_str.endswith(">")) or (
        ":" in emoji_str and len(emoji_str.split(":")) >= 2 and emoji_str.split(":")[-1].isdigit()
    ):
        return emoji_str
    if emoji_str.startswith(":") and emoji_str.endswith(":"):
        mapping = {
            ":white_key:": "🗝️",
            ":key:": "🔑",
            ":ticket:": "🎫",
            ":envelope:": "✉️",
            ":support:": "ℹ️",
            ":star:": "⭐",
            ":question:": "❓",
            ":warning:": "⚠️",
            ":lock:": "🔒",
        }
        return mapping.get(emoji_str, "🎫")
    return emoji_str


def _build_rating_embed(
    stars: int,
    reason: str | None,
    rater_name: str,
) -> Embed:
    em = Embed(
        title=f"{_star_bar(stars)}  {stars}/5",
        color=COLORS.APPROVE,
    )
    if reason:
        em.description = f"> {reason}"
    em.set_footer(text=f"Rated by {rater_name}")
    return em


async def _apply_rating_to_message(
    channel: TextChannel,
    opening_message_id: int,
    rating_embed: Embed,
) -> None:
    with suppress(NotFound, HTTPException):
        msg = await channel.fetch_message(opening_message_id)
        embeds = list(msg.embeds) if msg.embeds else []
        idx = next((i for i, e in enumerate(embeds) if e.title and _STAR_FILLED in e.title), None)
        if idx is not None:
            embeds[idx] = rating_embed
        else:
            embeds.append(rating_embed)
        await msg.edit(embeds=embeds[:10])


class TicketRatingModal(ui.Modal, title="Rate Your Experience"):
    rating = ui.TextInput(
        label="Rating (1–5 stars)",
        placeholder="Enter 1, 2, 3, 4 or 5",
        min_length=1,
        max_length=1,
    )
    feedback = ui.TextInput(
        label="Feedback (optional)",
        style=TextStyle.paragraph,
        placeholder="Tell us more about your experience…",
        required=False,
        max_length=500,
    )

    def __init__(
        self,
        bot: "Slug",
        channel: TextChannel,
        member: Member,
        channel_id: int,
        guild_id: int,
        user_id: int,
        opening_message_id: int | None,
    ) -> None:
        super().__init__(title="Rate Your Experience")
        self.bot = bot
        self.channel = channel
        self.member = member
        self.channel_id = channel_id
        self.guild_id = guild_id
        self.user_id = user_id
        self.opening_message_id = opening_message_id

    async def on_submit(
        self,
        interaction: Interaction,
    ) -> None:
        raw = self.rating.value.strip()
        if not raw.isdigit() or not (1 <= int(raw) <= 5):
            return await interaction.response.send_message(
                embed=Embed(
                    description="Rating must be a number between 1 and 5.", color=COLORS.WARN
                ),
                ephemeral=True,
            )

        stars = int(raw)
        reason = self.feedback.value.strip() or None

        await interaction.response.defer(ephemeral=True)

        await close_ticket(self.bot, self.channel, self.member)

        await interaction.client.db.execute(
            """
            INSERT INTO tickets.ratings (channel_id, guild_id, user_id, stars, reason)
            VALUES ($1, $2, $3, $4, $5)
            ON CONFLICT (channel_id) DO UPDATE
                SET stars = EXCLUDED.stars, reason = EXCLUDED.reason, rated_at = NOW()
            """,
            self.channel_id,
            self.guild_id,
            self.user_id,
            stars,
            reason,
        )

        await send_rating_log(
            self.bot,
            self.guild_id,
            self.channel_id,
            self.user_id,
            stars,
            reason,
            interaction.user.display_name,
            ticket_name=getattr(self.channel, "name", None),
        )

        if self.opening_message_id:
            await _apply_rating_to_message(
                self.channel,
                self.opening_message_id,
                _build_rating_embed(stars, reason, interaction.user.display_name),
            )

        await interaction.followup.send(
            embed=Embed(description="Thanks for your feedback!", color=COLORS.APPROVE),
            ephemeral=True,
        )


class DmRatingModal(ui.Modal, title="Rate Your Experience"):
    feedback = ui.TextInput(
        label="Feedback (optional)",
        style=TextStyle.paragraph,
        placeholder="Tell us more about your experience…",
        required=False,
        max_length=500,
    )

    def __init__(
        self,
        stars: int,
        channel_id: int,
        guild_id: int,
        user_id: int,
        opening_message_id: int | None,
        rater_name: str,
        dm_message: Message | None,
    ) -> None:
        super().__init__(title="Rate Your Experience")
        self.stars = stars
        self.channel_id = channel_id
        self.guild_id = guild_id
        self.user_id = user_id
        self.opening_message_id = opening_message_id
        self.rater_name = rater_name
        self.dm_message = dm_message

    async def on_submit(
        self,
        interaction: Interaction,
    ) -> None:
        reason = self.feedback.value.strip() or None

        await interaction.client.db.execute(
            """
            INSERT INTO tickets.ratings (channel_id, guild_id, user_id, stars, reason)
            VALUES ($1, $2, $3, $4, $5)
            ON CONFLICT (channel_id) DO UPDATE
                SET stars = EXCLUDED.stars, reason = EXCLUDED.reason, rated_at = NOW()
            """,
            self.channel_id,
            self.guild_id,
            self.user_id,
            self.stars,
            reason,
        )

        await send_rating_log(
            interaction.client,
            self.guild_id,
            self.channel_id,
            self.user_id,
            self.stars,
            reason,
            self.rater_name,
        )

        if self.opening_message_id:
            await interaction.client.ipc.broadcast(
                "ticket_rate_edit",
                {
                    "channel_id": self.channel_id,
                    "opening_message_id": self.opening_message_id,
                    "stars": self.stars,
                    "reason": reason,
                    "rater_name": self.rater_name,
                },
            )

        if self.dm_message:
            with suppress(HTTPException):
                rated_embed = Embed(
                    description=f"You rated this ticket {_star_bar(self.stars)} **{self.stars}/5**. Thanks!",
                    color=COLORS.APPROVE,
                )
                await self.dm_message.edit(embed=rated_embed, view=None)

        await interaction.response.send_message(
            embed=Embed(description="Thanks for your feedback!", color=COLORS.APPROVE),
            ephemeral=True,
        )


class DmRatingSelectView(ui.View):
    def __init__(
        self,
        channel_id: int,
        guild_id: int,
        user_id: int,
        opening_message_id: int | None,
        rater_name: str,
    ) -> None:
        super().__init__(timeout=7200)
        self.channel_id = channel_id
        self.guild_id = guild_id
        self.user_id = user_id
        self.opening_message_id = opening_message_id
        self.rater_name = rater_name
        self.message: Message | None = None

    @ui.select(
        placeholder="Select your rating…",
        options=_STAR_OPTIONS,
        min_values=1,
        max_values=1,
    )
    async def select_rating(
        self,
        interaction: Interaction,
        select: ui.Select,
    ) -> None:
        if interaction.user.id != self.user_id:
            return await interaction.response.send_message(
                "This rating isn't yours.", ephemeral=True
            )
        stars = int(select.values[0])
        await interaction.response.send_modal(
            DmRatingModal(
                stars=stars,
                channel_id=self.channel_id,
                guild_id=self.guild_id,
                user_id=self.user_id,
                opening_message_id=self.opening_message_id,
                rater_name=self.rater_name,
                dm_message=self.message,
            )
        )

    async def on_timeout(self) -> None:
        if self.message:
            with suppress(HTTPException, NotFound):
                await self.message.edit(
                    embed=Embed(description="Rating period expired.", color=COLORS.WARN),
                    view=None,
                )


def _get_field_type(field: dict) -> str:
    return field.get("field_type") or field.get("style") or "short_text"


def _split_form_fields(fields: list) -> tuple[list, list]:
    text_fields = fields[:5]
    component_fields = fields[5:9] if len(fields) > 5 else []
    return text_fields, component_fields


class SafeView(ui.View):
    async def _respond(
        self,
        interaction: Interaction,
        *args,
        **kwargs,
    ):
        try:
            await interaction.response.send_message(*args, **kwargs)
        except (HTTPException, InteractionResponded):
            try:
                await interaction.followup.send(*args, **kwargs)
            except (HTTPException, InteractionResponded):
                pass

    async def _defer(
        self,
        interaction: Interaction,
        *args,
        **kwargs,
    ):
        try:
            await interaction.response.defer(*args, **kwargs)
        except HTTPException:
            pass

    async def _edit(
        self,
        interaction: Interaction,
        *args,
        **kwargs,
    ):
        try:
            await interaction.response.edit_message(*args, **kwargs)
        except (HTTPException, InteractionResponded):
            try:
                if interaction.message is not None:
                    await interaction.message.edit(*args, **kwargs)
            except HTTPException:
                pass


class TicketOpenView(SafeView):
    def __init__(
        self,
        bot: "Slug",
    ):
        super().__init__(timeout=None)
        self.bot = bot

    @ui.button(
        label="Open Ticket",
        style=ButtonStyle.gray,
        custom_id="ticket:open",
    )
    async def open_ticket(
        self,
        interaction: Interaction,
        button: ui.Button,
    ):
        locale = await resolve_locale(
            self.bot,
            user_id=interaction.user.id,
            guild_id=interaction.guild.id if interaction.guild else None,
        )
        config = await self.bot.db.fetchrow(
            "SELECT * FROM tickets.config WHERE guild_id = $1",
            interaction.guild_id,
        )
        if not config or not config["enabled"]:
            return await self._respond(
                interaction,
                await tr("cogs.tickets.open_view.disabled", locale=locale),
                ephemeral=True,
            )

        if await self.bot.db.fetchval(
            "SELECT 1 FROM tickets.blacklist WHERE guild_id = $1 AND user_id = $2",
            interaction.guild_id,
            interaction.user.id,
        ):
            return await self._respond(
                interaction,
                await tr("cogs.tickets.open_view.blacklisted", locale=locale),
                ephemeral=True,
            )

        panel_row = await self.bot.db.fetchrow(
            "SELECT * FROM tickets.panels WHERE message_id = $1",
            interaction.message.id,
        )
        panel_id = panel_row["id"] if panel_row else None
        limit = (
            panel_row["max_open"]
            if panel_row and panel_row.get("max_open")
            else config["limit_per_user"]
        )

        open_count = await self.bot.db.fetchval(
            "SELECT COUNT(*) FROM tickets.open WHERE guild_id = $1 AND user_id = $2 AND status = 'open'",
            interaction.guild_id,
            interaction.user.id,
        )
        if open_count >= limit:
            return await self._respond(
                interaction,
                await tr(
                    "cogs.tickets.open_view.limit_exceeded",
                    locale=locale,
                    count=open_count,
                    limit=limit,
                ),
                ephemeral=True,
            )

        topics = await self.bot.db.fetch(
            "SELECT * FROM tickets.topics WHERE guild_id = $1 AND status = 'open' ORDER BY weight DESC, name ASC",
            interaction.guild_id,
        )
        member = interaction.guild.get_member(interaction.user.id) or interaction.user

        if not topics:
            await self._defer(interaction, ephemeral=True)
            try:
                channel, err = await create_ticket(
                    self.bot, interaction.guild, member, panel_id=panel_id
                )
            except Exception:
                log.exception("Ticket open create failed for guild %s", interaction.guild_id)
                return await self._respond(
                    interaction,
                    await tr("cogs.tickets.open_view.create_failed", locale=locale),
                    ephemeral=True,
                )
            if err:
                return await self._respond(interaction, err, ephemeral=True)
            return await self._respond(
                interaction,
                await tr(
                    "cogs.tickets.open_view.created_success", locale=locale, channel=channel.mention
                ),
                ephemeral=True,
            )

        await self._respond(
            interaction,
            await tr("cogs.tickets.topic_select_view.prompt", locale=locale),
            view=TicketTopicSelectView(
                self.bot,
                interaction.guild,
                topics,
                panel_id=panel_id,
                placeholder_text=await tr(
                    "cogs.tickets.topic_select_view.placeholder", locale=locale
                ),
            ),
            ephemeral=True,
        )


class TicketTopicSelectView(SafeView):
    def __init__(
        self,
        bot: "Slug",
        guild: Guild,
        topics: list,
        *,
        panel_id: int | None = None,
        placeholder_text: str = "Choose a topic...",
    ):
        super().__init__(timeout=60)
        self.bot = bot
        self.guild = guild
        self.panel_id = panel_id

        options = []
        for topic in topics[:25]:
            desc = topic["description"][:100] if topic.get("description") else None
            emoji = _clean_emoji(topic.get("emoji")) or None
            options.append(
                SelectOption(
                    label=topic["name"][:100],
                    value=str(topic["id"]),
                    description=desc,
                    emoji=emoji,
                )
            )

        select = ui.Select(
            placeholder=placeholder_text,
            options=options,
            custom_id="ticket:topic_select",
        )
        select.callback = self._on_select
        self.add_item(select)

    async def _on_select(
        self,
        interaction: Interaction,
    ):
        locale = await resolve_locale(
            self.bot,
            user_id=interaction.user.id,
            guild_id=interaction.guild.id if interaction.guild else None,
        )
        topic_id = int(interaction.data["values"][0])
        topic = await self.bot.db.fetchrow("SELECT * FROM tickets.topics WHERE id = $1", topic_id)
        if not topic:
            return await self._respond(
                interaction,
                await tr("cogs.tickets.topic_select_view.not_found", locale=locale),
                ephemeral=True,
            )

        member = self.guild.get_member(interaction.user.id) or interaction.user
        all_fields = []
        use_new_form = False

        if topic.get("form_id"):
            rows = await self.bot.db.fetch(
                "SELECT * FROM tickets.form_fields WHERE form_id = $1 ORDER BY position ASC, id ASC LIMIT 10",
                topic["form_id"],
            )
            all_fields = list(rows)
            use_new_form = True

        if not all_fields:
            all_fields = list(
                await self.bot.db.fetch(
                    "SELECT * FROM tickets.topic_modals WHERE topic_id = $1 AND enabled = TRUE ORDER BY id LIMIT 5",
                    topic["id"],
                )
            )

        text_fields, component_fields = _split_form_fields(all_fields) if all_fields else ([], [])

        if text_fields:
            await interaction.response.send_modal(
                TicketModal(
                    self.bot,
                    self.guild,
                    member,
                    dict(topic),
                    text_fields,
                    component_fields=component_fields,
                    panel_id=self.panel_id,
                    use_new_form=use_new_form,
                    labels={
                        "select_role_placeholder": await tr(
                            "cogs.tickets.modal.select_role_placeholder", locale=locale
                        ),
                        "select_user_placeholder": await tr(
                            "cogs.tickets.modal.select_user_placeholder", locale=locale
                        ),
                        "select_channel_placeholder": await tr(
                            "cogs.tickets.modal.select_channel_placeholder", locale=locale
                        ),
                        "select_option_placeholder": await tr(
                            "cogs.tickets.modal.select_option_placeholder", locale=locale
                        ),
                        "default_option": await tr(
                            "cogs.tickets.modal.default_option", locale=locale
                        ),
                        "checkbox_yes_no": await tr(
                            "cogs.tickets.modal.checkbox_yes_no", locale=locale
                        ),
                    },
                )
            )
            self.stop()
            return

        if component_fields:
            await self._respond(
                interaction,
                await tr("cogs.tickets.component_form.prompt", locale=locale),
                view=TicketComponentFormView(
                    self.bot,
                    self.guild,
                    member,
                    dict(topic),
                    component_fields,
                    {},
                    use_new_form=use_new_form,
                    panel_id=self.panel_id,
                    labels={
                        "yes": await tr("cogs.tickets.component_form.yes", locale=locale),
                        "no": await tr("cogs.tickets.component_form.no", locale=locale),
                        "default_option": await tr(
                            "cogs.tickets.component_form.default_option", locale=locale
                        ),
                        "submit": await tr("cogs.tickets.component_form.submit", locale=locale),
                    },
                ),
                ephemeral=True,
            )
            self.stop()
            return

        channel, err = await create_ticket(
            self.bot, self.guild, member, topic_record=dict(topic), panel_id=self.panel_id
        )
        if err:
            return await self._respond(interaction, err, ephemeral=True)
        await self._edit(
            interaction,
            content=await tr(
                "cogs.tickets.topic_select_view.created_success",
                locale=locale,
                channel=channel.mention,
            ),
            view=None,
        )
        self.stop()


def _resolve_field_type(field: dict) -> str:
    ft = field.get("field_type") or field.get("style") or "short_text"
    if ft == "short":
        return "short_text"
    if ft == "paragraph":
        return "long_text"
    return ft


class TicketComponentFormView(SafeView):
    def __init__(
        self,
        bot: "Slug",
        guild: Guild,
        user: Member,
        topic: dict,
        component_fields: list[dict],
        text_responses: dict[str, str],
        *,
        use_new_form: bool = False,
        panel_id: int | None = None,
        labels: dict | None = None,
    ):
        super().__init__(timeout=120)
        self.bot = bot
        self.guild = guild
        self.user = user
        self.topic = topic
        self.text_responses = text_responses
        self.component_responses: dict[str, str] = {}
        self.component_fields = component_fields
        self.use_new_form = use_new_form
        self.panel_id = panel_id
        self.selected_users: set[int] = set()
        labels = labels or {}
        yes_label = labels.get("yes", "Yes")
        no_label = labels.get("no", "No")
        default_option_label = labels.get("default_option", "Option 1")
        submit_label = labels.get("submit", "Open Ticket")

        for field in component_fields[:4]:
            ft = _get_field_type(field)
            fname = field.get("label") if use_new_form else field.get("name", "Field")
            fkey = field.get("key", fname) if use_new_form else fname
            config = field.get("config") or {}

            if ft == "checkbox":
                sel = ui.Select(
                    placeholder=config.get("placeholder") or f"Select for: {fname}"[:150],
                    options=[SelectOption(label=yes_label), SelectOption(label=no_label)],
                    min_values=1,
                    max_values=1,
                    custom_id=f"tcf:checkbox:{fkey}",
                )
                sel.callback = self._make_component_callback(fkey, "checkbox")
                self.add_item(sel)
            elif ft == "role_select":
                sel = ui.RoleSelect(
                    placeholder=config.get("placeholder") or f"Select a role for: {fname}"[:150],
                    min_values=1,
                    max_values=1,
                    custom_id=f"tcf:role:{fkey}",
                )
                sel.callback = self._make_component_callback(fkey, "role")
                self.add_item(sel)
            elif ft == "user_select":
                sel = ui.UserSelect(
                    placeholder=config.get("placeholder") or f"Select a user for: {fname}"[:150],
                    min_values=1,
                    max_values=1,
                    custom_id=f"tcf:user:{fkey}",
                )
                sel.callback = self._make_component_callback(fkey, "user")
                self.add_item(sel)
            elif ft == "channel_select":
                sel = ui.ChannelSelect(
                    placeholder=config.get("placeholder") or f"Select a channel for: {fname}"[:150],
                    min_values=1,
                    max_values=1,
                    custom_id=f"tcf:channel:{fkey}",
                )
                sel.callback = self._make_component_callback(fkey, "channel")
                self.add_item(sel)
            elif ft == "select":
                options_cfg = config.get("options") or []
                if isinstance(options_cfg, str):
                    options_cfg = [
                        {"label": o.strip(), "value": o.strip()}
                        for o in options_cfg.split(",")
                        if o.strip()
                    ]
                if options_cfg:
                    options = [
                        SelectOption(
                            label=str(o.get("label", o))[:100],
                            value=str(o.get("value", o.get("label", o)))[:100],
                        )
                        for o in options_cfg[:25]
                    ]
                else:
                    options = [SelectOption(label=default_option_label, value="1")]
                sel = ui.Select(
                    placeholder=config.get("placeholder") or f"Select for: {fname}"[:150],
                    options=options,
                    min_values=config.get("min_values", 1),
                    max_values=min(config.get("max_values", 1), len(options)),
                    custom_id=f"tcf:select:{fkey}",
                )
                sel.callback = self._make_component_callback(fkey, "select")
                self.add_item(sel)

        submit_btn = ui.Button(
            label=submit_label,
            style=ButtonStyle.green,
            custom_id="tcf:submit",
        )
        submit_btn.callback = self._submit
        self.add_item(submit_btn)

    def _make_component_callback(
        self,
        key: str,
        kind: str,
    ):
        async def callback(
            interaction: Interaction,
        ):
            vals = interaction.data.get("values", [])
            if kind in ("role", "user", "channel"):
                resolved = interaction.data.get("resolved", {})
                if kind == "role" and resolved.get("roles"):
                    rid = vals[0]
                    role_data = resolved["roles"].get(rid, {})
                    self.component_responses[key] = f"@{role_data.get('name', rid)} ({rid})"
                elif kind == "user" and resolved.get("users"):
                    uid = vals[0]
                    user_data = resolved["users"].get(uid, {})
                    self.component_responses[key] = f"{user_data.get('username', uid)} ({uid})"
                    self.selected_users.add(int(uid))
                elif kind == "channel" and resolved.get("channels"):
                    cid = vals[0]
                    ch_data = resolved["channels"].get(cid, {})
                    self.component_responses[key] = f"#{ch_data.get('name', cid)} ({cid})"
                else:
                    self.component_responses[key] = vals[0] if vals else "—"
            else:
                self.component_responses[key] = ", ".join(vals) if vals else "—"
            try:
                await interaction.response.defer()
            except HTTPException:
                pass

        return callback

    async def _submit(
        self,
        interaction: Interaction,
    ):
        all_responses = {**self.text_responses, **self.component_responses}
        try:
            await interaction.response.defer(ephemeral=True)
        except HTTPException:
            pass

        channel, err = await create_ticket(
            self.bot,
            self.guild,
            self.user,
            topic_record=self.topic,
            modal_responses=all_responses if all_responses else None,
            panel_id=self.panel_id,
            selected_users=list(self.selected_users) if self.selected_users else None,
        )
        if err:
            return await interaction.followup.send(err, ephemeral=True)
        locale = await resolve_locale(
            self.bot,
            user_id=interaction.user.id,
            guild_id=interaction.guild.id if interaction.guild else None,
        )
        await interaction.followup.send(
            await tr("cogs.tickets.component_form.success", locale=locale, channel=channel.mention),
            ephemeral=True,
        )
        self.stop()


class TicketModal(ui.Modal):
    def __init__(
        self,
        bot: "Slug",
        guild: Guild,
        user: Member,
        topic: dict,
        text_fields: list,
        *,
        component_fields: list[dict] | None = None,
        panel_id: int | None = None,
        use_new_form: bool = False,
        labels: dict | None = None,
    ):
        super().__init__(title=f"Open Ticket: {topic['name']}"[:45])
        self.bot = bot
        self.guild = guild
        self.user = user
        self.topic = topic
        self.panel_id = panel_id
        self.component_fields = component_fields or []
        self.use_new_form = use_new_form
        self.fields_meta: list[dict] = []
        labels = labels or {}
        select_role_ph = labels.get("select_role_placeholder", "Select a role")
        select_user_ph = labels.get("select_user_placeholder", "Select a user")
        select_channel_ph = labels.get("select_channel_placeholder", "Select a channel")
        select_option_ph = labels.get("select_option_placeholder", "Select an option")
        default_option = labels.get("default_option", "Option 1")
        checkbox_yes_no_desc = labels.get("checkbox_yes_no", "yes / no")

        for field in text_fields[:5]:
            if use_new_form:
                fcfg = field.get("config")
                if isinstance(fcfg, str):
                    try:
                        fcfg = json.loads(fcfg)
                    except Exception:
                        fcfg = {}
                fcfg = fcfg or {}

                ft = _get_field_type(field)
                fname = field["label"][:45]
                freq = bool(field.get("required", False))
                fkey = field.get("key", fname)
                fdesc = fcfg.get("description") or None
                if ft == "checkbox":
                    self.add_item(
                        ui.Label(
                            text=fname, description=fdesc, component=ui.Checkbox(default=False)
                        )
                    )
                    self.fields_meta.append({"name": fname, "key": fkey, "type": ft})
                    continue
                elif ft == "checkbox_group":
                    raw_opts = fcfg.get("options", [])
                    if isinstance(raw_opts, str):
                        parsed = [
                            {"label": o.strip(), "value": o.strip()}
                            for o in raw_opts.split(",")
                            if o.strip()
                        ]
                    elif isinstance(raw_opts, list):
                        parsed = []
                        for o in raw_opts:
                            if isinstance(o, dict):
                                parsed.append(o)
                            elif isinstance(o, str):
                                parsed.append({"label": o.strip(), "value": o.strip()})
                    else:
                        parsed = [{"label": "Option 1", "value": "option_1"}]
                    if not parsed:
                        parsed = [{"label": "Option 1", "value": "option_1"}]
                    select_opts = []
                    for o in parsed[:25]:
                        so = SelectOption(
                            label=str(o.get("label", "Option"))[:100],
                            value=str(o.get("value", o.get("label", "option")))[:100],
                        )
                        if o.get("description"):
                            so.description = str(o["description"])[:100]
                        select_opts.append(so)
                    self.add_item(
                        ui.Label(
                            text=fname,
                            description=fdesc,
                            component=ui.CheckboxGroup(
                                options=select_opts,
                                required=freq,
                                min_values=1 if freq else 0,
                                max_values=len(select_opts),
                            ),
                        )
                    )
                    self.fields_meta.append({"name": fname, "key": fkey, "type": ft})
                    continue
                elif ft == "file" or ft == "file_upload":
                    self.add_item(
                        ui.Label(
                            text=fname, description=fdesc, component=ui.FileUpload(required=freq)
                        )
                    )
                    self.fields_meta.append({"name": fname, "key": fkey, "type": ft})
                    continue
                elif ft == "select" or ft.endswith("_select"):
                    if ft == "role_select":
                        select_item = ui.RoleSelect(
                            placeholder=select_role_ph, min_values=1 if freq else 0, max_values=1
                        )
                    elif ft == "user_select":
                        select_item = ui.UserSelect(
                            placeholder=select_user_ph, min_values=1 if freq else 0, max_values=1
                        )
                    elif ft == "channel_select":
                        select_item = ui.ChannelSelect(
                            placeholder=select_channel_ph, min_values=1 if freq else 0, max_values=1
                        )
                    else:
                        opts_raw = fcfg.get("options", default_option)
                        if isinstance(opts_raw, list):
                            parsed = []
                            for o in opts_raw:
                                if isinstance(o, dict):
                                    parsed.append(o)
                                elif str(o).strip():
                                    parsed.append(
                                        {"label": str(o).strip(), "value": str(o).strip()}
                                    )
                        else:
                            parsed = [
                                {"label": o.strip(), "value": o.strip()}
                                for o in str(opts_raw).split(",")
                                if o.strip()
                            ]
                        if not parsed:
                            parsed = [{"label": default_option, "value": default_option}]
                        select_opts = []
                        for o in parsed[:25]:
                            so = SelectOption(
                                label=str(o.get("label", "Option"))[:100],
                                value=str(o.get("value", o.get("label", "option")))[:100],
                            )
                            if o.get("description"):
                                so.description = str(o["description"])[:100]
                            select_opts.append(so)
                        select_item = ui.Select(
                            placeholder=select_option_ph,
                            options=select_opts,
                            min_values=1 if freq else 0,
                            max_values=1,
                        )
                    self.add_item(ui.Label(text=fname, description=fdesc, component=select_item))
                    self.fields_meta.append({"name": fname, "key": fkey, "type": ft})
                    continue
                elif ft == "long_text" or ft == "paragraph":
                    style = TextStyle.paragraph
                    fdesc = fcfg.get("placeholder") or None
                else:
                    style = TextStyle.short
                    fdesc = fcfg.get("placeholder") or None
            else:
                ft = _resolve_field_type(field)
                if ft not in (
                    "short_text",
                    "long_text",
                    "checkbox",
                    "checkbox_group",
                    "file",
                    "file_upload",
                    "select",
                    "role_select",
                    "user_select",
                    "channel_select",
                ):
                    continue
                fname = field["name"][:45]
                fdesc = field.get("description") or (
                    checkbox_yes_no_desc if ft == "checkbox" else None
                )
                freq = True
                fkey = fname
                style = TextStyle.paragraph if ft == "long_text" else TextStyle.short

            if ft not in (
                "select",
                "role_select",
                "user_select",
                "channel_select",
                "checkbox",
                "checkbox_group",
                "file",
                "file_upload",
            ):
                self.add_item(
                    ui.TextInput(
                        label=fname,
                        placeholder=fdesc,
                        style=style,
                        required=freq,
                        max_length=1024,
                    )
                )
                self.fields_meta.append({"name": fname, "key": fkey, "type": ft})
            else:
                if ft == "checkbox":
                    self.add_item(ui.Label(text=fname, component=ui.Checkbox(default=False)))
                elif ft == "select" or ft.endswith("_select"):
                    if ft == "role_select":
                        select_item = ui.RoleSelect(
                            placeholder=select_role_ph, min_values=1 if freq else 0, max_values=1
                        )
                    elif ft == "user_select":
                        select_item = ui.UserSelect(
                            placeholder=select_user_ph, min_values=1 if freq else 0, max_values=1
                        )
                    elif ft == "channel_select":
                        select_item = ui.ChannelSelect(
                            placeholder=select_channel_ph, min_values=1 if freq else 0, max_values=1
                        )
                    else:
                        opts = [default_option]
                        select_item = ui.Select(
                            placeholder=select_option_ph,
                            options=[SelectOption(label=o[:100]) for o in opts[:25]],
                            min_values=1 if freq else 0,
                            max_values=1,
                        )
                    self.add_item(ui.Label(text=fname, component=select_item))
                self.fields_meta.append({"name": fname, "key": fkey, "type": ft})

    async def on_submit(
        self,
        interaction: Interaction,
    ):
        locale = await resolve_locale(
            self.bot,
            user_id=interaction.user.id,
            guild_id=interaction.guild.id if interaction.guild else None,
        )
        yes_text = await tr("cogs.tickets.modal.yes", locale=locale)
        no_text = await tr("cogs.tickets.modal.no", locale=locale)
        none_text = await tr("cogs.tickets.modal.none", locale=locale)
        responses: dict[str, str] = {}
        selected_users = set()
        for i, child in enumerate(self.children):
            if i >= len(self.fields_meta):
                continue
            meta = self.fields_meta[i]
            if isinstance(child, ui.TextInput):
                responses[meta["name"]] = child.value.strip()
            elif isinstance(child, ui.Label):
                comp = child.component
                if isinstance(comp, ui.Checkbox):
                    responses[meta["name"]] = yes_text if comp.checked else no_text
                elif isinstance(comp, ui.CheckboxGroup):
                    responses[meta["name"]] = (
                        ", ".join([str(v) for v in getattr(comp, "values", [])]) or none_text
                    )
                elif isinstance(comp, ui.FileUpload):
                    files = (
                        getattr(comp, "attachments", None) or getattr(comp, "values", None) or []
                    )
                    responses[meta["name"]] = ", ".join(
                        [getattr(f, "url", str(f)) for f in files]
                    ) or await tr("cogs.tickets.modal.no_file", locale=locale)
                elif hasattr(comp, "values"):
                    if isinstance(comp, ui.UserSelect):
                        formatted_users = []
                        resolved_users = interaction.data.get("resolved", {}).get("users", {})
                        for v in getattr(comp, "values", []):
                            uid = getattr(v, "id", None)
                            name = getattr(v, "name", None)
                            if uid is None:
                                try:
                                    uid = int(v)
                                except (ValueError, TypeError):
                                    pass
                            if uid:
                                selected_users.add(uid)
                            if not name and str(uid) in resolved_users:
                                name = resolved_users[str(uid)].get("username", str(uid))
                            formatted_users.append(f"{name or str(v)} ({uid or v})")
                        responses[meta["name"]] = ", ".join(formatted_users) or none_text
                    elif isinstance(comp, ui.RoleSelect):
                        formatted_roles = []
                        resolved_roles = interaction.data.get("resolved", {}).get("roles", {})
                        for v in getattr(comp, "values", []):
                            rid = getattr(v, "id", v)
                            name = getattr(v, "name", None)
                            if not name and str(rid) in resolved_roles:
                                name = resolved_roles[str(rid)].get("name", str(rid))
                            formatted_roles.append(f"@{name or str(v)} ({rid})")
                        responses[meta["name"]] = ", ".join(formatted_roles) or none_text
                    elif isinstance(comp, ui.ChannelSelect):
                        formatted_channels = []
                        resolved_channels = interaction.data.get("resolved", {}).get("channels", {})
                        for v in getattr(comp, "values", []):
                            cid = getattr(v, "id", v)
                            name = getattr(v, "name", None)
                            if not name and str(cid) in resolved_channels:
                                name = resolved_channels[str(cid)].get("name", str(cid))
                            formatted_channels.append(f"#{name or str(v)} ({cid})")
                        responses[meta["name"]] = ", ".join(formatted_channels) or none_text
                    else:
                        responses[meta["name"]] = (
                            ", ".join([str(v) for v in getattr(comp, "values", [])]) or none_text
                        )
            elif isinstance(child, ui.Checkbox):
                responses[meta["name"]] = yes_text if child.checked else no_text
            elif isinstance(child, ui.Select) or hasattr(child, "values"):
                responses[meta["name"]] = (
                    ", ".join([str(v) for v in getattr(child, "values", [])]) or none_text
                )

        if self.component_fields:
            try:
                await interaction.response.defer(ephemeral=True)
            except HTTPException:
                pass
            view = TicketComponentFormView(
                self.bot,
                self.guild,
                self.user,
                self.topic,
                self.component_fields,
                responses,
                use_new_form=self.use_new_form,
                panel_id=self.panel_id,
                labels={
                    "yes": await tr("cogs.tickets.component_form.yes", locale=locale),
                    "no": await tr("cogs.tickets.component_form.no", locale=locale),
                    "default_option": await tr(
                        "cogs.tickets.component_form.default_option", locale=locale
                    ),
                    "submit": await tr("cogs.tickets.component_form.submit", locale=locale),
                },
            )
            field_labels = []
            for f in self.component_fields:
                lbl = f.get("label") if self.use_new_form else f.get("name", "Field")
                field_labels.append(f"**{lbl}**")
            await interaction.followup.send(
                content=await tr(
                    "cogs.tickets.modal.complete_remaining_fields",
                    locale=locale,
                    fields=", ".join(field_labels),
                ),
                view=view,
                ephemeral=True,
            )
            return

        try:
            await interaction.response.defer(ephemeral=True)
        except HTTPException:
            pass
        channel, err = await create_ticket(
            self.bot,
            self.guild,
            self.user,
            topic_record=self.topic,
            modal_responses=responses,
            panel_id=self.panel_id,
        )
        if err:
            return await interaction.followup.send(err, ephemeral=True)
        await interaction.followup.send(
            await tr("cogs.tickets.modal.success", locale=locale, channel=channel.mention),
            ephemeral=True,
        )


class TicketControlView(SafeView):
    def __init__(
        self,
        bot: "Slug",
        *,
        claiming_enabled: bool = True,
        action_buttons: dict | None = None,
    ):
        super().__init__(timeout=None)
        self.bot = bot
        if isinstance(action_buttons, str):
            try:
                action_buttons = json.loads(action_buttons)
            except (ValueError, TypeError):
                action_buttons = None
        if isinstance(action_buttons, dict):
            _style_map = {
                "primary": ButtonStyle.primary,
                "secondary": ButtonStyle.secondary,
                "success": ButtonStyle.success,
                "danger": ButtonStyle.danger,
            }
            _key_map = {"close": "ticket:close", "claim": "ticket:claim"}
            for item in self.children:
                cid = getattr(item, "custom_id", None)
                for btn_key, btn_cid in _key_map.items():
                    cfg = action_buttons.get(btn_key)
                    if cid == btn_cid and isinstance(cfg, dict):
                        if cfg.get("label"):
                            item.label = cfg["label"][:80]
                        if cfg.get("emoji"):
                            try:
                                item.emoji = PartialEmoji.from_str(cfg["emoji"])
                            except Exception:
                                pass
                        if cfg.get("style") and cfg["style"] in _style_map:
                            item.style = _style_map[cfg["style"]]
        if not claiming_enabled:
            for item in list(self.children):
                if getattr(item, "custom_id", None) == "ticket:claim":
                    self.remove_item(item)

    @ui.button(
        label="Close",
        style=ButtonStyle.gray,
        custom_id="ticket:close",
    )
    async def close_ticket(
        self,
        interaction: Interaction,
        button: ui.Button,
    ):
        locale = await resolve_locale(
            self.bot,
            user_id=interaction.user.id,
            guild_id=interaction.guild.id if interaction.guild else None,
        )
        ticket = await get_ticket(self.bot, interaction.channel_id)
        if not ticket:
            return await self._respond(
                interaction,
                await tr("cogs.tickets.control_view.not_ticket_channel", locale=locale),
                ephemeral=True,
            )

        member = interaction.guild.get_member(interaction.user.id) or interaction.user
        is_owner = ticket["user_id"] == interaction.user.id
        is_support = await is_ticket_support(
            self.bot, interaction.guild, member, ticket.get("topic_id")
        )

        close_perm = "support"
        topic_row = None
        if ticket.get("topic_id"):
            topic_row = await self.bot.db.fetchrow(
                "SELECT close_permission, close_message FROM tickets.topics WHERE id = $1",
                ticket["topic_id"],
            )
            if topic_row and topic_row.get("close_permission"):
                close_perm = topic_row["close_permission"]

        allowed = False
        if close_perm == "everyone":
            allowed = True
        elif close_perm in ("support", "both"):
            allowed = is_owner or is_support
        elif close_perm == "admin":
            allowed = is_support
        else:
            allowed = is_owner or is_support

        if not allowed:
            return await self._respond(
                interaction,
                await tr("cogs.tickets.control_view.no_close_permission", locale=locale),
                ephemeral=True,
            )

        ticket_config = await get_ticket_config(self.bot, interaction.guild_id)
        rating_enabled = bool((ticket_config or {}).get("rating_enabled"))

        close_rendered = None
        if topic_row and topic_row.get("close_message"):
            close_extras = build_ticket_extras(
                ticket_row=ticket,
                channel=interaction.channel,
                creator=interaction.guild.get_member(ticket["user_id"]),
                closer=interaction.user,
                topic_row=topic_row,
            )
            close_rendered = await render_lifecycle_message(
                self.bot,
                interaction.guild_id,
                topic_row["close_message"],
                close_extras,
                member=interaction.user,
            )

        async def _send_closing_message():
            if close_rendered:
                content, embeds = close_rendered
                return await interaction.channel.send(content=content or None, embeds=embeds or [])
            return await interaction.channel.send(
                embed=Embed(
                    description=f"> 🔒 {interaction.user.mention} is closing this ticket...",
                    color=COLORS.NEUTRAL,
                )
            )

        if is_owner and rating_enabled:
            try:
                await interaction.response.send_modal(
                    TicketRatingModal(
                        bot=self.bot,
                        channel=interaction.channel,
                        member=member,
                        channel_id=interaction.channel_id,
                        guild_id=interaction.guild_id,
                        user_id=interaction.user.id,
                        opening_message_id=ticket.get("opening_message_id"),
                    )
                )
            except (HTTPException, InteractionResponded):
                await self._defer(interaction)
                closing_msg = await _send_closing_message()
                await close_ticket(self.bot, interaction.channel, member)
                if not close_rendered:
                    with suppress(HTTPException):
                        await closing_msg.edit(
                            embed=Embed(
                                description=f"> 🔒 {interaction.user.mention} has closed this ticket.",
                                color=COLORS.NEUTRAL,
                            )
                        )
        else:
            await self._defer(interaction)
            closing_msg = await _send_closing_message()
            await close_ticket(self.bot, interaction.channel, member)
            if not close_rendered:
                with suppress(HTTPException):
                    await closing_msg.edit(
                        embed=Embed(
                            description=f"> 🔒 {interaction.user.mention} has closed this ticket.",
                            color=COLORS.NEUTRAL,
                        )
                    )

    @ui.button(
        label="Claim",
        style=ButtonStyle.green,
        custom_id="ticket:claim",
    )
    async def claim_ticket(
        self,
        interaction: Interaction,
        button: ui.Button,
    ):
        locale = await resolve_locale(
            self.bot,
            user_id=interaction.user.id,
            guild_id=interaction.guild.id if interaction.guild else None,
        )
        ticket = await get_ticket(self.bot, interaction.channel_id)
        if not ticket:
            return await self._respond(
                interaction,
                await tr("cogs.tickets.control_view.not_ticket_channel", locale=locale),
                ephemeral=True,
            )

        member = interaction.guild.get_member(interaction.user.id) or interaction.user
        config = await self.bot.db.fetchrow(
            "SELECT support_role_ids, category_id, profiles_enabled FROM tickets.config WHERE guild_id = $1",
            interaction.guild_id,
        )
        topic_row = None
        if ticket.get("topic_id"):
            topic_row = await self.bot.db.fetchrow(
                "SELECT id, claim_effect, claim_category_id, category_id, keep_staff_visible_on_claim, staff_can_speak_on_claim, claim_message FROM tickets.topics WHERE id = $1",
                ticket["topic_id"],
            )

        async def _set_claimed_field(value):
            if not ticket["opening_message_id"]:
                return
            label = await tr("cogs.tickets.control_view.claimed_by_field", locale=locale)
            try:
                msg = await interaction.channel.fetch_message(ticket["opening_message_id"])
                if not msg.embeds:
                    return
                embeds = list(msg.embeds)
                embed = embeds[0]
                idx = next(
                    (i for i, f in enumerate(embed.fields) if f.name in (label, "Claimed by")), None
                )
                if value is None:
                    if idx is not None:
                        embed.remove_field(idx)
                elif idx is not None:
                    embed.set_field_at(idx, name=label, value=value, inline=False)
                else:
                    embed.add_field(name=label, value=value, inline=False)
                await msg.edit(embeds=embeds)
            except (NotFound, HTTPException):
                pass

        if ticket["claimed_by"]:
            if (
                interaction.user.id != ticket["claimed_by"]
                and not member.guild_permissions.manage_guild
            ):
                return await self._respond(
                    interaction,
                    await tr(
                        "cogs.tickets.control_view.already_claimed",
                        locale=locale,
                        user=f"<@{ticket['claimed_by']}>",
                    ),
                    ephemeral=True,
                )
            await self._defer(interaction)
            await self.bot.db.execute(
                "UPDATE tickets.open SET claimed_by = NULL WHERE channel_id = $1",
                interaction.channel_id,
            )
            from cogs.setup.tickets.utils import apply_claim_actions

            await apply_claim_actions(
                self.bot,
                interaction.channel,
                interaction.user,
                ticket,
                config,
                topic_row,
                is_claiming=False,
            )
            await _set_claimed_field(None)
            button.label = await tr("cogs.tickets.control_view.claim_button_label", locale=locale)
            button.style = ButtonStyle.green
            button.disabled = False
            try:
                await interaction.message.edit(view=self)
            except HTTPException:
                pass
            return await interaction.followup.send(
                embed=Embed(
                    description=f"> {await tr('cogs.tickets.control_view.unclaimed_message', locale=locale, user=interaction.user.mention)}",
                    color=COLORS.NEUTRAL,
                )
            )

        if interaction.user.id == ticket["user_id"]:
            return await self._respond(
                interaction,
                await tr("cogs.tickets.control_view.cannot_claim_own", locale=locale),
                ephemeral=True,
            )
        if not await is_ticket_support(self.bot, interaction.guild, member, ticket.get("topic_id")):
            return await self._respond(
                interaction,
                await tr("cogs.tickets.control_view.no_claim_permission", locale=locale),
                ephemeral=True,
            )

        await self._defer(interaction)
        await self.bot.db.execute(
            "UPDATE tickets.open SET claimed_by = $1 WHERE channel_id = $2",
            interaction.user.id,
            interaction.channel_id,
        )

        from cogs.setup.tickets.utils import apply_claim_actions

        await apply_claim_actions(
            self.bot,
            interaction.channel,
            interaction.user,
            ticket,
            config,
            topic_row,
            is_claiming=True,
        )

        await _set_claimed_field(interaction.user.mention)
        button.label = await tr("cogs.tickets.control_view.unclaim_button_label", locale=locale)
        button.style = ButtonStyle.danger
        button.disabled = False
        try:
            await interaction.message.edit(view=self)
        except HTTPException:
            pass

        rendered = None
        if topic_row and topic_row.get("claim_message"):
            claim_extras = build_ticket_extras(
                ticket_row=ticket,
                channel=interaction.channel,
                creator=interaction.guild.get_member(ticket["user_id"]),
                claimer=interaction.user,
                topic_row=topic_row,
            )
            rendered = await render_lifecycle_message(
                self.bot,
                interaction.guild_id,
                topic_row["claim_message"],
                claim_extras,
                member=interaction.user,
            )
        if rendered:
            content, embeds = rendered
            await interaction.followup.send(content=content or None, embeds=embeds or [])
        else:
            await interaction.followup.send(
                embed=Embed(
                    description=f"> {await tr('cogs.tickets.control_view.claimed_message', locale=locale, user=interaction.user.mention)}",
                    color=COLORS.APPROVE,
                )
            )


class TicketClosedView(SafeView):
    def __init__(
        self,
        bot: "Slug",
    ):
        super().__init__(timeout=None)
        self.bot = bot

    @ui.button(
        label="Reopen",
        style=ButtonStyle.gray,
        custom_id="ticket:reopen",
    )
    async def reopen_ticket(
        self,
        interaction: Interaction,
        button: ui.Button,
    ):
        locale = await resolve_locale(
            self.bot,
            user_id=interaction.user.id,
            guild_id=interaction.guild.id if interaction.guild else None,
        )
        ticket = await get_ticket(self.bot, interaction.channel_id)
        if not ticket:
            return await self._respond(
                interaction,
                await tr("cogs.tickets.closed_view.not_ticket_channel", locale=locale),
                ephemeral=True,
            )

        member = interaction.guild.get_member(interaction.user.id) or interaction.user
        if not await is_ticket_support(self.bot, interaction.guild, member, ticket.get("topic_id")):
            return await self._respond(
                interaction,
                await tr("cogs.tickets.closed_view.no_reopen_permission", locale=locale),
                ephemeral=True,
            )

        await self._defer(interaction)
        await reopen_ticket(self.bot, interaction.channel, member)

    @ui.button(
        label="Delete",
        style=ButtonStyle.gray,
        custom_id="ticket:delete",
    )
    async def delete_ticket_btn(
        self,
        interaction: Interaction,
        button: ui.Button,
    ):
        locale = await resolve_locale(
            self.bot,
            user_id=interaction.user.id,
            guild_id=interaction.guild.id if interaction.guild else None,
        )
        ticket = await get_ticket(self.bot, interaction.channel_id)
        if not ticket:
            return await self._respond(
                interaction,
                await tr("cogs.tickets.closed_view.not_ticket_channel", locale=locale),
                ephemeral=True,
            )

        member = interaction.guild.get_member(interaction.user.id) or interaction.user
        is_support = await is_ticket_support(
            self.bot, interaction.guild, member, ticket.get("topic_id")
        )

        delete_perm = "support"
        if ticket.get("topic_id"):
            topic_row = await self.bot.db.fetchrow(
                "SELECT delete_permission FROM tickets.topics WHERE id = $1", ticket["topic_id"]
            )
            if topic_row and topic_row.get("delete_permission"):
                delete_perm = topic_row["delete_permission"]

        allowed = False
        if delete_perm == "everyone":
            allowed = True
        elif delete_perm == "support":
            allowed = is_support
        elif delete_perm == "admin":
            allowed = is_support and member.guild_permissions.manage_guild

        if not allowed:
            return await self._respond(
                interaction,
                await tr("cogs.tickets.closed_view.no_delete_permission", locale=locale),
                ephemeral=True,
            )

        await self._respond(
            interaction, await tr("cogs.tickets.closed_view.deleting_message", locale=locale)
        )
        await asyncio.sleep(3)
        await delete_ticket(self.bot, interaction.channel, member)


class TicketPanelView(SafeView):
    def __init__(
        self,
        bot: "Slug",
        panel_id: int,
        dropdowns: list = None,
        mode: str = "dropdown",
        topics: list = None,
        dropdown_placeholder: str = "Choose a topic...",
    ):
        super().__init__(timeout=None)
        self.bot = bot
        self.panel_id = panel_id

        if not dropdowns and topics:
            if mode == "button":
                for topic in topics[:25]:
                    btn = ui.Button(
                        label=topic["name"][:80],
                        emoji=_clean_emoji(topic.get("emoji")) or None,
                        custom_id=f"ticket:panel:{panel_id}:topic:{topic['id']}",
                        style=ButtonStyle.secondary,
                    )
                    btn.callback = self._make_callback(panel_id, preset_topic_id=topic["id"])
                    self.add_item(btn)
            else:
                options = [
                    SelectOption(
                        label=topic["name"][:100],
                        value=str(topic["id"]),
                        description=(
                            topic["description"][:100] if topic.get("description") else None
                        ),
                        emoji=_clean_emoji(topic.get("emoji")) or None,
                    )
                    for topic in topics[:25]
                ]
                if options:
                    select = ui.Select(
                        placeholder=dropdown_placeholder[:150],
                        options=options,
                        custom_id=f"ticket:panel:{panel_id}:dropdown",
                        min_values=1,
                        max_values=1,
                    )
                    select.callback = self._make_callback(panel_id)
                    self.add_item(select)
        elif dropdowns:
            for row_idx, dropdown in enumerate(dropdowns[:5]):
                options = [
                    SelectOption(
                        label=opt["label"][:100],
                        value=str(opt["topic_id"]),
                        description=(opt["description"][:100] if opt.get("description") else None),
                        emoji=_clean_emoji(opt.get("emoji")) or None,
                    )
                    for opt in dropdown.get("options", [])[:25]
                    if opt.get("topic_id")
                ]
                if not options:
                    continue

                select = ui.Select(
                    placeholder=dropdown.get("label", dropdown_placeholder)[:150],
                    options=options,
                    custom_id=f"ticket:panel:{panel_id}:row:{row_idx}",
                    min_values=1,
                    max_values=1,
                )
                select.callback = self._make_callback(panel_id)
                self.add_item(select)

    def _make_callback(
        self,
        panel_id: int,
        preset_topic_id: int = None,
    ):
        bot = self.bot

        async def callback(
            interaction: Interaction,
        ):
            locale = await resolve_locale(
                bot,
                user_id=interaction.user.id,
                guild_id=interaction.guild.id if interaction.guild else None,
            )
            try:
                if preset_topic_id is not None:
                    topic_id = preset_topic_id
                else:
                    topic_id = int(interaction.data["values"][0])
            except (KeyError, ValueError, IndexError):
                return await self._respond(
                    interaction,
                    await tr("cogs.tickets.panel_view.invalid_selection", locale=locale),
                    ephemeral=True,
                )

            config = await bot.db.fetchrow(
                "SELECT * FROM tickets.config WHERE guild_id = $1",
                interaction.guild_id,
            )
            if not config or not config["enabled"]:
                return await self._respond(
                    interaction,
                    await tr("cogs.tickets.panel_view.disabled", locale=locale),
                    ephemeral=True,
                )

            if await bot.db.fetchval(
                "SELECT 1 FROM tickets.blacklist WHERE guild_id = $1 AND user_id = $2",
                interaction.guild_id,
                interaction.user.id,
            ):
                return await self._respond(
                    interaction,
                    await tr("cogs.tickets.panel_view.blacklisted", locale=locale),
                    ephemeral=True,
                )

            panel_row = await bot.db.fetchrow(
                "SELECT * FROM tickets.panels WHERE id = $1", panel_id
            )
            limit = (
                panel_row["max_open"]
                if panel_row and panel_row.get("max_open")
                else config["limit_per_user"]
            )

            open_count = await bot.db.fetchval(
                "SELECT COUNT(*) FROM tickets.open WHERE guild_id = $1 AND user_id = $2 AND status = 'open'",
                interaction.guild_id,
                interaction.user.id,
            )
            if open_count >= limit:
                return await self._respond(
                    interaction,
                    await tr(
                        "cogs.tickets.panel_view.limit_exceeded",
                        locale=locale,
                        count=open_count,
                        limit=limit,
                    ),
                    ephemeral=True,
                )

            topic = await bot.db.fetchrow("SELECT * FROM tickets.topics WHERE id = $1", topic_id)
            if not topic:
                return await self._respond(
                    interaction,
                    await tr("cogs.tickets.panel_view.not_found", locale=locale),
                    ephemeral=True,
                )

            member = interaction.guild.get_member(interaction.user.id) or interaction.user
            all_fields = []
            use_new_form = False

            if topic.get("form_id"):
                rows = await bot.db.fetch(
                    "SELECT * FROM tickets.form_fields WHERE form_id = $1 ORDER BY position ASC, id ASC LIMIT 10",
                    topic["form_id"],
                )
                all_fields = list(rows)
                use_new_form = True

            if not all_fields:
                all_fields = list(
                    await bot.db.fetch(
                        "SELECT * FROM tickets.topic_modals WHERE topic_id = $1 AND enabled = TRUE ORDER BY id LIMIT 5",
                        topic["id"],
                    )
                )

            text_fields, component_fields = (
                _split_form_fields(all_fields) if all_fields else ([], [])
            )

            if text_fields:
                try:
                    await interaction.response.send_modal(
                        TicketModal(
                            bot,
                            interaction.guild,
                            member,
                            dict(topic),
                            text_fields,
                            component_fields=component_fields,
                            panel_id=panel_id,
                            use_new_form=use_new_form,
                            labels={
                                "select_role_placeholder": await tr(
                                    "cogs.tickets.modal.select_role_placeholder", locale=locale
                                ),
                                "select_user_placeholder": await tr(
                                    "cogs.tickets.modal.select_user_placeholder", locale=locale
                                ),
                                "select_channel_placeholder": await tr(
                                    "cogs.tickets.modal.select_channel_placeholder", locale=locale
                                ),
                                "select_option_placeholder": await tr(
                                    "cogs.tickets.modal.select_option_placeholder", locale=locale
                                ),
                                "default_option": await tr(
                                    "cogs.tickets.modal.default_option", locale=locale
                                ),
                                "checkbox_yes_no": await tr(
                                    "cogs.tickets.modal.checkbox_yes_no", locale=locale
                                ),
                            },
                        )
                    )
                except HTTPException:
                    pass
                return

            if component_fields:
                await self._respond(
                    interaction,
                    await tr("cogs.tickets.panel_view.complete_fields", locale=locale),
                    view=TicketComponentFormView(
                        bot,
                        interaction.guild,
                        member,
                        dict(topic),
                        component_fields,
                        {},
                        use_new_form=use_new_form,
                        panel_id=panel_id,
                        labels={
                            "yes": await tr("cogs.tickets.component_form.yes", locale=locale),
                            "no": await tr("cogs.tickets.component_form.no", locale=locale),
                            "default_option": await tr(
                                "cogs.tickets.component_form.default_option", locale=locale
                            ),
                            "select_option_placeholder": await tr(
                                "cogs.tickets.component_form.select_option_placeholder",
                                locale=locale,
                            ),
                            "submit": await tr("cogs.tickets.component_form.submit", locale=locale),
                        },
                    ),
                    ephemeral=True,
                )
                return

            await self._defer(interaction, ephemeral=True)
            try:
                channel, err = await create_ticket(
                    bot, interaction.guild, member, topic_record=dict(topic), panel_id=panel_id
                )
            except Exception:
                log.exception("Ticket panel create failed for guild %s", interaction.guild_id)
                return await self._respond(
                    interaction,
                    await tr("cogs.tickets.panel_view.create_failed", locale=locale),
                    ephemeral=True,
                )
            if err:
                return await self._respond(interaction, err, ephemeral=True)
            await self._respond(
                interaction,
                await tr("cogs.tickets.panel_view.success", locale=locale, channel=channel.mention),
                ephemeral=True,
            )

        return callback


class _CloseRequestView(SafeView):
    def __init__(
        self,
        bot: "Slug",
        requester: Member,
        *,
        labels: Optional[dict] = None,
    ):
        super().__init__(timeout=300)
        self.bot = bot
        self.requester = requester
        self.message: Optional[Message] = None

        if labels:
            for child in self.children:
                if isinstance(child, ui.Button):
                    if child.label == "Accept Close":
                        child.label = labels.get("accept", "Accept Close")
                    elif child.label == "Deny":
                        child.label = labels.get("deny", "Deny")

    @ui.button(label="Accept Close", style=ButtonStyle.danger, emoji="🔒")
    async def accept(
        self,
        interaction: Interaction,
        button: ui.Button,
    ):
        await self._defer(interaction)
        locale = await resolve_locale(
            self.bot,
            user_id=interaction.user.id,
            guild_id=interaction.guild.id if interaction.guild else None,
        )
        ticket = await get_ticket(self.bot, interaction.channel_id)
        if not ticket:
            return await self._respond(
                interaction,
                await tr("cogs.tickets.close_request_view.not_ticket_channel", locale=locale),
                ephemeral=True,
            )
        if interaction.user.id != ticket["user_id"] and not await is_ticket_support(
            self.bot,
            interaction.guild,
            interaction.guild.get_member(interaction.user.id) or interaction.user,
            ticket.get("topic_id"),
        ):
            return await self._respond(
                interaction,
                await tr("cogs.tickets.close_request_view.cannot_accept", locale=locale),
                ephemeral=True,
            )
        self.stop()
        await close_ticket(self.bot, interaction.channel, self.requester)

    @ui.button(label="Deny", style=ButtonStyle.secondary, emoji="✖️")
    async def deny(
        self,
        interaction: Interaction,
        button: ui.Button,
    ):
        await self._defer(interaction)
        locale = await resolve_locale(
            self.bot,
            user_id=interaction.user.id,
            guild_id=interaction.guild.id if interaction.guild else None,
        )
        ticket = await get_ticket(self.bot, interaction.channel_id)
        if not ticket:
            return await self._respond(
                interaction,
                await tr("cogs.tickets.close_request_view.not_ticket", locale=locale),
                ephemeral=True,
            )
        if interaction.user.id != ticket["user_id"] and not await is_ticket_support(
            self.bot,
            interaction.guild,
            interaction.guild.get_member(interaction.user.id) or interaction.user,
            ticket.get("topic_id"),
        ):
            return await self._respond(
                interaction,
                await tr("cogs.tickets.close_request_view.cannot_deny", locale=locale),
                ephemeral=True,
            )
        await interaction.message.delete()
        self.stop()

    async def on_timeout(self) -> None:
        for child in self.children:
            if isinstance(child, ui.Button):
                child.disabled = True
        if self.message is not None:
            try:
                await self.message.edit(view=self)
            except HTTPException:
                pass


class DynamicTicketJoinApprove(
    ui.DynamicItem[ui.Button],
    template=r"^ticket:join:(?P<channel_id>\d+):(?P<action>approve|decline)$",
):
    def __init__(
        self,
        channel_id: int,
        action: str,
    ):
        style = ButtonStyle.green if action == "approve" else ButtonStyle.danger
        label = "Approve" if action == "approve" else "Decline"
        super().__init__(
            ui.Button(
                style=style,
                label=label,
                custom_id=f"ticket:join:{channel_id}:{action}",
            )
        )
        self.channel_id = channel_id
        self.action = action

    @classmethod
    async def from_custom_id(
        cls,
        interaction: Interaction,
        item: ui.Item,
        match,
        /,
    ):
        return cls(int(match["channel_id"]), match["action"])

    async def callback(
        self,
        interaction: Interaction,
    ):
        await interaction.response.defer()

        locale = await resolve_locale(
            interaction.client,
            user_id=interaction.user.id,
            guild_id=interaction.guild.id if interaction.guild else None,
        )
        channel = interaction.client.get_channel(self.channel_id)
        if not channel:
            try:
                channel = await interaction.client.fetch_channel(self.channel_id)
            except HTTPException:
                pass

        if not channel or not isinstance(channel, TextChannel):
            await interaction.edit_original_response(
                content=await tr("cogs.tickets.dynamic_join.channel_deleted", locale=locale),
                view=None,
            )
            return

        ticket_row = await interaction.client.db.fetchrow(
            "SELECT * FROM tickets.open WHERE channel_id = $1", self.channel_id
        )
        if not ticket_row or ticket_row["status"] != "open":
            await interaction.edit_original_response(
                content=await tr("cogs.tickets.dynamic_join.ticket_closed", locale=locale),
                view=None,
            )
            return

        if self.action == "approve":
            try:
                await channel.set_permissions(
                    interaction.user,
                    view_channel=True,
                    send_messages=True,
                    read_message_history=True,
                    attach_files=True,
                )
                await channel.send(
                    await tr(
                        "cogs.tickets.dynamic_join.joined_message",
                        locale=locale,
                        user=interaction.user.mention,
                    )
                )
                await interaction.edit_original_response(
                    content=await tr(
                        "cogs.tickets.dynamic_join.approved_response",
                        locale=locale,
                        channel=channel.mention,
                    ),
                    view=None,
                )
            except HTTPException as e:
                await interaction.edit_original_response(
                    content=await tr(
                        "cogs.tickets.dynamic_join.approval_failed", locale=locale, error=str(e)
                    ),
                    view=None,
                )
        else:
            try:
                await channel.send(
                    await tr(
                        "cogs.tickets.dynamic_join.declined_message",
                        locale=locale,
                        user=interaction.user.mention,
                    )
                )
            except HTTPException:
                pass
            await interaction.edit_original_response(
                content=await tr("cogs.tickets.dynamic_join.declined_response", locale=locale),
                view=None,
            )
