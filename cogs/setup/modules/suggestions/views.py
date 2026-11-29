# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

from datetime import datetime, timezone
from typing import TYPE_CHECKING

import discord
from discord.ui import Button, Modal, View, button
from discord import ButtonStyle, HTTPException, Interaction, Member, TextChannel, User
from bot.slug.compat import COLORS

if TYPE_CHECKING:
    from bot.slug.compat import Slug


_STATUS_MAP = {
    "pending": ("New Suggestion", COLORS.NEUTRAL),
    "approved": ("Suggestion Approved", 0x57F287),
    "denied": ("Suggestion Denied", 0xED4245),
    "considering": ("Suggestion Under Consideration", 0xFEE75C),
}


def build_suggestion_embed(
    user: Member | User,
    suggestion_text: str,
    suggestion_id: int,
    *,
    upvotes: int = 0,
    downvotes: int = 0,
    status: str = "pending",
    staff_response: str | None = None,
    bot_name: str = "slug",
    bot_icon: str | None = None,
    anonymous: bool = False,
) -> discord.Embed:
    title, color = _STATUS_MAP.get(status, _STATUS_MAP["pending"])
    embed = discord.Embed(title=title, color=color, timestamp=datetime.now(timezone.utc))
    if anonymous:
        embed.set_author(
            name="Anonymous User", icon_url="https://cdn.discordapp.com/embed/avatars/0.png"
        )
    else:
        embed.set_author(
            name=f"{user.display_name} : ({user.id})", icon_url=user.display_avatar.url
        )
    embed.add_field(name="Suggestion", value=f"```\n{suggestion_text}\n```", inline=False)
    embed.add_field(name="👍 Upvotes", value=f"```\n{str(upvotes)}\n```", inline=True)
    embed.add_field(name="👎 Downvotes", value=f"```\n{str(downvotes)}\n```", inline=True)
    if staff_response and status != "pending":
        embed.add_field(name="Staff Response", value=staff_response, inline=False)
    footer = (
        f"{bot_name} · Suggestion #{suggestion_id}"
        if suggestion_id
        else f"{bot_name} · Use ;suggest for suggestions"
    )
    embed.set_footer(text=footer, icon_url=bot_icon)
    return embed


class SuggestionModal(Modal, title="New Suggestion"):
    suggestion = discord.ui.TextInput(
        label="Your Suggestion",
        placeholder="Describe your idea...",
        style=discord.TextStyle.paragraph,
        max_length=1000,
        required=True,
    )

    def __init__(self, bot: "Slug") -> None:
        super().__init__()
        self.bot = bot

    async def on_submit(self, interaction: Interaction) -> None:
        await interaction.response.defer(ephemeral=True)
        guild = interaction.guild
        if not guild:
            return

        row = await self.bot.db.fetchrow(
            "SELECT channel_id, enabled, anonymous, create_thread FROM public.suggestion_config WHERE guild_id = $1",
            guild.id,
        )
        from bot.slug.compat import tr, resolve_locale

        locale = await resolve_locale(self.bot, user_id=interaction.user.id, guild_id=guild.id)
        if not row or not row["enabled"]:
            return await interaction.followup.send(
                await tr("config.suggestions.not_configured_or_disabled", locale=locale),
                ephemeral=True,
            )

        is_anonymous = bool(row.get("anonymous", False))
        create_thread = bool(row.get("create_thread", True))

        channel = guild.get_channel(row["channel_id"])
        if not isinstance(channel, TextChannel):
            return await interaction.followup.send(
                await tr("config.suggestions.channel_missing", locale=locale), ephemeral=True
            )

        user = interaction.user
        suggestion_text = self.suggestion.value

        embed = build_suggestion_embed(
            user,
            suggestion_text,
            0,
            bot_name=self.bot.user.name,
            bot_icon=self.bot.user.display_avatar.url,
            anonymous=is_anonymous,
        )
        view = SuggestionView(self.bot)
        msg = await channel.send(embed=embed, view=view)

        suggestion_id = await self.bot.db.fetchval(
            """
            INSERT INTO public.suggestions (guild_id, user_id, suggestion, message_id, channel_id, anonymous)
            VALUES ($1, $2, $3, $4, $5, $6)
            RETURNING id
            """,
            guild.id,
            user.id,
            suggestion_text,
            msg.id,
            channel.id,
            is_anonymous,
        )

        embed = build_suggestion_embed(
            user,
            suggestion_text,
            suggestion_id,
            bot_name=self.bot.user.name,
            bot_icon=self.bot.user.display_avatar.url,
            anonymous=is_anonymous,
        )
        await msg.edit(embed=embed)

        if create_thread:
            try:
                if is_anonymous:
                    thread_name = f"Suggestion #{suggestion_id}"
                else:
                    thread_name = await tr(
                        "config.suggestions.thread_name", locale=locale, user=user.display_name
                    )
                thread = await msg.create_thread(name=thread_name)
                await self.bot.db.execute(
                    "UPDATE public.suggestions SET thread_id = $1 WHERE id = $2",
                    thread.id,
                    suggestion_id,
                )
            except HTTPException:
                pass

        await interaction.followup.send(
            await tr("config.suggestions.submitted", locale=locale, channel=channel.mention),
            ephemeral=True,
        )


