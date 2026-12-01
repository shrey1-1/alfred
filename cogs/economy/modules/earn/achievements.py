# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

from contextlib import suppress
from dataclasses import dataclass
from typing import Optional

from bot.slug.compat import COLORS, EMOJIS
from bot.slug.compat import log
from bot.slug.compat import Context, Embed
from bot.slug.compat import tr
from cogs.economy.helpers import add_currency, add_xp, get_balance


@dataclass(frozen=True)
class Achievement:
    id: str
    name: str
    description: str
    emoji: str
    reward_money: int = 0
    reward_xp: int = 0
    counter_key: Optional[str] = None
    counter_target: int = 0


ACHIEVEMENTS: dict[str, Achievement] = {
    a.id: a
    for a in [
        Achievement(
            "first_million",
            "Millionaire",
            "Hold $1,000,000 across wallet + bank",
            "💰",
            50_000,
            500,
        ),
        Achievement(
            "first_billion",
            "Tycoon",
            "Hold $1,000,000,000 across wallet + bank",
            "🏦",
            500_000,
            5_000,
        ),
        Achievement(
            "first_jail", "First Strike", "Get jailed for the first time", "🔒", 5_000, 100
        ),
        Achievement(
            "hardened_criminal",
            "Hardened Criminal",
            "Survive 5 jailings",
            "⛓️",
            25_000,
            500,
            counter_key="jailings",
            counter_target=5,
        ),
        Achievement(
            "first_bail",
            "Hero's Touch",
            "Bail a friend out of jail",
            "🤝",
            10_000,
            200,
            counter_key="bails_given",
            counter_target=1,
        ),
        Achievement(
            "daily_streak_7", "Week Warrior", "Hit a 7-day daily streak", "📅", 15_000, 250
        ),
        Achievement(
            "daily_streak_30", "Habitual", "Hit a 30-day daily streak", "🗓️", 100_000, 1_500
        ),
        Achievement(
            "fishing_master",
            "Fishing Master",
            "Catch 100 fish",
            "🎣",
            20_000,
            400,
            counter_key="fish_caught",
            counter_target=100,
        ),
        Achievement(
            "hunting_master",
            "Apex Hunter",
            "Hunt 100 animals",
            "🏹",
            20_000,
            400,
            counter_key="hunts_done",
            counter_target=100,
        ),
        Achievement(
            "mining_master",
            "Mountain King",
            "Mine 100 ores",
            "⛏️",
            20_000,
            400,
            counter_key="mines_done",
            counter_target=100,
        ),
        Achievement(
            "first_legendary",
            "Legendary Find",
            "Roll your first Legendary scenario",
            "🌟",
            30_000,
            500,
        ),
        Achievement(
            "first_mythical",
            "Touched by Fate",
            "Roll your first Mythical scenario",
            "💎",
            100_000,
            1_500,
        ),
        Achievement(
            "rob_5",
            "Petty Thief",
            "Successfully rob 5 different users",
            "🔫",
            15_000,
            300,
            counter_key="rob_unique_victims",
            counter_target=5,
        ),
        Achievement("first_heist", "Crew Member", "Complete your first heist", "👥", 25_000, 500),
        Achievement("first_lottery_win", "Jackpot", "Win a lottery", "🎟️", 50_000, 1_000),
    ]
}


async def get_unlocked(db, user_id: int) -> set[str]:
    rows = await db.fetch(
        "SELECT achievement_id FROM economy.achievements WHERE user_id = $1",
        user_id,
    )
    return {r["achievement_id"] for r in rows}


async def increment_counter(db, user_id: int, key: str, by: int = 1) -> int:
    row = await db.fetchrow(
        """
        INSERT INTO economy.user_counters (user_id, key, value)
        VALUES ($1, $2, $3)
        ON CONFLICT (user_id, key) DO UPDATE
        SET value = economy.user_counters.value + EXCLUDED.value
        RETURNING value
        """,
        user_id,
        key,
        by,
    )
    return int(row["value"])


async def get_counter(db, user_id: int, key: str) -> int:
    val = await db.fetchval(
        "SELECT value FROM economy.user_counters WHERE user_id = $1 AND key = $2",
        user_id,
        key,
    )
    return int(val or 0)


