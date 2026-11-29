# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

import discord
from discord.ext.commands import Cog

from bot.slug.compat import MixinMeta


def _emoji_str(emoji: discord.PartialEmoji | str) -> str:
    return str(emoji)


class StarboardListenersMixin(MixinMeta):
    @Cog.listener("on_raw_reaction_add")
    async def _star_reaction_add(
        self,
        payload: discord.RawReactionActionEvent,
    ) -> None:
        if not payload.guild_id or not payload.member or payload.member.bot:
            return
        emoji = _emoji_str(payload.emoji)
        if not await self.bot.db.fetchval(
            "SELECT 1 FROM public.starboards WHERE guild_id = $1 AND $2 = ANY(emojis) AND enabled = TRUE",
            payload.guild_id,
            emoji,
        ):
            return
        key = (payload.guild_id, emoji)
        entry = (payload.message_id, payload.channel_id)
        if entry not in self._star_queue[key]:
            self._star_queue[key].append(entry)

    @Cog.listener("on_raw_reaction_remove")
    async def _star_reaction_remove(
        self,
        payload: discord.RawReactionActionEvent,
    ) -> None:
        if not payload.guild_id:
            return
        emoji = _emoji_str(payload.emoji)
        if not await self.bot.db.fetchval(
            "SELECT 1 FROM public.starboards WHERE guild_id = $1 AND $2 = ANY(emojis) AND enabled = TRUE",
            payload.guild_id,
            emoji,
        ):
            return
        key = (payload.guild_id, emoji)
        entry = (payload.message_id, payload.channel_id)
        if entry not in self._star_queue[key]:
            self._star_queue[key].append(entry)

    @Cog.listener("on_raw_message_delete")
    async def _star_message_delete(
        self,
        payload: discord.RawMessageDeleteEvent,
    ) -> None:
        if not payload.guild_id:
            return
        rows = await self.bot.db.fetch(
            "SELECT emoji, board_message_id, board_id FROM public.starboard_entries WHERE guild_id = $1 AND message_id = $2",
            payload.guild_id,
            payload.message_id,
        )
        for row in rows:
            if not row["board_message_id"]:
                continue
            board_row = None
            if row.get("board_id"):
                board_row = await self.bot.db.fetchrow(
                    "SELECT channel_id FROM public.starboards WHERE id = $1",
                    int(row["board_id"]),
                )
            if not board_row:
                continue
            guild = self.bot.get_guild(payload.guild_id)
            if not guild:
                continue
            channel = guild.get_channel(board_row["channel_id"])
            if isinstance(channel, discord.TextChannel):
                try:
                    bm = await channel.fetch_message(row["board_message_id"])
                    await bm.delete()
                except discord.HTTPException:
                    pass
        await self.bot.db.execute(
            "DELETE FROM public.starboard_entries WHERE guild_id = $1 AND message_id = $2",
            payload.guild_id,
            payload.message_id,
        )
