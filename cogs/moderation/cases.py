"""Case storage and formatting. Every moderation action is one row in `cases`."""

from datetime import datetime

import asyncpg
import discord

COLORS = {
    "ban": discord.Color.red(),
    "softban": discord.Color.red(),
    "kick": discord.Color.orange(),
    "timeout": discord.Color.gold(),
    "warn": discord.Color.yellow(),
    "unban": discord.Color.green(),
    "untimeout": discord.Color.green(),
    "clearwarns": discord.Color.green(),
}


async def create(
    pool: asyncpg.Pool,
    guild_id: int,
    action: str,
    target_id: int,
    moderator_id: int,
    reason: str | None,
    expires_at: datetime | None = None,
) -> asyncpg.Record:
    """Insert with the server's next case number. Retries if two land at once."""
    for attempt in range(3):
        try:
            return await pool.fetchrow(
                "INSERT INTO cases"
                " (guild_id, case_id, action, target_id, moderator_id, reason, expires_at)"
                " VALUES ($1, (SELECT coalesce(max(case_id), 0) + 1 FROM cases"
                "              WHERE guild_id = $1), $2, $3, $4, $5, $6)"
                " RETURNING *",
                guild_id, action, target_id, moderator_id, reason, expires_at,
            )  # fmt: skip
        except asyncpg.UniqueViolationError:
            if attempt == 2:
                raise
    raise AssertionError("unreachable")


async def get(pool: asyncpg.Pool, guild_id: int, case_id: int) -> asyncpg.Record | None:
    return await pool.fetchrow(
        "SELECT * FROM cases WHERE guild_id = $1 AND case_id = $2", guild_id, case_id
    )


async def for_target(
    pool: asyncpg.Pool,
    guild_id: int,
    target_id: int,
    action: str | None = None,
    active_only: bool = False,
    limit: int = 15,
) -> list[asyncpg.Record]:
    return await pool.fetch(
        "SELECT * FROM cases WHERE guild_id = $1 AND target_id = $2"
        " AND ($3::text IS NULL OR action = $3) AND (NOT $4 OR active)"
        " ORDER BY case_id DESC LIMIT $5",
        guild_id, target_id, action, active_only, limit,
    )  # fmt: skip


async def deactivate(pool: asyncpg.Pool, guild_id: int, target_id: int, action: str) -> int:
    """Mark a target's active cases of one action as no longer in force. Returns how many."""
    status = await pool.execute(
        "UPDATE cases SET active = false"
        " WHERE guild_id = $1 AND target_id = $2 AND action = $3 AND active",
        guild_id, target_id, action,
    )  # fmt: skip
    return int(status.split()[-1])


async def set_reason(pool: asyncpg.Pool, guild_id: int, case_id: int, reason: str) -> bool:
    status = await pool.execute(
        "UPDATE cases SET reason = $3 WHERE guild_id = $1 AND case_id = $2",
        guild_id, case_id, reason,
    )  # fmt: skip
    return status.endswith(" 1")


async def due(pool: asyncpg.Pool, action: str) -> list[asyncpg.Record]:
    """Active temporary cases of this action whose time is up."""
    return await pool.fetch(
        "SELECT * FROM cases WHERE active AND action = $1 AND expires_at <= now()", action
    )


def embed(case: asyncpg.Record) -> discord.Embed:
    e = discord.Embed(
        title=f"Case #{case['case_id']} · {case['action']}",
        color=COLORS.get(case["action"], discord.Color.blurple()),
        timestamp=case["created_at"],
    )
    e.add_field(name="Target", value=f"<@{case['target_id']}> (`{case['target_id']}`)")
    e.add_field(name="Moderator", value=f"<@{case['moderator_id']}>")
    if case["expires_at"]:
        e.add_field(name="Until", value=discord.utils.format_dt(case["expires_at"], "R"))
    e.add_field(name="Reason", value=case["reason"] or "No reason given", inline=False)
    return e


def line(case: asyncpg.Record) -> str:
    when = discord.utils.format_dt(case["created_at"], "d")
    reason = (case["reason"] or "no reason")[:80]
    flag = "" if case["active"] else " ~~inactive~~"
    return f"`#{case['case_id']}` **{case['action']}** {when} · {reason}{flag}"
