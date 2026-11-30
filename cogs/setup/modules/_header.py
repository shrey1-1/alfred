# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
"""Internal: shared import block for cfg mixin modules.

Mixins use ``from cogs.setup.modules._header import *`` to pull in the
full import surface used across the original ``config.py``. Keeps per-module
files focused on behaviour instead of bookkeeping.
"""

from __future__ import annotations

import asyncio
import re
from datetime import datetime, timezone
from typing import Optional, Union, Any

import discord
from discord import Interaction, app_commands, Message
from discord.ext import commands
from discord.ext.commands import (
    BucketType,
    Cog,
    FlagConverter,
    command,
    cooldown,
    group,
    hybrid_group,
)

from bot.slug.compat import Duration, resolve_target
from bot.slug.compat import Slug
from bot.slug.compat import Context
from bot.slug.compat import Paginator
from bot.slug.compat import (
    FAKE_PERMISSIONS_LIST,
    MixinMeta,
    FakePerms,
    has_perks,
    require_leveling,
)
from cogs.setup.tickets.checks import in_ticket, ticket_support, ticket_participant
from bot.slug.compat import colors, get_color
from bot.slug.compat import get_user_tier, get_guild_tier, TIER_PREMIUM
from cogs.setup.giveaway_feature import GiveawayView, start_giveaway_loop
from cogs.setup.leveling import LevelData, required_xp
from cogs.setup.tickets.utils import (
    close_ticket,
    create_ticket,
    create_transcript,
    delete_ticket,
    get_ticket,
    get_ticket_config,
    inactivity_check_loop,
    is_ticket_channel,
    is_ticket_support,
    log_ticket_member_change,
    reopen_ticket,
    update_ticket_priority,
)
from cogs.setup.tickets.views import (
    TicketClosedView,
    TicketControlView,
    TicketOpenView,
    TicketPanelView,
    _CloseRequestView,
)
from bot.slug.parser.parser import EmbedParser
from bot.slug.parser.TagScript.executor import ActionExecutor
from bot.slug.parser.TagScript.script import Script
from bot.slug.compat import COLORS, EMOJIS

from cogs.setup.modules._shared import (
    choice,
    color_autocomplete,
    emoji_types,
    language_choices,
)

__all__ = [
    "asyncio",
    "re",
    "datetime",
    "timezone",
    "Optional",
    "Union",
    "discord",
    "Interaction",
    "app_commands",
    "Message",
    "commands",
    "BucketType",
    "Cog",
    "FlagConverter",
    "command",
    "cooldown",
    "group",
    "hybrid_group",
    "Duration",
    "resolve_target",
    "Slug",
    "Context",
    "Paginator",
    "FAKE_PERMISSIONS_LIST",
    "MixinMeta",
    "FakePerms",
    "has_perks",
    "require_leveling",
    "in_ticket",
    "ticket_support",
    "ticket_participant",
    "colors",
    "get_color",
    "get_user_tier",
    "get_guild_tier",
    "TIER_PREMIUM",
    "GiveawayView",
    "start_giveaway_loop",
    "LevelData",
    "required_xp",
    "close_ticket",
    "create_ticket",
    "create_transcript",
    "delete_ticket",
    "get_ticket",
    "get_ticket_config",
    "inactivity_check_loop",
    "is_ticket_channel",
    "is_ticket_support",
    "log_ticket_member_change",
    "reopen_ticket",
    "update_ticket_priority",
    "TicketClosedView",
    "TicketControlView",
    "TicketOpenView",
    "TicketPanelView",
    "_CloseRequestView",
    "EmbedParser",
    "ActionExecutor",
    "Script",
    "COLORS",
    "EMOJIS",
    "choice",
    "color_autocomplete",
    "emoji_types",
    "language_choices",
]
