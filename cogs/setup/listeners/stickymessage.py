# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

from cogs.setup.modules._header import *


class StickymessageListenerMixin(MixinMeta):
    @Cog.listener("on_message")
    async def stickymessage_on_message(
        self,
        message: discord.Message,
    ) -> None:
        if not message.guild or message.author.bot:
            return
        try:
            await self._handle_stickymessage(message)
        except Exception:
            pass

    async def _handle_stickymessage(
        self,
        message: discord.Message,
    ) -> None:
        row = await self.bot.db.fetchrow(
            "SELECT message, last_message_id FROM public.stickymessage WHERE guild_id = $1 AND channel_id = $2",
            message.guild.id,
            message.channel.id,
        )
        if not row:
            return
        if row["last_message_id"]:
            try:
                old = await message.channel.fetch_message(row["last_message_id"])
                await old.delete()
            except Exception:
                pass
        sent = await message.channel.send(row["message"])
        await self.bot.db.execute(
            "UPDATE public.stickymessage SET last_message_id = $1 WHERE guild_id = $2 AND channel_id = $3",
            sent.id,
            message.guild.id,
            message.channel.id,
        )
