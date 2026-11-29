# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

from cogs.setup.modules._header import *


class BotOnlyListenerMixin(MixinMeta):
    @Cog.listener("on_message")
    async def botonly_on_message(
        self,
        message: discord.Message,
    ) -> None:
        if not message.guild or message.author.bot:
            return
        try:
            await self._handle_botonly(message)
        except Exception:
            pass

    async def _handle_botonly(
        self,
        message: discord.Message,
    ) -> None:
        row = await self.bot.db.fetchrow(
            "SELECT 1 FROM public.botonly_channels WHERE guild_id = $1 AND channel_id = $2",
            message.guild.id,
            message.channel.id,
        )
        if not row:
            return
        member = message.guild.get_member(message.author.id)
        if member and member.guild_permissions.manage_messages:
            return
        await message.delete()
