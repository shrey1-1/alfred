# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

import logging

import discord

from cogs.setup.modules._header import *
from cogs.setup.modules.suggestions.views import (
    SuggestionModal,
    SuggestionView,
    build_suggestion_embed,
)

_slog = logging.getLogger("slug.suggestions.ipc")


class SuggestionsMixin(MixinMeta):
    def _register_suggestions_ipc(self) -> bool:
        if not hasattr(self.bot, "ipc") or self.bot.ipc is None:
            return False
        self.bot.ipc.add_handler("suggestion_render", self._h_suggestion_render)
        self.bot.ipc.add_handler("suggestion_delete", self._h_suggestion_delete)
        return True

    async def cog_load(self) -> None:
        await super().cog_load()
        self._register_suggestions_ipc()

    @Cog.listener("on_ready")
    async def _suggestions_ipc_ready(self) -> None:
        self._register_suggestions_ipc()

    async def _h_suggestion_render(self, data: dict) -> dict:
        try:
            guild_id = int(data.get("guild_id") or 0)
            suggestion_id = int(data.get("suggestion_id") or 0)
        except (TypeError, ValueError):
            return {"ok": False, "reason": "bad ids"}
        guild = self.bot.get_guild(guild_id)
        if not guild:
            return {"ok": False, "reason": "guild not on cluster"}
        row = await self.bot.db.fetchrow(
            "SELECT id, user_id, suggestion, status, message_id, channel_id, staff_response, upvotes, downvotes FROM public.suggestions WHERE id = $1 AND guild_id = $2",
            suggestion_id,
            guild_id,
        )
        if not row or not row["message_id"] or not row["channel_id"]:
            return {"ok": False, "reason": "suggestion or message missing"}
        channel = guild.get_channel(int(row["channel_id"]))
        if not isinstance(channel, discord.TextChannel):
            return {"ok": False, "reason": "channel missing"}
        try:
            message = await channel.fetch_message(int(row["message_id"]))
        except discord.HTTPException:
            return {"ok": False, "reason": "message missing"}
        user = guild.get_member(int(row["user_id"]))
        if user is None:
            try:
                user = await self.bot.fetch_user(int(row["user_id"]))
            except discord.HTTPException:
                return {"ok": False, "reason": "user fetch failed"}
        embed = build_suggestion_embed(
            user,
            row["suggestion"],
            int(row["id"]),
            upvotes=int(row["upvotes"]),
            downvotes=int(row["downvotes"]),
            status=row["status"],
            staff_response=row["staff_response"],
            bot_name=self.bot.user.name,
            bot_icon=self.bot.user.display_avatar.url,
        )
        try:
            await message.edit(embed=embed)
        except discord.HTTPException as e:
            return {"ok": False, "reason": f"edit failed: {e}"}
        return {"ok": True}

    async def _h_suggestion_delete(self, data: dict) -> dict:
        try:
            guild_id = int(data.get("guild_id") or 0)
            message_id = data.get("message_id")
            channel_id = data.get("channel_id")
        except (TypeError, ValueError):
            return {"ok": False, "reason": "bad ids"}
        if not message_id or not channel_id:
            return {"ok": True, "deleted": False}
        guild = self.bot.get_guild(guild_id)
        if not guild:
            return {"ok": False, "reason": "guild not on cluster"}
        channel = guild.get_channel(int(channel_id))
        if not isinstance(channel, discord.TextChannel):
            return {"ok": True, "deleted": False}
        try:
            message = await channel.fetch_message(int(message_id))
            await message.delete()
        except discord.HTTPException:
            return {"ok": True, "deleted": False}
        return {"ok": True, "deleted": True}

    @group(
        name="suggest",
        aliases=["suggestions"],
        description="Submit a suggestion to the server.",
        brief="Add a music bot",
        invoke_without_command=True,
    )
    async def suggest(
        self,
        ctx: Context,
        *,
        suggestion: str = None,
    ) -> None:
        if suggestion is None:
            return await ctx.send_help(ctx.command)

        row = await self.bot.db.fetchrow(
            "SELECT channel_id, enabled, anonymous, create_thread FROM public.suggestion_config WHERE guild_id = $1",
            ctx.guild.id,
        )
        if not row:
            return await ctx.warn(await ctx.tr("config.suggestions.not_configured"))
        if not row["enabled"]:
            return await ctx.warn(await ctx.tr("config.suggestions.disabled"))

        is_anonymous = bool(row.get("anonymous", False))
        create_thread = bool(row.get("create_thread", True))

        channel = ctx.guild.get_channel(row["channel_id"])
        if not isinstance(channel, discord.TextChannel):
            return await ctx.warn(await ctx.tr("config.suggestions.channel_missing"))

        embed = build_suggestion_embed(
            ctx.author,
            suggestion,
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
            ctx.guild.id,
            ctx.author.id,
            suggestion,
            msg.id,
            channel.id,
            is_anonymous,
        )

        embed = build_suggestion_embed(
            ctx.author,
            suggestion,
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
                    thread_name = await ctx.tr(
                        "config.suggestions.thread_name", user=ctx.author.display_name
                    )
                thread = await msg.create_thread(name=thread_name)
                await self.bot.db.execute(
                    "UPDATE public.suggestions SET thread_id = $1 WHERE id = $2",
                    thread.id,
                    suggestion_id,
                )
            except discord.HTTPException:
                pass

        await ctx.approve(await ctx.tr("config.suggestions.submitted", channel=channel.mention))

    @suggest.command(
        name="channel",
        description="Set the channel where suggestions are posted.",
        brief="#suggestions",
    )
    @FakePerms("manage_guild")
    async def suggest_channel(
        self,
        ctx: Context,
        channel: discord.TextChannel,
    ) -> None:
        await self.bot.db.execute(
            """
            INSERT INTO public.suggestion_config (guild_id, channel_id)
            VALUES ($1, $2)
            ON CONFLICT (guild_id) DO UPDATE SET channel_id = $2
            """,
            ctx.guild.id,
            channel.id,
        )
        await ctx.approve(await ctx.tr("config.suggestions.channel_set", channel=channel.mention))

    @suggest.command(
        name="reset",
        description="Remove the suggestions configuration.",
    )
    @FakePerms("manage_guild")
    async def suggest_reset(
        self,
        ctx: Context,
    ) -> None:
        result = await self.bot.db.execute(
            "DELETE FROM public.suggestion_config WHERE guild_id = $1",
            ctx.guild.id,
        )
        if result == "DELETE 0":
            return await ctx.warn(await ctx.tr("config.suggestions.not_configured"))
        await ctx.approve(await ctx.tr("config.suggestions.config_removed"))

    @suggest.command(
        name="enable",
        description="Enable the suggestions system.",
    )
    @FakePerms("manage_guild")
    async def suggest_enable(
        self,
        ctx: Context,
    ) -> None:
        result = await self.bot.db.execute(
            "UPDATE public.suggestion_config SET enabled = TRUE WHERE guild_id = $1",
            ctx.guild.id,
        )
        if result == "UPDATE 0":
            return await ctx.warn(await ctx.tr("config.suggestions.not_configured_hint"))
        await ctx.approve(await ctx.tr("config.suggestions.enabled"))

    @suggest.command(
        name="disable",
        description="Disable the suggestions system.",
    )
    @FakePerms("manage_guild")
    async def suggest_disable(
        self,
        ctx: Context,
    ) -> None:
        result = await self.bot.db.execute(
            "UPDATE public.suggestion_config SET enabled = FALSE WHERE guild_id = $1",
            ctx.guild.id,
        )
        if result == "UPDATE 0":
            return await ctx.warn(await ctx.tr("config.suggestions.not_configured"))
        await ctx.approve(await ctx.tr("config.suggestions.toggled_off"))

    @suggest.command(
        name="anonymous",
        aliases=["anon"],
        description="Toggle anonymous suggestions.",
        brief="[on/off]",
    )
    @FakePerms("manage_guild")
    async def suggest_anonymous(
        self,
        ctx: Context,
        state: bool = None,
    ) -> None:
        row = await self.bot.db.fetchrow(
            "SELECT anonymous FROM public.suggestion_config WHERE guild_id = $1",
            ctx.guild.id,
        )
        if not row:
            return await ctx.warn(await ctx.tr("config.suggestions.not_configured_hint"))

        if state is None:
            state = not bool(row["anonymous"])

        await self.bot.db.execute(
            "UPDATE public.suggestion_config SET anonymous = $1 WHERE guild_id = $2",
            state,
            ctx.guild.id,
        )
        if state:
            await ctx.approve(await ctx.tr("config.suggestions.anonymous_enabled"))
        else:
            await ctx.approve(await ctx.tr("config.suggestions.anonymous_disabled"))

    @suggest.command(
        name="thread",
        aliases=["threads"],
        description="Toggle thread creation for suggestions.",
        brief="[on/off]",
    )
    @FakePerms("manage_guild")
    async def suggest_thread(
        self,
        ctx: Context,
        state: bool = None,
    ) -> None:
        row = await self.bot.db.fetchrow(
            "SELECT create_thread FROM public.suggestion_config WHERE guild_id = $1",
            ctx.guild.id,
        )
        if not row:
            return await ctx.warn(await ctx.tr("config.suggestions.not_configured_hint"))

        if state is None:
            try:
                state = not bool(row["create_thread"])
            except KeyError:
                state = False

        await self.bot.db.execute(
            "UPDATE public.suggestion_config SET create_thread = $1 WHERE guild_id = $2",
            state,
            ctx.guild.id,
        )
        if state:
            await ctx.approve(await ctx.tr("config.suggestions.threads_enabled"))
        else:
            await ctx.approve(await ctx.tr("config.suggestions.threads_disabled"))

    @suggest.command(
        name="approve",
        description="Approve a suggestion.",
        brief="1 Great idea!",
    )
    @FakePerms("manage_guild")
    async def suggest_approve(
        self,
        ctx: Context,
        suggestion_id: int,
        *,
        reason: str = "Approved",
    ) -> None:
        await self._update_suggestion_status(ctx, suggestion_id, "approved", reason)

    @suggest.command(
        name="deny",
        description="Deny a suggestion.",
        brief="1 Not needed",
    )
    @FakePerms("manage_guild")
    async def suggest_deny(
        self,
        ctx: Context,
        suggestion_id: int,
        *,
        reason: str = "No reason provided",
    ) -> None:
        await self._update_suggestion_status(ctx, suggestion_id, "denied", reason)

    @suggest.command(
        name="consider",
        description="Mark a suggestion as under consideration.",
        brief="1 We'll think about it",
    )
    @FakePerms("manage_guild")
    async def suggest_consider(
        self,
        ctx: Context,
        suggestion_id: int,
        *,
        reason: str = "Under consideration",
    ) -> None:
        await self._update_suggestion_status(ctx, suggestion_id, "considering", reason)

    async def _update_suggestion_status(
        self,
        ctx: Context,
        suggestion_id: int,
        status: str,
        reason: str,
    ) -> None:
        row = None
        if suggestion_id > 2147483647:
            row = await self.bot.db.fetchrow(
                "SELECT id, message_id, channel_id, user_id, suggestion, upvotes, downvotes, anonymous FROM public.suggestions WHERE message_id = $1 AND guild_id = $2",
                suggestion_id,
                ctx.guild.id,
            )
            if row:
                suggestion_id = row["id"]
        else:
            row = await self.bot.db.fetchrow(
                "SELECT message_id, channel_id, user_id, suggestion, upvotes, downvotes, anonymous FROM public.suggestions WHERE id = $1 AND guild_id = $2",
                suggestion_id,
                ctx.guild.id,
            )

        if not row:
            return await ctx.warn(await ctx.tr("config.suggestions.id_not_found", id=suggestion_id))

        await self.bot.db.execute(
            "UPDATE public.suggestions SET status = $1, staff_response = $2 WHERE id = $3",
            status,
            reason,
            suggestion_id,
        )

        channel = ctx.guild.get_channel(row["channel_id"])
        if channel:
            try:
                message = await channel.fetch_message(row["message_id"])
                user = ctx.guild.get_member(row["user_id"]) or await self.bot.fetch_user(
                    row["user_id"]
                )
                embed = build_suggestion_embed(
                    user,
                    row["suggestion"],
                    suggestion_id,
                    upvotes=row["upvotes"],
                    downvotes=row["downvotes"],
                    status=status,
                    staff_response=reason,
                    bot_name=self.bot.user.name,
                    bot_icon=self.bot.user.display_avatar.url,
                    anonymous=bool(row.get("anonymous", False)),
                )
                await message.edit(embed=embed)
            except discord.NotFound:
                pass

        await ctx.approve(
            await ctx.tr("config.suggestions.marked", id=suggestion_id, status=status)
        )