class SuggestionView(View):
    def __init__(self, bot: "Slug") -> None:
        super().__init__(timeout=None)
        self.bot = bot

    @button(
        label="Upvote",
        emoji="👍",
        style=ButtonStyle.success,
        custom_id="suggestion:upvote",
    )
    async def upvote(self, interaction: Interaction, button: Button) -> None:
        await self._handle_vote(interaction, "upvote")

    @button(
        label="Downvote",
        emoji="👎",
        style=ButtonStyle.danger,
        custom_id="suggestion:downvote",
    )
    async def downvote(self, interaction: Interaction, button: Button) -> None:
        await self._handle_vote(interaction, "downvote")

    @button(
        label="Create Suggestion",
        emoji="📝",
        style=ButtonStyle.primary,
        custom_id="suggestion:create",
    )
    async def create(self, interaction: Interaction, button: Button) -> None:
        await interaction.response.send_modal(SuggestionModal(self.bot))

    async def _handle_vote(self, interaction: Interaction, vote_type: str) -> None:
        await interaction.response.defer()
        row = await self.bot.db.fetchrow(
            "SELECT id, user_id, upvotes, downvotes, status, suggestion, anonymous FROM public.suggestions WHERE message_id = $1",
            interaction.message.id,
        )
        from bot.slug.compat import tr, resolve_locale

        locale = await resolve_locale(
            self.bot,
            user_id=interaction.user.id,
            guild_id=interaction.guild.id if interaction.guild else None,
        )
        if not row:
            return await interaction.followup.send(
                await tr("config.suggestions.vote_not_found", locale=locale), ephemeral=True
            )
        if row["status"] != "pending":
            return await interaction.followup.send(
                await tr("config.suggestions.voting_closed", locale=locale), ephemeral=True
            )
        if row["user_id"] == interaction.user.id:
            return await interaction.followup.send(
                await tr("config.suggestions.no_self_vote", locale=locale), ephemeral=True
            )

        suggestion_id = row["id"]
        existing = await self.bot.db.fetchrow(
            "SELECT vote_type FROM public.suggestion_votes WHERE suggestion_id = $1 AND user_id = $2",
            suggestion_id,
            interaction.user.id,
        )

        if existing:
            if existing["vote_type"] == vote_type:
                await self.bot.db.execute(
                    "DELETE FROM public.suggestion_votes WHERE suggestion_id = $1 AND user_id = $2",
                    suggestion_id,
                    interaction.user.id,
                )
            else:
                await self.bot.db.execute(
                    "UPDATE public.suggestion_votes SET vote_type = $1 WHERE suggestion_id = $2 AND user_id = $3",
                    vote_type,
                    suggestion_id,
                    interaction.user.id,
                )
        else:
            await self.bot.db.execute(
                "INSERT INTO public.suggestion_votes (suggestion_id, user_id, vote_type) VALUES ($1, $2, $3)",
                suggestion_id,
                interaction.user.id,
                vote_type,
            )

        upvotes = await self.bot.db.fetchval(
            "SELECT COUNT(*) FROM public.suggestion_votes WHERE suggestion_id = $1 AND vote_type = 'upvote'",
            suggestion_id,
        )
        downvotes = await self.bot.db.fetchval(
            "SELECT COUNT(*) FROM public.suggestion_votes WHERE suggestion_id = $1 AND vote_type = 'downvote'",
            suggestion_id,
        )
        await self.bot.db.execute(
            "UPDATE public.suggestions SET upvotes = $1, downvotes = $2 WHERE id = $3",
            upvotes,
            downvotes,
            suggestion_id,
        )

        author = (
            interaction.guild.get_member(row["user_id"]) if interaction.guild else None
        ) or await self.bot.fetch_user(row["user_id"])
        embed = build_suggestion_embed(
            author,
            row["suggestion"],
            suggestion_id,
            upvotes=upvotes,
            downvotes=downvotes,
            bot_name=self.bot.user.name,
            bot_icon=self.bot.user.display_avatar.url,
            anonymous=bool(row.get("anonymous", False)),
        )
        await interaction.edit_original_response(embed=embed)
