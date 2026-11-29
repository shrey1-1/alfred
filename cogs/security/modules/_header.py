# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
"""Shared import surface for security mixin modules."""

from __future__ import annotations

from contextlib import suppress
from typing import (
    Annotated,
    Literal,
    Optional,
    Union,
)

import discord
from asyncpg import UniqueViolationError
from discord import (
    AuditLogAction,
    Color,
    Embed,
    Guild,
    HTTPException,
    Member,
    NotFound,
    Object,
    Role,
    TextChannel,
    User,
)
from discord.ext.commands import (
    BadArgument,
    BucketType,
    Cog,
    CommandError,
    Range,
    check,
    command,
    cooldown,
    group,
)
from discord.utils import format_dt, utcnow

from bot.slug.compat import log
from bot.slug.compat import (
    ActionableMember,
    ExactMember,
    ExactUser,
    SafeRole,
    ValidRole,
)
from bot.slug.compat import Slug
from bot.slug.compat import Context
from bot.slug.compat import Paginator
from bot.slug.compat import (
    CompositeMetaClass,
    MixinMeta,
    human_join,
    is_dangerous,
    FakePerms as fakePerms,
)
from bot.slug.compat import COLORS, EMOJIS
