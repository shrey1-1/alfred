# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

from typing import TYPE_CHECKING

import discord

from cogs.setup.modules.buttonrole.helpers import (
    get_button_style,
    parse_emoji,
)
from bot.slug.parser.TagScript.executor import ActionExecutor
from bot.slug.parser.parser import EmbedParser

if TYPE_CHECKING:
    from bot.slug.compat import Slug


class PersistentRoleButton(discord.ui.Button):
    def __init__(
        self,
        *,
        label: str,
        role_id: int,
        emoji: discord.PartialEmoji | str | None = None,
        style: discord.ButtonStyle = discord.ButtonStyle.primary,
    ) -> None:
        super().__init__(
            label=label or None,
            emoji=emoji,
            style=style,
            custom_id=f"btnrole:{role_id}:{label or ''}",
        )
        self.role_id = role_id

    async def callback(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True)
        from bot.slug.compat import tr, resolve_locale

        member = interaction.user
        role = interaction.guild.get_role(self.role_id)
        bot = interaction.client
        locale = await resolve_locale(
            bot, user_id=interaction.user.id, guild_id=interaction.guild.id
        )

        if not role:
            return await interaction.followup.send(
                await tr("config.buttonrole.role_gone", locale=locale), ephemeral=True
            )

        if role in member.roles:
            await member.remove_roles(role, reason="Button role")
            await interaction.followup.send(
                await tr("config.buttonrole.role_removed_user", locale=locale, role=role.mention),
                ephemeral=True,
            )
        elif role.permissions.administrator or not role.is_assignable():
            await interaction.followup.send(
                await tr("config.buttonrole.role_gone", locale=locale), ephemeral=True
            )
        else:
            await member.add_roles(role, reason="Button role")
            await interaction.followup.send(
                await tr("config.buttonrole.role_added_user", locale=locale, role=role.mention),
                ephemeral=True,
            )


class PersistentMessageButton(discord.ui.Button):
    def __init__(
        self,
        *,
        label: str,
        button_id: int,
        bot: "Slug",
        emoji: discord.PartialEmoji | str | None = None,
        style: discord.ButtonStyle = discord.ButtonStyle.primary,
    ) -> None:
        super().__init__(
            label=label,
            emoji=emoji,
            style=style,
            custom_id=f"btnmsg:{button_id}",
        )
        self.button_id = button_id
        self.bot = bot

    async def callback(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True)
        row = await self.bot.db.fetchrow(
            "SELECT embed_code, ephemeral, enabled FROM public.button_messages WHERE id = $1",
            self.button_id,
        )
        if not row or not row["enabled"]:
            from bot.slug.compat import tr, resolve_locale

            locale = await resolve_locale(
                self.bot,
                user_id=interaction.user.id,
                guild_id=interaction.guild.id if interaction.guild else None,
            )
            return await interaction.followup.send(
                await tr("config.buttonmessage.button_data_missing", locale=locale), ephemeral=True
            )

        text = ActionExecutor._replace_placeholders(row["embed_code"], interaction)
        response = EmbedParser().parse(text)
        ephemeral = bool(row["ephemeral"]) if row["ephemeral"] is not None else True

        view = response.layout_view or response.view
        content = response.content
        embeds = response.embeds or []
        if response.layout_view:
            content = None
            embeds = []

        kwargs: dict = {"ephemeral": ephemeral}
        if content:
            kwargs["content"] = content
        if embeds:
            kwargs["embeds"] = embeds
        if view:
            kwargs["view"] = view

        if not kwargs.get("content") and not kwargs.get("embeds") and not kwargs.get("view"):
            from bot.slug.compat import tr, resolve_locale

            locale = await resolve_locale(
                self.bot,
                user_id=interaction.user.id,
                guild_id=interaction.guild.id if interaction.guild else None,
            )
            return await interaction.followup.send(
                await tr("config.buttonmessage.button_data_missing", locale=locale), ephemeral=True
            )

        await interaction.followup.send(**kwargs)


async def build_message_view(
    bot: "Slug",
    guild_id: int,
    channel_id: int,
    message_id: int,
) -> discord.ui.View:
    view = discord.ui.View(timeout=None)

    msg_rows = await bot.db.fetch(
        """
        SELECT id, label, emoji, style
        FROM public.button_messages
        WHERE guild_id = $1 AND channel_id = $2 AND message_id = $3
        ORDER BY id
        """,
        guild_id,
        channel_id,
        message_id,
    )
    for row in msg_rows:
        view.add_item(
            PersistentMessageButton(
                label=row["label"],
                emoji=parse_emoji(row["emoji"]),
                style=get_button_style(row["style"]),
                button_id=row["id"],
                bot=bot,
            )
        )

    role_rows = await bot.db.fetch(
        """
        SELECT label, emoji, style, role_id
        FROM public.button_roles
        WHERE guild_id = $1 AND channel_id = $2 AND message_id = $3
        ORDER BY id
        """,
        guild_id,
        channel_id,
        message_id,
    )
    for row in role_rows:
        view.add_item(
            PersistentRoleButton(
                label=row["label"] or None,
                emoji=parse_emoji(row["emoji"]),
                style=get_button_style(row["style"]),
                role_id=row["role_id"],
            )
        )

    return view
