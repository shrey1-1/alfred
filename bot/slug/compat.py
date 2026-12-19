"""Names slug's moderation modules import, mapped onto Alfred.

Most of this file is copied from slug (https://github.com/slug-discord/slug),
MIT License, Copyright (c) 2026 slug. Alfred-specific glue is marked "Alfred:".
"""

# ruff: noqa: E501, F401, F811, UP007, UP035, UP045, B904, B006, B008, E731
from __future__ import annotations

import asyncio
import io
import json
import logging
import os
import re
import types
import unicodedata
from collections.abc import Callable, Sequence
from contextlib import suppress
from datetime import timedelta
from io import BytesIO
from mimetypes import guess_type
from pathlib import Path
from time import perf_counter
from typing import Annotated, Any, Dict, List, Literal, Optional, Tuple, Union, cast
from urllib.parse import urlparse

import discord
from asyncpg import UniqueViolationError
from discord import (
    Asset,
    AuditLogAction,
    ButtonStyle,
    Color,
    Embed,
    Emoji,
    File,
    Forbidden,
    Guild,
    GuildSticker,
    HTTPException,
    Interaction,
    Member,
    Message,
    NotFound,
    Object,
    PartialEmoji,
    RateLimited,
    Role,
    StageChannel,
    TextChannel,
    TextStyle,
    Thread,
    User,
    VoiceChannel,
    app_commands,
)
from discord.abc import GuildChannel
from discord.ext import commands, tasks
from discord.ext.commands import (
    BadArgument,
    BucketType,
    Cog,
    CommandError,
    Converter,
    FlagConverter,
    Greedy,
    MaxConcurrency,
    MemberConverter,
    Range,
    RoleConverter,
    RoleNotFound,
    check,
    command,
    cooldown,
    flag,
    group,
    hybrid_command,
    hybrid_group,
    max_concurrency,
    parameter,
)
from discord.ui import Button, Modal, TextInput, View, button
from discord.utils import MISSING, find, format_dt, get, utcnow
from yarl import URL

from bot.checks import check_hierarchy
from bot.context import Context
from bot.context import tr as _tr
from bot.errors import UserError
from bot.utils import human_duration

log = logging.getLogger("alfred.modtools")
Slug = Any  # slug type hints


# --- Alfred: stand-ins for slug's settings, i18n and framework ------------


class COLORS:
    NEUTRAL = discord.Color(0x2B2D31)
    APPROVE = discord.Color.green()
    WARN = discord.Color.gold()
    ERROR = discord.Color.red()
    DENY = discord.Color.red()
    SPOTIFY = discord.Color(0x1DB954)  # music cards
    VOICEMASTER = discord.Color(0x81A3A8)  # slug's value


class EMOJIS:
    class AUDIO:  # slug's were its own custom emoji; standard ones stand in
        PREVIOUS = "⏮️"
        SKIP = "⏭️"
        PAUSE = "⏸️"
        RESUME = "▶️"
        REPEAT = "🔁"
        QUEUE = "📜"

    class SPOTIFY:  # slug's own values (standard emoji already)
        ICON = "🎵"
        FAVORITE = "❤️"

    class INTERFACE:  # VoiceMaster buttons; slug left these None and fell back to these
        LOCK = "🔒"
        UNLOCK = "🔓"
        GHOST = "👻"
        REVEAL = "👁️"
        CLAIM = "🎙️"
        KICK = "🔨"
        ACTIVITY = "🎮"
        INFO = "ℹ️"
        INCREASE = "➕"
        DECREASE = "➖"
        REGION = "🌐"
        LINK = "🔗"
        WAITINGROOM = "🛋️"
        BITRATE = "📶"
        LOGS = "📋"
        LIMIT = "👥"
        INVITE = "📨"
        TRANSFER = "🔁"

    class PAGINATOR:
        LEFT = "⬅️"
        RIGHT = "➡️"
        FILTER = "🔢"  # jump to a page (slug's full paginator)
        DENY = "✖️"  # close

    class CONTEXT:
        APPROVE = "✅"
        DENY = "❌"
        WARN = "⚠️"
        NEUTRAL = "ℹ️"
        ARROW = "→"
        PLUS = "➕"
        TRASH = "🗑️"
        WEBSITE = "🌐"
        COOLDOWN = "⏱️"
        HOURGLASS = "⌛"
        LOADING = "⏳"
        PING = "📶"

    class SYSTEM:
        LOADING = "⏳"

    class PROGRESS:  # economy progress bars: left end, filled, empty, right end
        one = ""
        two = "▰"
        three = "▱"
        four = ""

    class ECONOMY:  # slug used its own custom emoji; standard ones stand in
        WALLET = "👛"
        BANK = "🏦"
        CASH = "💵"
        MONEY = "💰"
        CC = "💳"
        DAILY = "📅"
        SALARY = "💼"
        WORK = "🛠️"
        BEG = "🙏"
        CRIME = "🦹"
        ROB = "🥷"
        PICKPOCKET = "🫳"
        PATROL = "🚓"
        SHIELD = "🛡️"
        SEARCH = "🔍"
        EXPLORE = "🧭"
        ADVENTURE = "🗺️"
        SCAVENGE = "🗑️"
        FORAGE = "🍄"
        HARVEST = "🌾"
        CHOP = "🪓"
        MINE = "⛏️"
        DIG = "🕳️"
        FISH = "🎣"
        HUNT = "🏹"
        CRAFT = "🔨"
        LAB = "🧪"
        TREASURE = "🪙"
        LOOT = "🎁"
        GIFT = "🎀"
        SHOP = "🛒"
        BUSINESS = "🏢"
        INVESTMENT = "📈"
        SHARE = "📊"
        LEVEL_UP = "⬆️"
        VOTE = "🗳️"
        GAMBLING_COIN = "🪙"
        GAMBLING_DICE = "🎲"
        GAMBLING_CHIPS = "🎰"
        GAMBLING_GEM = "💎"
        GAMBLING_BOMB = "💣"
        GAMBLING_MINES = "💣"
        GAMBLING_EXPLODE = "💥"
        GAMBLING_UP = "🔼"
        GAMBLING_DOWN = "🔽"
        GAMBLING_TREND = "📉"
        GAMBLING_CHART = "📊"
        GAMBLING_ROULETTERED = "🔴"
        GAMBLING_ROULETTEBLACK = "⚫"
        GAMBLING_ROULETTEGREEN = "🟢"


async def tr(key: str, locale: str | None = None, **kwargs) -> str:
    return _tr(key, **kwargs)


async def resolve_locale(*_args, **_kwargs) -> str:
    return "en"


class CompositeMetaClass(type(commands.Cog)):
    pass


class MixinMeta(commands.Cog, metaclass=CompositeMetaClass):
    bot: Any


class MissingFakePermission(commands.CheckFailure):
    pass


def FakePerms(permission: str):
    """slug grants permissions through roles; Alfred uses Discord's own."""
    return commands.has_permissions(**{permission: True})


class HierarchyError(UserError):
    pass


