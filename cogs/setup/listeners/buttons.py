# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

import discord
from discord.ext.commands import Cog

from bot.slug.compat import MixinMeta
from cogs.setup.modules.buttonrole.views import build_message_view


class ButtonViewsMixin(MixinMeta):
    @Cog.listener()
    async def on_ready(self) -> None:
        await self._reload_button_views()

    async def _reload_button_views(self) -> None:
        rows = await self.bot.db.fetch(
            """
            SELECT DISTINCT guild_id, channel_id, message_id FROM (
                SELECT guild_id, channel_id, message_id FROM public.button_roles
                UNION
                SELECT guild_id, channel_id, message_id FROM public.button_messages
            ) t
            """
        )
        for row in rows:
            channel = self.bot.get_channel(row["channel_id"])
            if not channel:
                continue

            view = await build_message_view(
                self.bot,
                row["guild_id"],
                row["channel_id"],
                row["message_id"],
            )
            self.bot.add_view(view)
