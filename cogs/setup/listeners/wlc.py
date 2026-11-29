# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

import asyncio
import logging
import random

from cogs.setup.modules._header import *
from bot.slug.parser.embeds import resolve_embed_references

log = logging.getLogger("slug.welcome")

DEFAULT_WAVE_STICKERS = (
    749054660769218631,
    816086581509095424,
    781291131828699156,
    754108890559283200,
    751606379340365864,
    819128604311027752,
)


class WelcomeListenerMixin(MixinMeta):
    @Cog.listener("on_member_join")
    async def welcome_on_member_join(
        self,
        member: discord.Member,
    ) -> None:
        if member.pending:
            return
        try:
            await self._handle_welcome(member)
        except Exception:
            log.exception(
                "welcome handler failed for guild %s member %s", member.guild.id, member.id
            )

    @Cog.listener("on_member_update")
    async def welcome_on_onboarding_complete(
        self,
        before: discord.Member,
        after: discord.Member,
    ) -> None:
        if not (before.pending and not after.pending):
            return
        try:
            await self._handle_welcome(after)
        except Exception:
            log.exception(
                "welcome handler failed for guild %s member %s (post-onboarding)",
                after.guild.id,
                after.id,
            )

    async def _handle_welcome(
        self,
        member: discord.Member,
    ) -> None:
        rows = await self.bot.db.fetch(
            "SELECT channel_id, embed_code, default_sticker FROM public.welcome_settings WHERE guild_id = $1",
            member.guild.id,
        )
        for row in rows:
            channel = member.guild.get_channel(row["channel_id"])
            if not channel:
                continue
            if row["embed_code"]:
                await self._send_welcome(member, channel, row["embed_code"])
            elif row["default_sticker"]:
                await self._send_default_sticker(member, channel)

    async def _find_join_system_message(
        self,
        member: discord.Member,
        channel: discord.TextChannel,
    ) -> discord.Message | None:
        await asyncio.sleep(1.5)
        try:
            async for msg in channel.history(limit=10):
                if msg.type == discord.MessageType.new_member and msg.author.id == member.id:
                    return msg
        except discord.HTTPException:
            pass
        return None

    async def _send_default_sticker(
        self,
        member: discord.Member,
        channel: discord.TextChannel,
    ) -> None:
        last_key = f"wlc:last_sticker:{channel.id}"
        last_id = await self.bot.redis.get(last_key)
        last_id = int(last_id) if last_id else None
        choices = [s for s in DEFAULT_WAVE_STICKERS if s != last_id] or list(DEFAULT_WAVE_STICKERS)
        sticker_id = random.choice(choices)
        await self.bot.redis.set(last_key, sticker_id)
        try:
            sticker = await self.bot.fetch_sticker(sticker_id)
            join_msg = await self._find_join_system_message(member, channel)
            if join_msg:
                await join_msg.reply(stickers=[sticker], mention_author=False)
            else:
                await channel.send(stickers=[sticker])
        except discord.HTTPException:
            log.exception(
                "failed to send default wave sticker %s in channel %s", sticker_id, channel.id
            )

    async def _send_welcome(
        self,
        member: discord.Member,
        channel: discord.TextChannel,
        code: str,
    ) -> None:
        class _Ctx:
            def __init__(s, m, ch):
                s.author = m
                s.guild = m.guild
                s.channel = ch
                s.bot = m.guild.me._state._get_client()

        code = await resolve_embed_references(self.bot, member.guild.id, code)
        script = ActionExecutor._replace_placeholders(code, _Ctx(member, channel))
        response = EmbedParser().parse(script)
        view = response.layout_view or response.view
        content = None if (response.layout_view and not response.embeds) else response.content
        if response.embeds:
            await channel.send(content=content, embeds=response.embeds, view=view)
        elif content or view:
            await channel.send(content, view=view)