class ActionableMember(MemberConverter):
    def __init__(self, *, allow_author: bool = False) -> None:
        self.allow_author = allow_author
        super().__init__()

    async def check(self, ctx, member):
        if not (self.allow_author and member.id == ctx.author.id):
            check_hierarchy(ctx, member)
        return member

    async def convert(self, ctx, argument: str):
        return await self.check(ctx, await super().convert(ctx, argument))


class ActionableUser(commands.UserConverter):
    async def convert(self, ctx, argument: str):
        try:
            member = await MemberConverter().convert(ctx, argument)
        except commands.MemberNotFound:
            return await super().convert(ctx, argument)
        check_hierarchy(ctx, member)
        return member


MEDIA_URL_PATTERN = re.compile(r"https?://\S+", re.IGNORECASE)


def human_timedelta(td, **_kwargs) -> str:
    if not isinstance(td, timedelta):
        td = td - utcnow()
    return human_duration(abs(td))


def format_timespan(seconds) -> str:
    return human_duration(timedelta(seconds=float(seconds)))


precisedelta = human_timedelta


async def quietly_delete(message) -> None:
    if message:
        with suppress(discord.HTTPException):
            await message.delete()


def url_to_mime(url: str) -> tuple[Optional[str], str]:
    suffix = Path(urlparse(url).path).suffix
    return guess_type("x" + suffix)[0], suffix


async def convert_image(buffer: bytes, format: str, *_a, **_k) -> bytes:
    """Convert to `format` (slug converts webp/jpg/... to png before uploading).
    Alfred uses Pillow, so raster images work; SVG is refused."""

    def run() -> bytes:
        from PIL import Image, UnidentifiedImageError

        try:
            with Image.open(io.BytesIO(buffer)) as img:
                img.seek(0)
                out = io.BytesIO()
                img.convert("RGBA").save(out, format=format.upper())
                return out.getvalue()
        except (UnidentifiedImageError, OSError) as e:
            raise UserError(
                "That file isn't an image I can convert (PNG, JPG, GIF or WebP)."
            ) from e

    return await asyncio.to_thread(run)


async def enlarge_emoji(buffer: bytes, format: str):
    return buffer, format


def restore_key(guild, member) -> str:
    return f"roles:{guild.id}:{member.id}"


class _NoRedis:
    """Alfred: no Redis. Role restore after rejoin is not kept."""

    async def getdel(self, key):
        return None

    async def get(self, key):
        return None

    async def set(self, *a, **k):
        return None

    async def delete(self, *a):
        return None


NO_REDIS = _NoRedis()


async def log_case(bot, guild_id, moderator_id, target_id, action, reason, duration=None):
    """Record through Alfred's case system so it reaches the mod log."""
    cog = bot.get_cog("Moderation")
    guild = bot.get_guild(guild_id)
    if cog is None or guild is None:
        return None
    if duration:
        reason = f"{reason} ({duration})"
    return await cog.log(guild, action, target_id, moderator_id, reason)


async def get_invoke(bot, guild_id, command):
    return None  # Alfred: no custom action messages yet


def make_script(template: str, member, extras: dict):
    """slug's custom message templates ({user.mention} etc.)."""
    from bot.slug.parser.TagScript.script import Script

    # Values such as a moderator's reason are text, never template syntax.
    safe = {
        k: str(v).replace("{", chr(0x2774)).replace("}", chr(0x2775)) for k, v in extras.items()
    }
    return Script(template, [(member, "target")], extras=safe)


async def get_command_config(*_a, **_k):
    return None


def resolve_reason(reason, cfg=None):
    return reason


async def send_dm(ctx, member, cfg, extras, fallback_text=None):
    if fallback_text:
        with suppress(discord.HTTPException):
            await member.send(fallback_text)


async def send_response(ctx, member, cfg, extras, fallback_text=None):
    return await ctx.approve(fallback_text) if fallback_text else None


async def cleanup(ctx, cfg):
    return None


class ModConfigGate:
    """slug's per-command config (confirmations, protected targets). Off in Alfred."""

    cfg = None

    @classmethod
    async def for_command(cls, bot, ctx, name):
        return cls()

    async def check_target(self, ctx, member) -> bool:
        return False

    async def check_confirm(self, ctx, *args, **kwargs) -> bool:
        return False


class Paginator:
    def __init__(self, ctx, entries, per_page: int = 10, counter: bool = True, **_kwargs):
        self.ctx = ctx
        if entries and not isinstance(entries[0], discord.Embed):
            entries = chunk_embeds([str(e) for e in entries], "", per_page)
        self.pages = list(entries) or [discord.Embed(description="—")]
        self.index = 0

    async def start(self):
        if len(self.pages) == 1:
            return await self.ctx.send(embed=self.pages[0])
        view = _PageView(self)
        return await self.ctx.send(embed=self.pages[0], view=view)


class _PageView(discord.ui.View):
    def __init__(self, paginator: Paginator):
        super().__init__(timeout=180)
        self.p = paginator

    async def interaction_check(self, interaction) -> bool:
        return interaction.user.id == self.p.ctx.author.id

    async def _go(self, interaction, step: int):
        self.p.index = (self.p.index + step) % len(self.p.pages)
        await interaction.response.edit_message(embed=self.p.pages[self.p.index])

    @discord.ui.button(label="◀", style=discord.ButtonStyle.grey)
    async def prev(self, interaction, _):
        await self._go(interaction, -1)

    @discord.ui.button(label="▶", style=discord.ButtonStyle.grey)
    async def next(self, interaction, _):
        await self._go(interaction, 1)


_MASS_ROLE_CONCURRENCY = 5


# --- copied from slug -----------------------------------------------------

_DANGEROUS_PERMISSIONS = frozenset(
    {
        "administrator",
        "kick_members",
        "ban_members",
        "manage_guild",
        "manage_roles",
        "manage_channels",
        "manage_expressions",
        "manage_webhooks",
        "manage_nicknames",
        "mention_everyone",
    }
)


class RoleAssignmentError(BadArgument):
    pass


class ValidRole(Converter):
    def __init__(
        self,
        *,
        check_dangerous: bool = True,
    ) -> None:
        self.check_dangerous = check_dangerous

    async def convert(self, ctx: Context, argument: str) -> discord.Role:
        try:
            role = await RoleConverter().convert(ctx, argument)
        except BadArgument:
            argument_lower = argument.lower()
            role = (
                discord.utils.get(ctx.guild.roles, name=argument)
                or find(
                    lambda r: r.name.lower() == argument_lower,
                    ctx.guild.roles,
                )
                or find(
                    lambda r: r.name.lower().startswith(argument_lower),
                    ctx.guild.roles,
                )
                or find(
                    lambda r: argument_lower in r.name.lower(),
                    ctx.guild.roles,
                )
            )

        if role is None:
            raise RoleAssignmentError(f"No role called **{argument}** found!")

        if ctx.author.id == ctx.guild.owner_id:
            return role

        extra_owner = await ctx.bot.db.fetchval(
            "SELECT user_id FROM public.extra_owners WHERE guild_id = $1",
            ctx.guild.id,
        )
        if extra_owner and ctx.author.id == extra_owner:
            return role

        if role.permissions.administrator:
            raise RoleAssignmentError(
                f"{role.mention} has the Administrator permission and cannot be assigned!"
            )

        if self.check_dangerous:
            dangerous = sorted(
                permission
                for permission, value in role.permissions
                if value and permission in _DANGEROUS_PERMISSIONS
            )
            if dangerous:
                raise RoleAssignmentError(
                    f"{role.mention} has dangerous permissions"
                    f" ({', '.join(f'`{name}`' for name in dangerous)})"
                    " and cannot be assigned!"
                )

        if role.position >= ctx.guild.me.top_role.position:
            raise RoleAssignmentError(f"{role.mention} is higher than my highest role!")

        if role.position >= ctx.author.top_role.position:
            raise RoleAssignmentError(f"{role.mention} is higher than your highest role!")

        return role


