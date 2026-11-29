# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

import logging
import re
import time
from typing import Optional, TYPE_CHECKING

import discord

from bot.slug.parser.TagScript.script import Script
from bot.slug.parser.embeds import resolve_embed_references
from cogs.setup.modules.vanity.models import VanityConfig

if TYPE_CHECKING:
    from bot.slug.compat import Slug

log = logging.getLogger("vanity")

_VANITY_PREFIX = re.compile(
    r"^(?:https?://)?(?:discord\.gg|discord\.com/invite|\.gg)/|^/",
    re.IGNORECASE,
)


_CONFIG_CACHE: dict[int, tuple[float, Optional[VanityConfig]]] = {}
_CONFIG_TTL = 300.0


def invalidate_config(guild_id: int) -> None:
    _CONFIG_CACHE.pop(guild_id, None)


async def get_config(bot: "Slug", guild_id: int) -> Optional[VanityConfig]:
    """Cached because on_presence_update calls this for every presence event."""
    cached = _CONFIG_CACHE.get(guild_id)
    if cached and cached[0] > time.monotonic():
        return cached[1]

    row = await bot.db.fetchrow(
        "SELECT * FROM public.vanity_config WHERE guild_id = $1",
        guild_id,
    )
    config = VanityConfig.from_record(row) if row else None
    _CONFIG_CACHE[guild_id] = (time.monotonic() + _CONFIG_TTL, config)
    return config


async def member_has_vanity_record(
    bot: "Slug",
    guild_id: int,
    user_id: int,
) -> bool:
    return bool(
        await bot.db.fetchval(
            "SELECT 1 FROM public.vanity_members WHERE guild_id = $1 AND user_id = $2",
            guild_id,
            user_id,
        )
    )


def has_vanity_in_status(member: discord.Member, vanity_code: str, strict: bool) -> bool:
    code = _VANITY_PREFIX.sub("", vanity_code.strip().lower())
    if not code:
        return False

    for activity in member.activities:
        if isinstance(activity, discord.CustomActivity) and activity.name:
            name = activity.name.strip().lower()
            normalized = _VANITY_PREFIX.sub("", name)
            if strict:
                return normalized == code
            return code in name or code in normalized
    return False


async def _send_to(
    bot: "Slug", channel_id: Optional[int], text: str, member: discord.Member
) -> None:
    if not channel_id:
        return
    ch = bot.get_channel(channel_id)
    if isinstance(ch, discord.TextChannel):
        log.debug(
            "vanity _send_to | guild=%s member=%s channel=%s text=%r",
            member.guild.id,
            member.id,
            channel_id,
            text,
        )
        try:
            text = await resolve_embed_references(bot, member.guild.id, text)
            script = Script(text, [(member, "target"), (member, "user")])
            await script.send(ch, member=member)
        except discord.HTTPException as e:
            log.error(
                "vanity _send_to HTTP %s (code=%s) | guild=%s member=%s channel=%s text=%r",
                e.status,
                e.code,
                member.guild.id,
                member.id,
                channel_id,
                text,
                exc_info=True,
            )
        except Exception as e:
            log.error(
                "vanity _send_to error | guild=%s member=%s: %s",
                member.guild.id,
                member.id,
                e,
                exc_info=True,
            )


async def award_vanity(bot: "Slug", member: discord.Member, config: VanityConfig) -> None:
    rewards = await bot.db.fetch(
        "SELECT role_id FROM public.vanity_rewards WHERE guild_id = $1",
        member.guild.id,
    )
    for row in rewards:
        role = member.guild.get_role(row["role_id"])
        if (
            role
            and role not in member.roles
            and role.is_assignable()
            and not role.permissions.administrator
        ):
            try:
                await member.add_roles(role, reason="Vanity reward")
            except discord.HTTPException:
                pass

    await bot.db.execute(
        "INSERT INTO public.vanity_members (guild_id, user_id) VALUES ($1, $2) ON CONFLICT DO NOTHING",
        member.guild.id,
        member.id,
    )

    if config.message_enabled and config.message:
        ch_id = config.message_channel_id or config.channel_id
        await _send_to(bot, ch_id, config.message, member)


async def revoke_vanity(bot: "Slug", member: discord.Member, config: VanityConfig) -> None:
    rewards = await bot.db.fetch(
        "SELECT role_id FROM public.vanity_rewards WHERE guild_id = $1",
        member.guild.id,
    )
    for row in rewards:
        role = member.guild.get_role(row["role_id"])
        if role and role in member.roles:
            try:
                await member.remove_roles(role, reason="Vanity revoked")
            except discord.HTTPException:
                pass

    await bot.db.execute(
        "DELETE FROM public.vanity_members WHERE guild_id = $1 AND user_id = $2",
        member.guild.id,
        member.id,
    )

    if config.revoke_enabled and config.revoke_message:
        ch_id = config.revoke_channel_id or config.channel_id
        await _send_to(bot, ch_id, config.revoke_message, member)
