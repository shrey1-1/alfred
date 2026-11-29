"""Server tools from slug: lockdown, jail, chat ban, channel, role, emoji,
sticker, thread and voice tools, plus their expiry loops.

Copied from slug (https://github.com/slug-discord/slug), MIT License,
Copyright (c) 2026 slug. See compat.py for how slug's framework maps onto Alfred.
"""

from discord.ext import commands

from .channel import ChannelMixin
from .chatban import ChatbanMixin
from bot.slug.compat import CompositeMetaClass, MixinMeta
from .emoji import EmojiMixin
from .jail import JailMixin
from .listeners import ListenersMixin
from .lockdown import LockdownMixin
from .members import MemberEventsMixin
from .role import RoleMixin
from .sticker import StickerMixin
from .thread import ThreadMixin
from .vc import VcMixin


class ModTools(
    ChannelMixin,
    ChatbanMixin,
    EmojiMixin,
    JailMixin,
    ListenersMixin,
    LockdownMixin,
    MemberEventsMixin,
    RoleMixin,
    StickerMixin,
    ThreadMixin,
    VcMixin,
    MixinMeta,
    commands.Cog,
    metaclass=CompositeMetaClass,
):
    """Lockdown, jail, chat ban and server management tools."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot


async def setup(bot: commands.Bot):
    await bot.add_cog(ModTools(bot))
