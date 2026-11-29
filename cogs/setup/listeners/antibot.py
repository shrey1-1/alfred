# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

import asyncio
from contextlib import suppress

from cogs.setup.modules._header import *

from bot.slug.compat import log


ANTIBOT_WORKER_GAP = 0.75
ANTIBOT_RATELIMIT_FALLBACK = 5.0


class AntiBotListenerMixin(MixinMeta):
    async def _antibot_ensure_loaded(self) -> None:
        if getattr(self, "_antibot_loaded", False):
            return
        try:
            channels = await self.bot.db.fetch(
                "SELECT guild_id, channel_id FROM public.antibot_channels"
            )
            wl = await self.bot.db.fetch("SELECT guild_id, bot_id FROM public.antibot_whitelist")
        except Exception:
            log.exception("[antibot] failed loading state (migration applied?)")
            return
        self._antibot_channels = {int(r["channel_id"]) for r in channels}
        whitelist: dict[int, set[int]] = {}
        for r in wl:
            whitelist.setdefault(int(r["guild_id"]), set()).add(int(r["bot_id"]))
        self._antibot_whitelist = whitelist
        self._antibot_loaded = True

    def _antibot_is_whitelisted(self, guild_id: int, bot_id: int) -> bool:
        return bot_id in getattr(self, "_antibot_whitelist", {}).get(guild_id, set())

    async def _antibot_run(self) -> None:
        await self.bot.wait_until_ready()
        await self._antibot_ensure_loaded()
        while True:
            item = await self._antibot_queue.get()
            try:
                await self._antibot_handle(item)
            except discord.HTTPException as exc:
                if exc.status == 429:
                    retry = getattr(exc, "retry_after", None) or ANTIBOT_RATELIMIT_FALLBACK
                    log.warning("[antibot] rate limited, sleeping %.1fs", retry)
                    await asyncio.sleep(retry)
            except Exception:
                log.exception("[antibot] worker item failed: %r", item)
            finally:
                self._antibot_queue.task_done()
            await asyncio.sleep(ANTIBOT_WORKER_GAP)

    async def _antibot_handle(self, item) -> None:
        kind = item[0]
        if kind == "delete":
            await item[1].delete()
        elif kind == "lock":
            channel, member = item[1], item[2]
            await channel.set_permissions(
                member,
                send_messages=False,
                send_messages_in_threads=False,
                create_public_threads=False,
                create_private_threads=False,
                add_reactions=False,
                reason="antibot: bots cannot talk here",
            )
        elif kind == "unlock":
            channel, member = item[1], item[2]
            await channel.set_permissions(
                member,
                overwrite=None,
                reason="antibot: protection removed",
            )

    def _antibot_lock_all(self, channel, *, exclude: set[int] | None = None) -> int:
        exclude = exclude or set()
        count = 0
        for member in channel.guild.members:
            if member.bot and member.id != self.bot.user.id and member.id not in exclude:
                self._antibot_queue.put_nowait(("lock", channel, member))
                count += 1
        return count

    def _antibot_unlock_all(self, channel, *, only: set[int] | None = None) -> int:
        count = 0
        for member in channel.guild.members:
            if not member.bot or member.id == self.bot.user.id:
                continue
            if only is not None and member.id not in only:
                continue
            self._antibot_queue.put_nowait(("unlock", channel, member))
            count += 1
        return count

    @Cog.listener("on_message")
    async def antibot_on_message(self, message: discord.Message) -> None:
        if message.guild is None:
            return
        if message.channel.id not in getattr(self, "_antibot_channels", set()):
            return
        author = message.author
        if not author.bot or author.id == self.bot.user.id:
            return
        if self._antibot_is_whitelisted(message.guild.id, author.id):
            return
        self._antibot_queue.put_nowait(("delete", message))

    @Cog.listener("on_member_join")
    async def antibot_on_member_join(self, member: discord.Member) -> None:
        if not member.bot or member.id == self.bot.user.id:
            return
        if not getattr(self, "_antibot_channels", None):
            return
        if self._antibot_is_whitelisted(member.guild.id, member.id):
            return
        for channel_id in self._antibot_channels:
            channel = member.guild.get_channel(channel_id)
            if channel is not None and channel.guild.id == member.guild.id:
                self._antibot_queue.put_nowait(("lock", channel, member))