async def grant(
    db,
    user_id: int,
    achievement_id: str,
    *,
    notify_channel=None,
    ctx: Optional[Context] = None,
) -> Optional[Achievement]:
    """Grant an achievement if the user doesn't have it yet. Returns the
    achievement if newly granted, else None.
    """
    ach = ACHIEVEMENTS.get(achievement_id)
    if ach is None:
        return None
    inserted = await db.fetchval(
        """
        INSERT INTO economy.achievements (user_id, achievement_id)
        VALUES ($1, $2)
        ON CONFLICT DO NOTHING
        RETURNING 1
        """,
        user_id,
        achievement_id,
    )
    if not inserted:
        return None
    if ach.reward_money:
        await add_currency(db, user_id, ach.reward_money)
    if ach.reward_xp:
        await add_xp(db, user_id, ach.reward_xp)
    try:
        await db.execute(
            "INSERT INTO economy.transactions (user_id, type, amount, currency, description) VALUES ($1, 'achievement', $2, 'aura', $3)",
            user_id,
            ach.reward_money,
            f"achievement: {ach.name}",
        )
    except Exception:
        log.exception("transaction insert failed for achievement")
    if notify_channel:
        try:
            em = Embed(color=COLORS.APPROVE)
            if ctx is not None:
                author_name = await ctx.tr(
                    "cogs.eco.achievements.unlock_author",
                    name=ach.name,
                )
                description = await ctx.tr(
                    "cogs.eco.achievements.unlock_body",
                    emoji=ach.emoji,
                    description=ach.description,
                    cash_emoji=EMOJIS.ECONOMY.CASH or "💰",
                    reward_money=f"{ach.reward_money:,}",
                    reward_xp=ach.reward_xp,
                )
            else:
                author_name = await tr(
                    "cogs.eco.achievements.unlock_author",
                    name=ach.name,
                )
                description = await tr(
                    "cogs.eco.achievements.unlock_body",
                    emoji=ach.emoji,
                    description=ach.description,
                    cash_emoji=EMOJIS.ECONOMY.CASH or "💰",
                    reward_money=f"{ach.reward_money:,}",
                    reward_xp=ach.reward_xp,
                )
            em.set_author(name=author_name)
            em.description = description
            await notify_channel.send(embed=em)
        except Exception:
            log.exception("achievement notify failed")
    return ach


async def check_balance_milestones(
    db,
    user_id: int,
    *,
    notify_channel=None,
    ctx: Optional[Context] = None,
):
    bal = await get_balance(db, user_id)
    total = int(bal["wallet"]) + int(bal["bank"])
    net_worth = total
    # slug also added an old 'economy.laboratory' balance here; that table no longer
    # exists, so the query always failed silently and added nothing. Removed.
    max_tx = 0
    sum_tx = 0
    with suppress(Exception):
        row = await db.fetchrow(
            """
            SELECT 
                COALESCE(MAX(amount), 0) AS max_tx,
                COALESCE(SUM(CASE WHEN amount > 0 THEN amount ELSE 0 END), 0) AS sum_tx
            FROM economy.transactions 
            WHERE user_id = $1
            """,
            user_id,
        )
        if row:
            max_tx = int(row["max_tx"])
            sum_tx = int(row["sum_tx"])

    peak = max(total, net_worth, max_tx, sum_tx)
    if peak >= 1_000_000:
        await grant(db, user_id, "first_million", notify_channel=notify_channel, ctx=ctx)
    if peak >= 1_000_000_000:
        await grant(db, user_id, "first_billion", notify_channel=notify_channel, ctx=ctx)


async def check_counter_milestone(
    db,
    user_id: int,
    counter_key: str,
    *,
    notify_channel=None,
    ctx: Optional[Context] = None,
):
    val = await get_counter(db, user_id, counter_key)
    for ach in ACHIEVEMENTS.values():
        if ach.counter_key == counter_key and val >= ach.counter_target:
            await grant(db, user_id, ach.id, notify_channel=notify_channel, ctx=ctx)


async def check_streak_milestone(
    db,
    user_id: int,
    streak: int,
    *,
    notify_channel=None,
    ctx: Optional[Context] = None,
):
    if streak >= 7:
        await grant(db, user_id, "daily_streak_7", notify_channel=notify_channel, ctx=ctx)
    if streak >= 30:
        await grant(db, user_id, "daily_streak_30", notify_channel=notify_channel, ctx=ctx)