class SearchableRole(RoleConverter):
    async def convert(self, ctx: Context, argument: str) -> Role:
        with suppress(CommandError, BadArgument):
            return await super().convert(ctx, argument)

        with suppress(ValueError):
            role = ctx.guild.get_role(int(argument))
            if role:
                return role

        argument_lower = argument.lower()
        role = find(
            lambda r: r.name.lower() == argument_lower or argument_lower in r.name.lower(),
            ctx.guild.roles,
        )
        if not role:
            raise RoleNotFound(argument)
        return role


class SafeRole(SearchableRole):
    def __init__(
        self,
        *,
        check_dangerous: bool = True,  # Alfred: default on
        check_integrated: bool = True,
        check_administrator: bool = True,
        allow_default: bool = False,
    ) -> None:
        self.check_dangerous = check_dangerous
        self.check_integrated = check_integrated
        self.check_administrator = check_administrator
        self.allow_default = allow_default
        super().__init__()

    @staticmethod
    def _is_dangerous(role: Role) -> bool:
        return any(
            value and permission in _DANGEROUS_PERMISSIONS for permission, value in role.permissions
        )

    async def _validate(
        self,
        ctx: Context,
        role: Role,
    ) -> None:
        if ctx.author.id in ctx.bot.owner_ids:
            return

        extra_owner = await ctx.bot.db.fetchval(
            "SELECT user_id FROM public.extra_owners WHERE guild_id = $1",
            ctx.guild.id,
        )
        if extra_owner and ctx.author.id == extra_owner:
            return

        if (
            self.check_administrator
            and role.permissions.administrator
            and ctx.author.id != ctx.guild.owner_id
        ):
            raise RoleAssignmentError(
                f"{role.mention} has the Administrator permission and cannot be assigned!"
            )

        if self.check_dangerous and self._is_dangerous(role):
            raise RoleAssignmentError(f"{role.mention} is a dangerous role and cannot be assigned!")

        if self.check_integrated and role.managed:
            raise RoleAssignmentError(
                f"{role.mention} is an integrated role and cannot be assigned!"
            )

        if not self.allow_default and role.is_default():
            raise RoleAssignmentError(f"{role.mention} is the default role and cannot be assigned!")

        if role >= ctx.guild.me.top_role and ctx.bot.user.id != ctx.guild.owner_id:
            raise RoleAssignmentError(f"{role.mention} is higher than my highest role!")

        if role >= ctx.author.top_role and ctx.author.id != ctx.guild.owner_id:
            raise RoleAssignmentError(f"{role.mention} is higher than your highest role!")

    async def convert(
        self,
        ctx: Context,
        argument: str,
    ) -> Role:
        role = await super().convert(ctx, argument)
        await self._validate(ctx, role)
        return role

    async def check(
        self,
        ctx: Context,
        role: Role,
    ) -> Role:
        await self._validate(ctx, role)
        return role


class PartialAttachment:
    url: str
    buffer: bytes
    filename: str
    content_type: Optional[str]

    def __init__(
        self,
        url: URL | Asset | str,
        buffer: bytes,
        filename: Optional[str] = None,
        content_type: Optional[str] = None,
    ):
        self.url = str(url)
        self.buffer = buffer
        self.extension = content_type.split("/")[-1] if content_type else "bin"
        self.filename = filename or f"unknown.{self.extension}"
        self.content_type = content_type

    def __str__(self) -> str:
        return self.filename

    def is_image(self) -> bool:
        return self.content_type.startswith("image") if self.content_type else False

    def is_video(self) -> bool:
        return self.content_type.startswith("video") if self.content_type else False

    def is_audio(self) -> bool:
        return self.content_type.startswith("audio") if self.content_type else False

    def is_gif(self) -> bool:
        return self.content_type == "image/gif" if self.content_type else False

    def is_archive(self) -> bool:
        return self.content_type.startswith("application") if self.content_type else False

    @staticmethod
    async def read(ctx: Context, url: URL | str) -> tuple[bytes, str]:
        async with ctx.bot.session.get(url) as resp:
            if resp.content_length and resp.content_length > 50 * 1024 * 1024:
                raise CommandError("Attachment exceeds the decompression limit!")
            if resp.status == 200:
                return await resp.read(), resp.content_type
            if resp.status == 404:
                raise NotFound(resp, "asset not found")
            if resp.status == 403:
                raise Forbidden(resp, "cannot retrieve asset")
            raise HTTPException(resp, "failed to get asset")

    @classmethod
    def _extract_url(cls, message: Message) -> Optional[str]:
        if message.attachments:
            return message.attachments[0].url
        if message.stickers:
            return message.stickers[0].url
        if message.embeds:
            if message.embeds[0].image:
                return message.embeds[0].image.url
            if message.embeds[0].thumbnail:
                return message.embeds[0].thumbnail.url
        return None

    @classmethod
    async def convert(cls, ctx: Context, argument: str) -> PartialAttachment:
        try:
            member = await MemberConverter().convert(ctx, argument)
        except CommandError:
            pass
        else:
            buffer, content_type = await cls.read(ctx, member.display_avatar.url)
            return cls(member.display_avatar, buffer, None, content_type)

        if not MEDIA_URL_PATTERN.match(argument):
            raise BadArgument("The provided **URL** couldn't be validated!")

        buffer, content_type = await cls.read(ctx, argument)
        return cls(argument, buffer, None, content_type)

    @classmethod
    async def fallback(cls, ctx: Context) -> PartialAttachment:
        attachment_url: Optional[str] = None

        if ctx.replied_message:
            attachment_url = cls._extract_url(ctx.replied_message)
        else:
            async for message in ctx.channel.history():
                attachment_url = cls._extract_url(message)
                if attachment_url:
                    break

        if not attachment_url:
            raise BadArgument("You must provide an attachment!")

        buffer, content_type = await cls.read(ctx, attachment_url)
        return cls(
            attachment_url,
            buffer,
            f"{ctx.author.id}.{attachment_url.split('.')[-1].split('?')[0]}",
            content_type,
        )

    @staticmethod
    async def dominant(url: str, session=None, quality: int = 5) -> Optional[int]:
        try:
            from colorthief import ColorThief

            close_after = False
            if session is None:
                import aiohttp

                from bot.net import public_session

                session = public_session()
                close_after = True

            try:
                async with session.get(url, timeout=10) as resp:
                    if resp.status != 200:
                        return None
                    data = await resp.read()
            finally:
                if close_after:
                    await session.close()

            r, g, b = ColorThief(io.BytesIO(data)).get_color(quality=quality)
            return (r << 16) | (g << 8) | b
        except Exception:
            return None


