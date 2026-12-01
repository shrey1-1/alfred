# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

import json
import random
from datetime import datetime, timezone
from typing import Optional, TYPE_CHECKING

import discord

from bot.slug.compat import tr, resolve_locale

if TYPE_CHECKING:
    from bot.slug.compat import Slug


HINT_CHANCE_DEFAULT = 0.08
HINT_USER_COOLDOWN = 6 * 60 * 60

HINT_LINES = [
    "**50K up for grabs every 12h** — `econ participate` in the support server to enter.",
    "Free **50,000** drop running every 12h. Join the support server, run `econ participate`.",
    "Want a free **50K**? Join the our support server and use `econ participate`.",
    "Drawing **50,000** every 12 hours — `econ participate` in slug's support server to enter.",
]


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


async def get_state(bot: "Slug", key: str) -> Optional[dict]:
    raw = await bot.db.fetchval(
        "SELECT value FROM giveaway.state WHERE key = $1",
        key,
    )
    if raw is None:
        return None
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, (str, bytes)):
        try:
            data = json.loads(raw)
            return data if isinstance(data, dict) else None
        except Exception:
            return None
    return None


async def set_state(bot: "Slug", key: str, value: dict) -> None:
    await bot.db.execute(
        "INSERT INTO giveaway.state (key, value) VALUES ($1, $2::jsonb) "
        "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value",
        key,
        json.dumps(value),
    )


async def get_config(bot: "Slug") -> dict:
    cfg = await get_state(bot, "config")
    if not cfg:
        cfg = {
            "prize": 50000,
            "interval_hours": 12,
            "win_cooldown_hours": 12,
            "min_account_age_days": 7,
            "min_eco_commands": 10,
            "hint_chance": HINT_CHANCE_DEFAULT,
            "paused": False,
        }
        await set_state(bot, "config", cfg)
    return cfg


async def is_participating(bot: "Slug", user_id: int) -> bool:
    row = await bot.db.fetchval(
        "SELECT 1 FROM giveaway.participants WHERE user_id = $1 AND opted_out = FALSE",
        user_id,
    )
    return bool(row)


async def maybe_hint(bot: "Slug", user_id: int) -> Optional[str]:
    cfg = await get_config(bot)
    if cfg.get("paused"):
        return None
    if random.random() >= float(cfg.get("hint_chance", HINT_CHANCE_DEFAULT)):
        return None
    if await is_participating(bot, user_id):
        return None

    try:
        fresh = await bot.redis.set(f"giveaway:hint:{user_id}", "1", ex=HINT_USER_COOLDOWN, nx=True)
    except Exception:
        fresh = True
    if not fresh:
        return None

    return f"-# {random.choice(HINT_LINES)}"


async def bump_eco_command_count(bot: "Slug", user_id: int) -> None:
    await bot.db.execute(
        "INSERT INTO economy.users (user_id, eco_commands_used) "
        "VALUES ($1, 1) "
        "ON CONFLICT (user_id) DO UPDATE "
        "SET eco_commands_used = economy.users.eco_commands_used + 1",
        user_id,
    )


async def touch_last_seen(bot: "Slug", user_id: int) -> None:
    await bot.db.execute(
        "UPDATE giveaway.participants SET last_seen_at = NOW() WHERE user_id = $1",
        user_id,
    )


async def eligibility_reason(
    bot: "Slug",
    member: discord.Member | discord.User,
) -> Optional[str]:
    cfg = await get_config(bot)
    locale = await resolve_locale(
        bot,
        user_id=member.id,
        guild_id=member.guild.id if isinstance(member, discord.Member) and member.guild else None,
    )

    age_days = (_now_utc() - member.created_at).days
    min_age = int(cfg.get("min_account_age_days", 7))
    if age_days < min_age:
        return await tr(
            "cogs.eco.giveaway.account_too_young", locale=locale, min_age=min_age, age_days=age_days
        )

    eco_row = await bot.db.fetchrow(
        "SELECT eco_commands_used FROM economy.users WHERE user_id = $1",
        member.id,
    )
    if eco_row is None:
        return await tr("cogs.eco.giveaway.no_eco_account", locale=locale)

    used = int(eco_row["eco_commands_used"] or 0)
    min_used = int(cfg.get("min_eco_commands", 10))
    if used < min_used:
        return await tr(
            "cogs.eco.giveaway.not_enough_commands", locale=locale, min_used=min_used, used=used
        )
    return None


async def in_support_guild_with_role(bot: "Slug", user_id: int) -> tuple[bool, str]:
    from bot.slug.compat import CLIENT

    locale = await resolve_locale(bot, user_id=user_id, guild_id=CLIENT.SUPPORT_GUILD_ID)
    guild = bot.get_guild(CLIENT.SUPPORT_GUILD_ID)
    if guild is None:
        return False, await tr("cogs.eco.giveaway.support_unreachable", locale=locale)
    member = guild.get_member(user_id)
    if member is None:
        try:
            member = await guild.fetch_member(user_id)
        except discord.HTTPException:
            return False, await tr("cogs.eco.giveaway.must_join_support", locale=locale)
    role = guild.get_role(CLIENT.SUPPORT_PARTICIPANT_ROLE_ID)
    if role is None:
        return False, await tr("cogs.eco.giveaway.role_misconfigured", locale=locale)
    return True, ""


async def assign_participant_role(bot: "Slug", user_id: int) -> tuple[bool, str]:
    from bot.slug.compat import CLIENT

    locale = await resolve_locale(bot, user_id=user_id, guild_id=CLIENT.SUPPORT_GUILD_ID)
    guild = bot.get_guild(CLIENT.SUPPORT_GUILD_ID)
    if guild is None:
        return False, await tr("cogs.eco.giveaway.guild_not_found", locale=locale)
    member = guild.get_member(user_id)
    if member is None:
        try:
            member = await guild.fetch_member(user_id)
        except discord.HTTPException:
            return False, await tr("cogs.eco.giveaway.join_support_first", locale=locale)
    role = guild.get_role(CLIENT.SUPPORT_PARTICIPANT_ROLE_ID)
    if role is None:
        return False, await tr("cogs.eco.giveaway.role_missing", locale=locale)
    if role.permissions.administrator:
        return False, await tr("cogs.eco.giveaway.role_missing", locale=locale)
    if role not in member.roles:
        try:
            await member.add_roles(role, reason="Giveaway opt-in")
        except discord.Forbidden:
            return False, await tr("cogs.eco.giveaway.no_permission", locale=locale)
        except discord.HTTPException:
            return False, await tr("cogs.eco.giveaway.role_assign_failed", locale=locale)
    return True, ""


async def remove_participant_role(bot: "Slug", user_id: int) -> None:
    from bot.slug.compat import CLIENT

    guild = bot.get_guild(CLIENT.SUPPORT_GUILD_ID)
    if guild is None:
        return
    member = guild.get_member(user_id)
    if member is None:
        return
    role = guild.get_role(CLIENT.SUPPORT_PARTICIPANT_ROLE_ID)
    if role is None or role not in member.roles:
        return
    try:
        await member.remove_roles(role, reason="Giveaway opt-out")
    except discord.HTTPException:
        pass


__all__ = (
    "HINT_LINES",
    "get_state",
    "set_state",
    "get_config",
    "is_participating",
    "maybe_hint",
    "bump_eco_command_count",
    "touch_last_seen",
    "eligibility_reason",
    "in_support_guild_with_role",
    "assign_participant_role",
    "remove_participant_role",
)
