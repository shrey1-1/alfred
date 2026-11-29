# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

from cogs.setup.modules._header import *


class JoinDMListenerMixin(MixinMeta):
    @Cog.listener("on_member_join")
    async def joindm_on_member_join(
        self,
        member: discord.Member,
    ) -> None:
        try:
            await self._handle_joindm(member)
        except Exception:
            pass

    async def _handle_joindm(
        self,
        member: discord.Member,
    ) -> None:
        settings = await self.bot.db.fetchrow(
            "SELECT embed_code, is_enabled FROM public.joindm_settings WHERE guild_id = $1",
            member.guild.id,
        )
        if not settings or not settings["is_enabled"] or not settings["embed_code"]:
            return

        class _Ctx:
            def __init__(s, m):
                s.author = m
                s.guild = m.guild
                s.bot = m.guild.me._state._get_client()

        script = ActionExecutor._replace_placeholders(settings["embed_code"], _Ctx(member))
        response = EmbedParser().parse(script)
        view = response.layout_view or response.view
        content = None if (response.layout_view and not response.embeds) else response.content
        try:
            if response.embeds:
                await member.send(content=content, embeds=response.embeds, view=view)
            elif content or view:
                await member.send(content, view=view)
        except discord.Forbidden:
            pass