DURATION_PATTERN = r"\s?".join(
    [
        r"((?P<years>\d+?)\s?(years?|y))?",
        r"((?P<months>\d+?)\s?(months?|mo))?",
        r"((?P<weeks>\d+?)\s?(weeks?|w))?",
        r"((?P<days>\d+?)\s?(days?|d))?",
        r"((?P<hours>\d+?)\s?(hours?|hrs|hr?))?",
        r"((?P<minutes>\d+?)\s?(minutes?|mins?|m(?!o)))?",
        r"((?P<seconds>\d+?)\s?(seconds?|secs?|s))?",
    ]
)


class Duration(Converter[timedelta]):
    def __init__(
        self,
        min: Optional[timedelta] = None,
        max: Optional[timedelta] = None,
        units: Optional[list[str]] = None,
        backtrack: bool = False,
    ):
        self.min = min
        self.max = max
        self.units = units or ["weeks", "days", "hours", "minutes", "seconds"]
        self.backtrack = backtrack

    async def convert(self, ctx: Context, argument: str) -> timedelta:
        matches = re.fullmatch(DURATION_PATTERN, argument, re.IGNORECASE)
        if not matches:
            if self.backtrack:
                ctx.view.undo()
                param = getattr(ctx, "current_parameter", None)
                if param is None or param.required:
                    return None
                return await param.get_default(ctx)
            raise BadArgument("The duration provided didn't pass validation!")

        units: dict[str, int] = {
            unit: int(amount) for unit, amount in matches.groupdict().items() if amount
        }

        for unit in units:
            if unit not in self.units:
                raise BadArgument(f"The unit `{unit}` is not valid for this command!")

        try:
            duration = timedelta(**units)
        except OverflowError as exc:
            raise BadArgument("The duration provided is too long!") from exc

        if self.min and duration < self.min:
            raise BadArgument("The duration provided is too short!")
        if self.max and duration > self.max:
            raise BadArgument("The duration provided is too long!")

        return duration


class plural:
    value: str | int | list
    markdown: str

    def __init__(self, value: str | int | list, md: str = ""):
        self.value = value
        self.markdown = md

    def __format__(self, format_spec: str) -> str:
        v = self.value
        if isinstance(v, str):
            v = int(v.split(" ", 1)[-1]) if v.startswith(("CREATE", "DELETE")) else int(v)

        elif isinstance(v, list):
            v = len(v)

        singular, sep, plural = format_spec.partition("|")
        plural = plural or f"{singular}s"
        return (
            f"{self.markdown}{v:,}{self.markdown} {plural}"
            if abs(v) != 1
            else f"{self.markdown}{v:,}{self.markdown} {singular}"
        )


def codeblock(text: str, lang: str = "") -> str:
    return f"```{lang}\n{text}\n```"


def unicode_emoji(emoji: str) -> tuple[str, str]:
    characters: list[str] = []
    name: list[str] = []
    for character in emoji:
        characters.append(hex(ord(character))[2:])
        try:
            name.append(unicodedata.name(character))
        except ValueError:
            pass

    if len(characters) == 2 and "fe0f" in characters:
        characters.remove("fe0f")
    if "20e3" in characters:
        characters.remove("fe0f")

    return (
        (
            "https://cdn.jsdelivr.net/gh/jdecked/"
            "twemoji@latest/assets/svg/" + "-".join(characters) + ".svg"
        ),
        "_".join(name),
    )


def human_join(seq: Sequence[str], delim: str = ", ", final: str = "or") -> str:
    size = len(seq)
    if size == 0:
        return ""

    if size == 1:
        return seq[0]

    if size == 2:
        return f"{seq[0]} {final} {seq[1]}"

    return delim.join(seq[:-1]) + f" {final} {seq[-1]}"


def actions() -> dict[str, str]:
    return {
        "guild_update": "updated server",
        "channel_create": "created channel",
        "channel_update": "updated channel",
        "channel_delete": "deleted channel",
        "overwrite_create": "created channel permission in",
        "overwrite_update": "updated channel permission in",
        "overwrite_delete": "deleted channel permission in",
        "kick": "kicked member",
        "member_prune": "pruned members in",
        "ban": "banned member",
        "unban": "unbanned member",
        "member_update": "updated member",
        "member_role_update": "updated member roles for",
        "member_disconnect": "disconnected member",
        "member_move": "moved member",
        "bot_add": "added bot",
        "role_create": "created role",
        "role_update": "updated role",
        "role_delete": "deleted role",
        "invite_create": "created invite",
        "invite_update": "updated invite",
        "invite_delete": "deleted invite",
        "webhook_create": "created webhook",
        "webhook_update": "updated webhook",
        "webhook_delete": "deleted webhook",
        "emoji_create": "created emoji",
        "emoji_update": "updated emoji",
        "emoji_delete": "deleted emoji",
        "message_delete": "deleted message by",
        "message_bulk_delete": "bulk deleted messages in",
        "message_pin": "pinned message by",
        "message_unpin": "unpinned message by",
        "integration_create": "created integration",
        "integration_update": "updated integration",
        "integration_delete": "deleted integration",
        "sticker_create": "created sticker",
        "sticker_update": "updated sticker",
        "sticker_delete": "deleted sticker",
        "thread_create": "created thread",
        "thread_update": "updated thread",
        "thread_delete": "deleted thread",
    }


