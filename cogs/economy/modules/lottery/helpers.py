# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

import math
import random
from datetime import datetime, timedelta, timezone
from typing import Optional


REFUND_WINDOW = timedelta(minutes=10)
GLOBAL_DORMANT_DAYS = 3
GLOBAL_CYCLE = timedelta(hours=24)
PRICE_SCALE_DIVISOR = 500_000


def compute_tier_price(base_price: int, jackpot_total: int) -> int:
    multiplier = 1 + (jackpot_total / PRICE_SCALE_DIVISOR)
    return max(int(base_price), int(math.floor(base_price * multiplier)))


def compute_pay_fee(amount: int) -> int:
    if amount <= 0:
        return 0
    if amount <= 1_000:
        return max(1, amount // 100)
    if amount <= 10_000:
        return amount * 2 // 100
    if amount <= 100_000:
        return amount * 3 // 100
    fee = amount * 5 // 100
    return min(fee, 50_000)


def parse_duration(text: str) -> Optional[timedelta]:
    units = {"s": 1, "m": 60, "h": 3600, "d": 86400, "w": 604800}
    text = text.strip().lower()
    if not text:
        return None
    total = 0
    num = ""
    for ch in text:
        if ch.isdigit():
            num += ch
            continue
        if ch in units and num:
            total += int(num) * units[ch]
            num = ""
            continue
        return None
    if num:
        total += int(num)
    return timedelta(seconds=total) if total > 0 else None


async def fetch_active_lotteries(db) -> list:
    return await db.fetch(
        """
        SELECT * FROM economy.lotteries
        WHERE ended = FALSE AND ends_at > NOW()
        ORDER BY ends_at
        """
    )


async def fetch_lottery(db, lottery_id: int) -> Optional[dict]:
    return await db.fetchrow("SELECT * FROM economy.lotteries WHERE id = $1", lottery_id)


async def fetch_tiers(db, lottery_id: int) -> list:
    return await db.fetch(
        "SELECT tier_id, name, base_price FROM economy.lottery_tiers WHERE lottery_id = $1 ORDER BY tier_id",
        lottery_id,
    )


async def fetch_user_active_tickets(db, lottery_id: int, user_id: int) -> list:
    return await db.fetch(
        """
        SELECT * FROM economy.lottery_tickets
        WHERE lottery_id = $1 AND user_id = $2 AND refunded_at IS NULL
        ORDER BY purchased_at DESC
        """,
        lottery_id,
        user_id,
    )


async def user_total_paid(db, lottery_id: int, user_id: int) -> int:
    val = await db.fetchval(
        """
        SELECT COALESCE(SUM(paid), 0) FROM economy.lottery_tickets
        WHERE lottery_id = $1 AND user_id = $2 AND refunded_at IS NULL
        """,
        lottery_id,
        user_id,
    )
    return int(val or 0)


async def participant_count(db, lottery_id: int) -> int:
    val = await db.fetchval(
        """
        SELECT COUNT(DISTINCT user_id) FROM economy.lottery_tickets
        WHERE lottery_id = $1 AND refunded_at IS NULL
        """,
        lottery_id,
    )
    return int(val or 0)


async def pick_random_active_lottery_id(db) -> Optional[int]:
    return await db.fetchval(
        """
        SELECT id FROM economy.lotteries
        WHERE ended = FALSE AND ends_at > NOW()
        ORDER BY random()
        LIMIT 1
        """
    )


async def latest_ended_at(db) -> Optional[datetime]:
    return await db.fetchval("SELECT MAX(GREATEST(ends_at, started_at)) FROM economy.lotteries")


async def add_to_jackpot(db, lottery_id: int, amount: int) -> None:
    await db.execute(
        "UPDATE economy.lotteries SET jackpot_total = jackpot_total + $1 WHERE id = $2",
        amount,
        lottery_id,
    )


async def draw_winner(db, lottery_id: int) -> Optional[int]:
    rows = await db.fetch(
        """
        SELECT user_id, paid FROM economy.lottery_tickets
        WHERE lottery_id = $1 AND refunded_at IS NULL
        """,
        lottery_id,
    )
    if not rows:
        return None
    weights = [int(r["paid"]) for r in rows]
    total = sum(weights)
    if total <= 0:
        return None
    pick = random.uniform(0, total)
    acc = 0.0
    for r, w in zip(rows, weights):
        acc += w
        if pick <= acc:
            return int(r["user_id"])
    return int(rows[-1]["user_id"])
