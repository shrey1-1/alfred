# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
"""Shared import surface for music mixin modules."""

from __future__ import annotations

import asyncio
import json
import logging
import random
import re
import time
from contextlib import suppress
from datetime import timedelta
from typing import Union
from urllib.parse import quote

import aiohttp
import discord
import fluxwave
from fluxwave import AutoPlayMode, Filters, NodeStatus, Playlist, QueueMode, Track
from discord import (
    ButtonStyle,
    Embed,
    Interaction,
    PartialEmoji,
    SelectOption,
    TextStyle,
    app_commands,
    ui,
)
from discord.ext import commands, tasks
from discord.ext.commands import (
    Cog,
    FlagConverter,
    command,
    group,
    hybrid_command,
    hybrid_group,
)
from discord.ui import Button, Modal, Select, TextInput

from bot.slug.compat import log
from bot.slug.compat import Slug
from bot.slug.compat import Context
from bot.slug.compat import Paginator
from bot.slug.compat import MixinMeta
from cogs.music.components import (
    GoToPageModal,
    LikedSongsView,
    NowPlayingView,
    QueueView,
    RemoveModal,
    UpNextModal,
)
from cogs.music.helpers import format_ms, format_track, queue_to_list, resolve_spotify
from cogs.music.models import (
    SOURCE_CHOICES,
    SOURCE_PREFIXES,
    PlayFlags,
    SlugPlayer,
)
from bot.slug.compat import COLORS, EMOJIS