async def do_mass_role(
    ctx: Context,
    role: Role,
    predicate: Callable[[Member], bool] = lambda _: True,
    *,
    action: Literal["add", "remove"] = "add",
    failure_message: Optional[str] = None,
) -> Message:
    if not failure_message:
        failure_message = (
            await ctx.tr("cogs.mod.utils.mass_role.already_has", role_mention=role.mention)
            if action == "add"
            else await ctx.tr("cogs.mod.utils.mass_role.nobody_has", role_mention=role.mention)
        )

    if ctx.guild.chunked:
        all_members: list[Member] = list(ctx.guild.members)
    else:
        all_members = await ctx.guild.chunk(cache=False)

    members: list[Member] = []
    for member in all_members:
        if not predicate(member):
            continue
        if (role in member.roles) == (action == "add"):
            continue
        members.append(member)

    if not members:
        return await ctx.warn(failure_message)

    word = "to" if action == "add" else "from"
    pending_message = await ctx.neutral(
        await ctx.tr(
            "cogs.mod.utils.mass_role.starting",
            action=action,
            role_mention=role.mention,
            word=word,
            members=format(plural(len(members), md="`"), "member"),
            duration=format_timespan(len(members)),
        )
    )

    failed: list[Member] = []
    sem = asyncio.Semaphore(_MASS_ROLE_CONCURRENCY)
    reason = f"Mass role {action} by {ctx.author}"

    async def _apply(member: Member) -> None:
        async with sem:
            try:
                if action == "add":
                    await member.add_roles(role, reason=reason)
                else:
                    await member.remove_roles(role, reason=reason)
            except HTTPException:
                failed.append(member)

    try:
        async with ctx.typing():
            await asyncio.gather(*(_apply(m) for m in members))
    finally:
        await quietly_delete(pending_message)

    success_count = len(members) - len(failed)
    msg = await ctx.tr(
        "cogs.mod.utils.mass_role.success",
        action_done=f"{action.title()[:5]}ed",
        role_mention=role.mention,
        word=word,
        members=format(plural(success_count, md="`"), "member"),
    )
    if failed:
        fail_msg = await ctx.tr(
            "cogs.mod.utils.mass_role.failed",
            action_ing=f"{action[:5]}ing",
            role_mention=role.mention,
            word=word,
            members=format(plural(len(failed), md="`"), "member"),
            mentions=", ".join(m.mention for m in failed),
        )
        msg = f"{msg}\n{fail_msg}"

    return await ctx.approve(msg)


async def is_immune(bot: Slug, ctx: Context, member: Member) -> bool:
    if ctx.guild and member.id == ctx.guild.owner_id:
        msg = await ctx.tr("cogs.mod.utils.immune.server_owner", command=ctx.command.qualified_name)
        return await ctx.error(msg) or True

    if member.id == ctx.bot.user.id:
        msg = await ctx.tr("cogs.mod.utils.immune.self")
        return await ctx.error(msg) or True

    if (
        ctx.guild
        and isinstance(member, Member)
        and member.top_role >= ctx.author.top_role
        and ctx.author.id != ctx.guild.owner_id
        and not getattr(ctx, "_modrole_bypass", False)
    ):
        msg = await ctx.tr(
            "cogs.mod.utils.immune.higher_user",
            command=ctx.command.qualified_name,
            member_mention=member.mention,
        )
        return await ctx.error(msg) or True

    me = ctx.guild.me if ctx.guild else None
    if ctx.guild and me is None:
        try:
            me = await ctx.guild.fetch_member(ctx.bot.user.id)
        except (discord.NotFound, discord.Forbidden, discord.HTTPException):
            me = None
    if (
        ctx.guild
        and isinstance(member, Member)
        and me
        and member.top_role >= me.top_role
        and ctx.bot.user.id != ctx.guild.owner_id
    ):
        msg = await ctx.tr(
            "cogs.mod.utils.immune.higher_bot",
            command=ctx.command.qualified_name,
            member_mention=member.mention,
        )
        return await ctx.error(msg) or True

    immune = await bot.db.fetchrow(
        """SELECT 1 FROM mod.immune WHERE guild_id = $1 AND entity_id = $2 AND type = 'user'""",
        ctx.guild.id,
        member.id,
    )
    if immune:
        msg = await ctx.tr("cogs.mod.utils.immune.user_immune", member=str(member))
        return await ctx.warn(msg) or True

    for role in getattr(member, "roles", []):
        role_immune = await bot.db.fetchrow(
            """SELECT 1 FROM mod.immune WHERE guild_id = $1 AND entity_id = $2 AND type = 'role'""",
            ctx.guild.id,
            role.id,
        )
        if role_immune:
            msg = await ctx.tr("cogs.mod.utils.immune.role_immune", role_mention=role.mention)
            return await ctx.warn(msg) or True

    return False


MASS_ROLE_CONCURRENCY = MaxConcurrency(1, per=BucketType.guild, wait=False)


class WarnActionFlags(FlagConverter):
    threshold: Range[int, 1, 50] = flag(
        description="The number of warns needed to trigger this action",
    )
    duration: Optional[Duration] = flag(
        default=None,
        description="Duration for timeout/ban actions",
    )


def chunk_embeds(lines: list[str], title: str, per_page: int = 10) -> list[discord.Embed]:
    if not lines:
        return [discord.Embed(title=title, description="—", color=COLORS.NEUTRAL)]
    chunks = [lines[i : i + per_page] for i in range(0, len(lines), per_page)]
    total = len(chunks)
    return [
        discord.Embed(
            title=f"{title} ({i + 1}/{total})" if total > 1 else title,
            description="\n".join(c)[:4000],
            color=COLORS.NEUTRAL,
        )
        for i, c in enumerate(chunks)
    ]


class VCInviteView(discord.ui.View):
    def __init__(self, inviter: discord.Member, member: discord.Member):
        super().__init__(timeout=60)
        self.inviter = inviter
        self.member = member

    @discord.ui.button(label="Accept", style=discord.ButtonStyle.green)
    async def accept(self, interaction: discord.Interaction, button: discord.ui.Button):
        locale = await resolve_locale(
            interaction.client,
            user_id=interaction.user.id,
            guild_id=interaction.guild.id if interaction.guild else None,
        )
        if interaction.user.id != self.member.id:
            return await interaction.response.send_message(
                await tr("cogs.mod.views.vc_invite.not_for_you", locale=locale), ephemeral=True
            )

        if not self.inviter.voice or not self.inviter.voice.channel:
            return await interaction.response.send_message(
                await tr("cogs.mod.views.vc_invite.inviter_left", locale=locale), ephemeral=True
            )

        try:
            await self.member.move_to(self.inviter.voice.channel)
            await interaction.response.edit_message(
                content=f"{EMOJIS.CONTEXT.APPROVE} {await tr('cogs.mod.views.vc_invite.accepted', locale=locale, member=self.member.mention)}",
                view=None,
            )
        except discord.HTTPException:
            await interaction.response.send_message(
                await tr("cogs.mod.views.vc_invite.move_failed", locale=locale), ephemeral=True
            )

    @discord.ui.button(label="Decline", style=discord.ButtonStyle.red)
    async def decline(self, interaction: discord.Interaction, button: discord.ui.Button):
        locale = await resolve_locale(
            interaction.client,
            user_id=interaction.user.id,
            guild_id=interaction.guild.id if interaction.guild else None,
        )
        if interaction.user.id != self.member.id:
            return await interaction.response.send_message(
                await tr("cogs.mod.views.vc_invite.not_for_you", locale=locale), ephemeral=True
            )

        await interaction.response.edit_message(
            content=f"{EMOJIS.CONTEXT.DENY} {await tr('cogs.mod.views.vc_invite.declined', locale=locale, member=self.member.mention)}",
            view=None,
        )


