# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

from typing import TYPE_CHECKING

import fluxwave
from discord.ext.commands import Cog

from bot.slug.compat import CompositeMetaClass, MixinMeta
from cogs.music.lavalink import LavalinkManager
from cogs.music.modules.base import BaseMusicMixin
from cogs.music.modules.collections import CollectionsMixin
from cogs.music.modules.controls import ControlsMixin
from cogs.music.modules.filters import FiltersMixin
from cogs.music.modules.ipc_bridge import MusicIpcMixin
from cogs.music.modules.lava import LavaMixin
from cogs.music.modules.listeners import ListenersMixin
from cogs.music.modules.panel import PanelMixin
from cogs.music.modules.play import PlayMixin

if TYPE_CHECKING:
    from bot.slug.compat import Slug


class Music(
    BaseMusicMixin,
    PlayMixin,
    FiltersMixin,
    ControlsMixin,
    CollectionsMixin,
    PanelMixin,
    ListenersMixin,
    LavaMixin,
    MusicIpcMixin,
    MixinMeta,
    Cog,
    metaclass=CompositeMetaClass,
):
    """Play music in voice channels."""

    def __init__(self, bot: "Slug") -> None:
        self.bot = bot
        self.store = fluxwave.FileStore("var/music_state")  # /app/var: a volume in compose

    # Alfred: slug's bot started the Lavalink connection itself; here the cog owns it.
    async def cog_load(self) -> None:
        self.bot.lavalink = LavalinkManager(self.bot)
        await self.bot.lavalink.start()
        await super().cog_load()

    async def cog_unload(self) -> None:
        await super().cog_unload()
        await self.bot.lavalink.stop()
