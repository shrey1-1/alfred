# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

import time

from cogs.setup.modules._header import *
from bot.slug.parser.embeds import resolve_embed_references
from bot.slug.compat import log


_GOODBYE_CACHE_TTL = 30.0
_goodbye_settings_cache: dict[int, tuple[float, dict | None]] = {}


def invalidate_goodbye_cache(guild_id: int) -> None:
    _goodbye_settings_cache.pop(guild_id, None)


class GoodbyeListenerMixin(MixinMeta):
    @Cog.listener("on_member_remove")
    async def goodbye_on_member_remove(
        self,
        member: discord.Member,
    ) -> None:
        try:
            await self._handle_goodbye(member)
        except Exception as e:
            log.exception(f"Error executing goodbye message for {member.id}", exc_info=e)

    async def _goodbye_get_settings(self, guild_id: int):
        entry = _goodbye_settings_cache.get(guild_id)
        if entry and time.monotonic() < entry[0]:
            return entry[1]
        row = await self.bot.db.fetchrow(
            "SELECT channel_id, embed_code, is_enabled FROM public.goodbye_settings WHERE guild_id = $1",
            guild_id,
        )
        data = dict(row) if row else None
        _goodbye_settings_cache[guild_id] = (time.monotonic() + _GOODBYE_CACHE_TTL, data)
        return data

    async def _handle_goodbye(
        self,
        member: discord.Member,
    ) -> None:
        settings = await self._goodbye_get_settings(member.guild.id)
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
            def __init__(s, m):
                s.author = m
                s.guild = m.guild
                s.channel = None
                s.bot = m.guild.me._state._get_client()

        embed_code = await resolve_embed_references(
            self.bot, member.guild.id, settings["embed_code"]
        )
        script = ActionExecutor._replace_placeholders(embed_code, _Ctx(member))
        response = EmbedParser().parse(script)
        view = response.layout_view or response.view
        content = None if (response.layout_view and not response.embeds) else response.content
        if response.embeds:
            await channel.send(content=content, embeds=response.embeds, view=view)
        elif content or view:
            await channel.send(content, view=view)