class VCRequestView(discord.ui.View):
    def __init__(self, requester: discord.Member, target: discord.Member):
        super().__init__(timeout=60)
        self.requester = requester
        self.target = target

    @discord.ui.button(label="Allow", style=discord.ButtonStyle.green)
    async def allow(self, interaction: discord.Interaction, button: discord.ui.Button):
        locale = await resolve_locale(
            interaction.client,
            user_id=interaction.user.id,
            guild_id=interaction.guild.id if interaction.guild else None,
        )
        if interaction.user.id != self.target.id:
            return await interaction.response.send_message(
                await tr("cogs.mod.views.vc_request.not_for_you", locale=locale), ephemeral=True
            )

        if not self.target.voice or not self.target.voice.channel:
            return await interaction.response.send_message(
                await tr("cogs.mod.views.vc_request.target_left", locale=locale), ephemeral=True
            )

        try:
            await self.requester.move_to(self.target.voice.channel)
            await interaction.response.edit_message(
                content=f"{EMOJIS.CONTEXT.APPROVE} {await tr('cogs.mod.views.vc_request.allowed', locale=locale, target=self.target.mention)}",
                view=None,
            )
        except discord.HTTPException:
            await interaction.response.send_message(
                await tr("cogs.mod.views.vc_request.move_failed", locale=locale), ephemeral=True
            )

    @discord.ui.button(label="Deny", style=discord.ButtonStyle.red)
    async def deny(self, interaction: discord.Interaction, button: discord.ui.Button):
        locale = await resolve_locale(
            interaction.client,
            user_id=interaction.user.id,
            guild_id=interaction.guild.id if interaction.guild else None,
        )
        if interaction.user.id != self.target.id:
            return await interaction.response.send_message(
                await tr("cogs.mod.views.vc_request.not_for_you", locale=locale), ephemeral=True
            )

        await interaction.response.edit_message(
            content=f"{EMOJIS.CONTEXT.DENY} {await tr('cogs.mod.views.vc_request.denied', locale=locale, target=self.target.mention)}",
            view=None,
        )


async def is_vc_banned(bot: Slug, guild_id: int, member: Member, channel_id: int) -> bool:
    return (
        await bot.db.fetchval(
            "SELECT 1 FROM mod.vc_bans WHERE guild_id = $1 AND target_id = $2", guild_id, member.id
        )
        is not None
    )


async def is_chat_banned(bot: Slug, guild_id: int, member: Member) -> bool:
    return (
        await bot.db.fetchval(
            "SELECT 1 FROM mod.chat_bans WHERE guild_id = $1 AND target_id = $2",
            guild_id,
            member.id,
        )
        is not None
    )


# --- Alfred: authorization guards added on top of slug's code ---------------
# slug enforced these through its own permission system, which Alfred doesn't use.


def can_act(ctx, member) -> bool:
    """Whether the author may act on this member (hierarchy, owner, self, bot)."""
    try:
        check_hierarchy(ctx, member)
    except UserError:
        return False
    return True


def author_manages(ctx, channel) -> bool:
    """The author can see and manage this channel themselves."""
    p = channel.permissions_for(ctx.author)
    return p.view_channel and p.manage_channels


async def guard_target(ctx, target) -> None:
    """An overwrite target must be below the author and the bot."""
    if isinstance(target, discord.Member):
        check_hierarchy(ctx, target)
    elif isinstance(target, discord.Role) and not target.is_default():
        await SafeRole(check_integrated=False).check(ctx, target)


def granted_permissions(ctx, source) -> discord.Permissions:
    """Copying a role's permissions must not hand out more than the author has."""
    if (
        ctx.author.id != ctx.guild.owner_id
        and not source.permissions <= ctx.author.guild_permissions
    ):
        raise RoleAssignmentError(f"{source.mention} has permissions you don't have.")
    return source.permissions


def ordinal(value: int) -> str:
    n = int(value)
    suffix = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


# --- copied from slug: color converter and target resolver -----------------
from discord import Color as DiscordColor  # noqa: E402
from discord.ext.commands import TextChannelConverter  # noqa: E402

colors = {
    "aliceblue": "#f0f8ff",
    "antiquewhite": "#faebd7",
    "aqua": "#00ffff",
    "aquamarine": "#7fffd4",
    "azure": "#f0ffff",
    "beige": "#f5f5dc",
    "bisque": "#ffe4c4",
    "black": "#000000",
    "blanchedalmond": "#ffebcd",
    "blue": "#0000ff",
    "blueviolet": "#8a2be2",
    "brown": "#a52a2a",
    "burlywood": "#deb887",
    "cadetblue": "#5f9ea0",
    "chartreuse": "#7fff00",
    "chocolate": "#d2691e",
    "coral": "#ff7f50",
    "cornflowerblue": "#6495ed",
    "cornsilk": "#fff8dc",
    "crimson": "#dc143c",
    "cyan": "#00ffff",
    "darkblue": "#00008b",
    "darkcyan": "#008b8b",
    "darkgoldenrod": "#b8860b",
    "darkgray": "#a9a9a9",
    "darkgrey": "#a9a9a9",
    "darkgreen": "#006400",
    "darkkhaki": "#bdb76b",
    "darkmagenta": "#8b008b",
    "darkolivegreen": "#556b2f",
    "darkorange": "#ff8c00",
    "darkorchid": "#9932cc",
    "darkred": "#8b0000",
    "darksalmon": "#e9967a",
    "darkseagreen": "#8fbc8f",
    "darkslateblue": "#483d8b",
    "darkslategray": "#2f4f4f",
    "darkslategrey": "#2f4f4f",
    "darkturquoise": "#00ced1",
    "darkviolet": "#9400d3",
    "deeppink": "#ff1493",
    "deepskyblue": "#00bfff",
    "dimgray": "#696969",
    "dimgrey": "#696969",
    "dodgerblue": "#1e90ff",
    "firebrick": "#b22222",
    "floralwhite": "#fffaf0",
    "forestgreen": "#228b22",
    "fuchsia": "#ff00ff",
    "gainsboro": "#dcdcdc",
    "ghostwhite": "#f8f8ff",
    "gold": "#ffd700",
    "goldenrod": "#daa520",
    "gray": "#808080",
    "grey": "#808080",
    "green": "#008000",
    "greenyellow": "#adff2f",
    "honeydew": "#f0fff0",
    "hotpink": "#ff69b4",
    "indianred": "#cd5c5c",
    "indigo": "#4b0082",
    "ivory": "#fffff0",
    "khaki": "#f0e68c",
    "lavender": "#e6e6fa",
    "lavenderblush": "#fff0f5",
    "lawngreen": "#7cfc00",
    "lemonchiffon": "#fffacd",
    "lightblue": "#add8e6",
    "lightcoral": "#f08080",
    "lightcyan": "#e0ffff",
    "lightgoldenrodyellow": "#fafad2",
    "lightgray": "#d3d3d3",
    "lightgrey": "#d3d3d3",
    "lightgreen": "#90ee90",
    "lightpink": "#ffb6c1",
    "lightsalmon": "#ffa07a",
    "lightseagreen": "#20b2aa",
    "lightskyblue": "#87cefa",
    "lightslategray": "#778899",
    "lightslategrey": "#778899",
    "lightsteelblue": "#b0c4de",
    "lightyellow": "#ffffe0",
    "lime": "#00ff00",
    "limegreen": "#32cd32",
    "linen": "#faf0e6",
    "magenta": "#ff00ff",
    "maroon": "#800000",
    "mediumaquamarine": "#66cdaa",
    "mediumblue": "#0000cd",
    "mediumorchid": "#ba55d3",
    "mediumpurple": "#9370db",
    "mediumseagreen": "#3cb371",
    "mediumslateblue": "#7b68ee",
    "mediumspringgreen": "#00fa9a",
    "mediumturquoise": "#48d1cc",
    "mediumvioletred": "#c71585",
    "midnightblue": "#191970",
    "mintcream": "#f5fffa",
    "mistyrose": "#ffe4e1",
    "moccasin": "#ffe4b5",
    "navajowhite": "#ffdead",
    "navy": "#000080",
    "oldlace": "#fdf5e6",
    "olive": "#808000",
    "olivedrab": "#6b8e23",
    "orange": "#ffa500",
    "orangered": "#ff4500",
    "orchid": "#da70d6",
    "palegoldenrod": "#eee8aa",
    "palegreen": "#98fb98",
    "paleturquoise": "#afeeee",
    "palevioletred": "#db7093",
    "papayawhip": "#ffefd5",
    "peachpuff": "#ffdab9",
    "peru": "#cd853f",
    "pink": "#ffc0cb",
    "plum": "#dda0dd",
    "powderblue": "#b0e0e6",
    "purple": "#800080",
    "red": "#ff0000",
    "rosybrown": "#bc8f8f",
    "royalblue": "#4169e1",
    "saddlebrown": "#8b4513",
    "salmon": "#fa8072",
    "sandybrown": "#f4a460",
    "seagreen": "#2e8b57",
    "seashell": "#fff5ee",
    "sienna": "#a0522d",
    "silver": "#c0c0c0",
    "skyblue": "#87ceeb",
    "slateblue": "#6a5acd",
    "slategray": "#708090",
    "slategrey": "#708090",
    "snow": "#fffafa",
    "springgreen": "#00ff7f",
    "steelblue": "#4682b4",
    "tan": "#d2b48c",
    "teal": "#008080",
    "thistle": "#d8bfd8",
    "tomato": "#ff6347",
    "turquoise": "#40e0d0",
    "violet": "#ee82ee",
    "wheat": "#f5deb3",
    "white": "#ffffff",
    "whitesmoke": "#f5f5f5",
    "yellow": "#ffff00",
    "yellowgreen": "#9acd32",
}


