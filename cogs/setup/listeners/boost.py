# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

import logging

from cogs.setup.modules._header import *
from bot.slug.parser.embeds import resolve_embed_references

log = logging.getLogger("slug.boost")


class BoostListenerMixin(MixinMeta):
    @Cog.listener("on_member_update")
    async def boost_on_member_update(
        self,
        before: discord.Member,
        after: discord.Member,
    ) -> None:
        if before.premium_since == after.premium_since:
            return
        if not after.premium_since:
            return
        try:
            await self._handle_boost_message(after)
        except Exception:
            log.exception("boost handler failed for guild %s member %s", after.guild.id, after.id)

    async def _handle_boost_message(
        self,
        member: discord.Member,
    ) -> None:
        settings = await self.bot.db.fetchrow(
            "SELECT channel_id, embed_code, is_enabled FROM public.boost_settings WHERE guild_id = $1",
            member.guild.id,
        )
        if (
            not settings
            or not settings["is_enabled"]
            or not settings["channel_id"]
            or not settings["embed_code"]
        ):
            return
        channel = member.guild.get_channel(settings["channel_id"])
        if not channel:
            return

        class _Ctx:
            def __init__(s, m, ch):
                s.author = m
                s.guild = m.guild
                s.channel = ch
                s.bot = m.guild.me._state._get_client()

        embed_code = await resolve_embed_references(
            self.bot, member.guild.id, settings["embed_code"]
        )
        script = ActionExecutor._replace_placeholders(embed_code, _Ctx(member, channel))
        response = EmbedParser().parse(script)
        view = response.layout_view or response.view
        content = None if (response.layout_view and not response.embeds) else response.content
        if response.embeds:
            await channel.send(content=content, embeds=response.embeds, view=view)
        elif content or view:
            await channel.send(content, view=view)