def get_color(value: str):
    if value.lower() in {"random", "rand", "r"}:
        return DiscordColor.random()
    if value.lower() in {"invisible", "invis"}:
        return DiscordColor.from_str("#2B2D31")
    if value.lower() in {"blurple", "blurp"}:
        return DiscordColor.blurple()
    if value.lower() in {"black", "negro"}:
        return DiscordColor.from_str("#000001")

    value = colors.get(value.lower()) or value
    try:
        color = DiscordColor(int(value.replace("#", ""), 16))
    except ValueError:
        return None

    return color if color.value <= 16777215 else None


class Color(Converter):
    @staticmethod
    async def convert(ctx: Context, argument: str):
        if ctx.command.qualified_name in ("lastfm color"):
            if argument.lower() in {"dominant", "dom"}:
                return "dominant"
            if argument.lower() in {
                "remove",
                "reset",
                "clear",
                "default",
                "none",
            }:
                return "remove"

        if argument.lower() in {"random", "rand", "r"}:
            return DiscordColor.random()
        if argument.lower() in {"invisible", "invis"}:
            return DiscordColor.from_str("#2B2D31")

        if color := get_color(argument):
            return color
        raise CommandError(f"Color **{argument}** not found")


async def resolve_target(ctx: "Context", target_str: str):
    for converter, kind in [
        (MemberConverter(), "user"),
        (RoleConverter(), "role"),
        (TextChannelConverter(), "channel"),
    ]:
        try:
            return await converter.convert(ctx, target_str), kind
        except BadArgument:
            continue
    return None, None


# --- Alfred: stand-ins for slug features that are not part of Alfred yet -----
from bot.slug.variables import resolve_variables  # noqa: E402

DISCORD_ROLE_MENTION = re.compile(r"<@&(\d+)>")
DISCORD_USER_MENTION = re.compile(r"<@!?(\d+)>")
FAKE_PERMISSIONS_LIST = [name for name, _ in discord.Permissions.all()]


class CLIENT:
    SUPPORT_URL = "https://github.com/shrey1-1/alfred"
    # slug ran global economy giveaways in its own support server. Alfred has none, so
    # they stay off (cogs/economy/modules/giveaway) until these are set.
    SUPPORT_GUILD_ID: int | None = None
    SUPPORT_PARTICIPANT_ROLE_ID: int | None = None


# Premium tiers: Alfred has no billing, so every server gets everything.
TIER_FREE, TIER_PREMIUM = 0, 0
TIER_NAMES = {0: "Free"}


async def get_user_tier(*_a, **_k):
    return TIER_PREMIUM


get_guild_tier = get_effective_tier = get_user_tier


def has_guild_tier(_min_tier: int = TIER_PREMIUM):
    """slug's premium gate on commands (music filters, 24/7); every server passes."""
    return commands.check(lambda _ctx: True)


class EmbedScript:
    """slug's dashboard embed builder. Only its dashboard IPC used it (VoiceMaster's
    "post interface"), and Alfred has no IPC until the Phase 9 website."""

    def __init__(self, *_a, **_k):
        raise NotImplementedError("EmbedScript comes with the Phase 9 website")


# VoiceMaster (cogs/voice): slug's Discord Activities list and voice-setting converters.
activity_types = [
    {
        "id": 755827207812677713,
        "name": "Poker Night",
        "emoji": "♠",
    },
    {
        "id": 902271654783242291,
        "name": "Sketch Heads",
        "emoji": "🎨",
    },
    {
        "id": 880218394199220334,
        "name": "Watch Togther",
        "emoji": "🎥",
    },
    {
        "id": 832025144389533716,
        "name": "Blazing 8s",
        "emoji": "🎴",
    },
    {
        "id": 832012774040141894,
        "name": "Chess in the Park",
        "emoji": "♟",
    },
    {
        "id": 832013003968348200,
        "name": "Checkers in the Park",
        "emoji": "⚪",
    },
    {
        "id": 879863686565621790,
        "name": "Letter League",
        "emoji": "🅰",
    },
    {
        "id": 879863976006127627,
        "name": "Word Snacks",
        "emoji": "🍬",
    },
    {
        "id": 852509694341283871,
        "name": "Spell Cast",
        "emoji": "🪄",
    },
    {
        "id": 945737671223947305,
        "name": "Putt Party",
        "emoji": "⛳",
    },
    {
        "id": 903769130790969345,
        "name": "Land-io",
        "emoji": "👁",
    },
    {
        "id": 947957217959759964,
        "name": "Bobble League",
        "emoji": "⚽",
    },
]

_voice_regions = [
    "brazil",
    "hongkong",
    "india",
    "japan",
    "rotterdam",
    "russia",
    "singapore",
    "south-korea",
    "southafrica",
    "sydney",
    "us-central",
    "us-east",
    "us-south",
    "us-west",
]

_BITRATE = re.compile(r"(?P<bitrate>\d+)kbps")


class Bitrate(commands.Converter):
    @staticmethod
    async def convert(ctx, argument: str) -> int:
        if argument.isdigit():
            argument = int(argument)
        elif match := _BITRATE.match(argument):
            argument = int(match.group(1))
        else:
            argument = 0
        if argument < 8:
            raise CommandError("**Bitrate** cannot be less than `8 kbps`!")
        if argument > int(ctx.guild.bitrate_limit / 1000):
            raise CommandError(
                f"`{argument}kbps` cannot be **greater** than `{int(ctx.guild.bitrate_limit / 1000)}kbps`!"
            )
        return argument


class Region(commands.Converter):
    @staticmethod
    async def convert(ctx, argument: str) -> str:
        argument = argument.lower().replace(" ", "-")
        if argument not in _voice_regions:
            raise CommandError(
                "**Voice region** must be one of "
                + human_join([f"`{region}`" for region in _voice_regions])
            )
        return argument


class LAVALINK:
    """Alfred's one Lavalink node: the `lavalink` service in docker-compose.yml."""

    NODES: list[dict] = [
        {
            "host": os.environ.get("LAVALINK_HOST", "localhost"),
            "port": int(os.environ.get("LAVALINK_PORT") or 2333),
            "password": os.environ.get("LAVALINK_PASSWORD", ""),
            "identifier": "Alfred",
            "secure": False,
        }
    ]


# Paid-tier economy bonuses (slug's "Apex" donors, top.gg voters). Alfred has no tiers:
# nobody is Apex (get_user_tier never returns 2), nobody earns a donor multiplier, and
# nothing is locked behind voting.
TIER_APEX = 2


async def get_eco_multiplier(*_a, **_k) -> float:
    return 1.0


async def check_voted_or_donor(*_a, **_k) -> bool:
    return True


async def get_limit(*_a, **_k):
    return None  # no limit: slug's callers treat None as unlimited


async def enforce_limit(*_a, **_k):
    return None  # no error: within limits


async def get_beta_premium_gate(*_a, **_k):
    return None


def has_perks():
    return commands.check(lambda _ctx: True)


def require_leveling():
    return commands.check(lambda _ctx: True)  # leveling is Phase 5


def comma(value) -> str:
    return f"{int(value):,}"


def make_progress_bar(fraction: float, length: int = 10) -> str:
    filled = max(0, min(length, round(fraction * length)))
    return "█" * filled + "░" * (length - filled)


def invite_total(row) -> int:
    """Copied from slug bot/utilities/invites.py. Rejoins count, fakes never do."""
    if not row:
        return 0
    get = row.get if hasattr(row, "get") else row.__getitem__
    total = (
        (get("regular") or 0) + (get("bonus") or 0) + (get("rejoins") or 0) - (get("leaves") or 0)
    )
    return max(0, total)


async def apply_warn(bot, guild, target, moderator_id, reason):
    """Custom-command 'warn' action, recorded as an Alfred case."""
    case_id = await log_case(bot, guild.id, moderator_id, target.id, "warn", reason)
    return {"case_id": case_id, "warn_count": None, "escalated": None}


# --- copied from slug: security helpers (arsenal.is_dangerous, member converters, filter regexes)
from discord.ext.commands import MemberNotFound, UserConverter, UserNotFound  # noqa: E402


def is_dangerous(role: Role) -> bool:
    dangerous_perms = {
        "administrator",
        "kick_members",
        "ban_members",
        "manage_guild",
        "manage_roles",
        "manage_channels",
        "manage_expressions",
        "manage_webhooks",
        "manage_nicknames",
        "mention_everyone",
    }
    return any(value and permission in dangerous_perms for permission, value in role.permissions)


def role_grant_problem(role: Role, member) -> str | None:
    """Why Alfred must not hand `role` out automatically for `member`, as a locale key.

    For roles members receive without a moderator choosing them each time (application
    approvals, the ticket owner role). slug allowed Administrator-level roles there.
    Checked when the role is configured and again whenever it's given.
    """
    if role.is_default() or role.managed or not role.is_assignable():
        return "common.role_grant.unassignable"
    if is_dangerous(role):
        return "common.role_grant.dangerous"
    if member is not None and member.id != member.guild.owner_id and role >= member.top_role:
        return "common.role_grant.above_you"
    return None


class ExactUser(UserConverter):
    async def convert(self, ctx: Context, argument: str) -> User:
        pattern = r"<@!?\d+>$" if ctx.command.name.startswith("purge") else r"\d+$|<@!?\d+>$"
        if re.match(pattern, argument):
            return await super().convert(ctx, argument)
        raise UserNotFound(argument)


class ExactMember(MemberConverter):
    async def convert(self, ctx: Context, argument: str) -> Member:
        pattern = r"<@!?\d+>$" if ctx.command.name.startswith("purge") else r"\d+$|<@!?\d+>$"
        if re.match(pattern, argument):
            return await super().convert(ctx, argument)
        raise MemberNotFound(argument)


FILTER_INVITE = re.compile(
    r"discord(?:\.gg|app\.com/invite|\.com/invite)/[a-zA-Z0-9\-]+",
    re.IGNORECASE,
)
FILTER_LINK = re.compile(r"https?://[^\s]+", re.IGNORECASE)
FILTER_SPOILER = re.compile(r"\|\|.+?\|\|", re.DOTALL)
FILTER_EMOJI = re.compile(
    r"<a?:[a-zA-Z0-9_]+:[0-9]+>"
    r"|[\U0001F600-\U0001F64F]"
    r"|[\U0001F300-\U0001F5FF]"
    r"|[\U0001F680-\U0001F6FF]"
    r"|[\U0001F1E0-\U0001F1FF]"
    r"|[\U00002702-\U000027B0]"
    r"|[\U000024C2-\U0001F251]",
    re.UNICODE,
)


# --- stand-ins for the two small libraries slug's stats code used (humanfriendly, humanize)
def format_timespan(seconds: float) -> str:
    """Like humanfriendly.format_timespan: 3725 -> "1 hour, 2 minutes and 5 seconds"."""
    seconds = int(seconds)
    if seconds < 1:
        return "0 seconds"
    parts = []
    for name, size in (
        ("week", 604800),
        ("day", 86400),
        ("hour", 3600),
        ("minute", 60),
        ("second", 1),
    ):
        count, seconds = divmod(seconds, size)
        if count:
            parts.append(f"{count} {name}{'s' if count != 1 else ''}")
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]


def _intword(value: int) -> str:
    """Like humanize.intword: 12300 -> "12.3 thousand", 1200000 -> "1.2 million"."""
    for size, name in (
        (10**12, "trillion"),
        (10**9, "billion"),
        (10**6, "million"),
        (10**3, "thousand"),
    ):
        if abs(value) >= size:
            return f"{value / size:.1f} {name}"
    return str(value)


humanize = types.SimpleNamespace(intword=_intword)
