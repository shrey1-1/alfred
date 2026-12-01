# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

import random
from datetime import datetime, timedelta, timezone
from typing import Optional

from cogs.economy.helpers import (
    add_currency,
    remove_currency,
    fmt_money,
    fmt_short_money,
    update_quest_progress,
    INVESTMENT_OPPORTUNITIES,
    INVESTMENT_RISK_TIERS,
    HOT_PICK_BONUS,
    EARLY_WITHDRAW_PENALTY,
    COMPOUND_BONUS_WINDOW,
    COMPOUND_BONUS_PCT,
    get_hot_pick,
)


def per_hour_rate(
    earnings: int,
    duration_seconds: int,
) -> int:
    if duration_seconds <= 0:
        return 0
    return int(earnings / (duration_seconds / 3600))


def per_hour_str(
    earnings: int,
    duration_seconds: int,
) -> str:
    rate = per_hour_rate(earnings, duration_seconds)
    return fmt_short_money(rate) + "/h"


async def compute_payout_factor(
    db,
    user_id: int,
    key: str,
    risk_tier: str,
    *,
    hot_key: Optional[str] = None,
) -> dict:
    risk = INVESTMENT_RISK_TIERS.get(
        risk_tier,
        INVESTMENT_RISK_TIERS["medium"],
    )
    factor = float(risk.get("earnings_mod", 1.0))
    parts: list = [
        ("Risk", risk.get("name"), float(risk.get("earnings_mod", 1.0))),
    ]

    last_claim_ts = await db.fetchval(
        """
        SELECT MAX(end_time) FROM economy.investments
        WHERE user_id = $1 AND claimed
        """,
        user_id,
    )
    compounded = False
    if last_claim_ts is not None:
        ts = last_claim_ts
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        if (datetime.now(timezone.utc) - ts).total_seconds() <= COMPOUND_BONUS_WINDOW:
            factor *= 1.0 + COMPOUND_BONUS_PCT
            compounded = True
            parts.append(
                (
                    "Compound",
                    f"{int(COMPOUND_BONUS_PCT * 100)}%",
                    1.0 + COMPOUND_BONUS_PCT,
                )
            )

    is_hot = hot_key is not None and hot_key == key
    if is_hot:
        factor *= 1.0 + HOT_PICK_BONUS
        parts.append(
            (
                "Hot pick",
                f"{int(HOT_PICK_BONUS * 100)}%",
                1.0 + HOT_PICK_BONUS,
            )
        )

    return {
        "factor": factor,
        "compound": compounded,
        "hot_pick": is_hot,
        "risk": risk,
        "parts": parts,
    }


async def do_buy_investment(
    db,
    user_id: int,
    key: str,
) -> Optional[dict]:
    data = INVESTMENT_OPPORTUNITIES.get(key)
    if not data:
        return None
    risk_tier = data.get("risk_tier", "medium")
    hot_key = await get_hot_pick(db)
    breakdown = await compute_payout_factor(
        db,
        user_id,
        key,
        risk_tier,
        hot_key=hot_key,
    )

    if not await remove_currency(db, user_id, data["cost"]):
        return None

    end_time = datetime.now(timezone.utc) + timedelta(seconds=data["duration"])
    row = await db.fetchrow(
        """
        INSERT INTO economy.investments
            (user_id, name, cost, earnings, end_time, risk_tier, payout_factor, hot_pick)
        VALUES ($1, $2, $3, $4, $5, $6, $7, $8)
        RETURNING id
        """,
        user_id,
        data["name"],
        data["cost"],
        data["earnings"],
        end_time,
        risk_tier,
        breakdown["factor"],
        breakdown["hot_pick"],
    )
    return {
        "id": int(row["id"]),
        "key": key,
        "data": data,
        "end_time": end_time,
        "factor": breakdown["factor"],
        "compound": breakdown["compound"],
        "hot_pick": breakdown["hot_pick"],
        "parts": breakdown["parts"],
    }


async def do_claim_investment(
    db,
    row,
    user_id: int,
) -> tuple[int, bool]:
    risk_tier = row["risk_tier"] if row["risk_tier"] else "medium"
    risk = INVESTMENT_RISK_TIERS.get(risk_tier, INVESTMENT_RISK_TIERS["medium"])
    payout_factor = float(row["payout_factor"]) if row["payout_factor"] else 1.0
    base = int(row["earnings"])
    actual = int(base * payout_factor)
    failed = False
    if random.random() < float(risk.get("fail_chance", 0.0)):
        actual = int(actual * float(risk.get("fail_payout", 0.5)))
        failed = True
    updated = await db.execute(
        "UPDATE economy.investments SET claimed = TRUE WHERE id = $1 AND claimed = FALSE",
        row["id"],
    )
    if updated == "UPDATE 0":
        return 0, False
    await add_currency(db, user_id, actual)
    await db.execute(
        """
        INSERT INTO economy.transactions (user_id, type, amount, currency, description)
        VALUES ($1, 'invest_claim', $2, 'aura', $3)
        """,
        user_id,
        actual,
        f"invest #{row['id']} {row['name']} ({'partial' if failed else 'full'})",
    )
    await update_quest_progress(db, user_id, "invest_claim")
    return actual, failed


async def do_withdraw_investment(
    db,
    row,
    user_id: int,
) -> int:
    refund = int(int(row["cost"]) * (1.0 - EARLY_WITHDRAW_PENALTY))
    await db.execute(
        "UPDATE economy.investments SET claimed = TRUE WHERE id = $1",
        row["id"],
    )
    await add_currency(db, user_id, refund)
    await db.execute(
        """
        INSERT INTO economy.transactions (user_id, type, amount, currency, description)
        VALUES ($1, 'invest_withdraw', $2, 'aura', $3)
        """,
        user_id,
        refund,
        f"early withdraw #{row['id']} ({row['name']})",
    )
    return refund


async def fetch_active_investments(
    db,
    user_id: int,
) -> list:
    rows = await db.fetch(
        """
        SELECT * FROM economy.investments
        WHERE user_id = $1 AND NOT claimed
        ORDER BY end_time
        """,
        user_id,
    )
    out = []
    for r in rows:
        d = dict(r)
        if d["end_time"].tzinfo is None:
            d["end_time"] = d["end_time"].replace(tzinfo=timezone.utc)
        out.append(d)
    return out


def format_offer_line(
    key: str,
    data: dict,
    *,
    hot: bool = False,
) -> str:
    risk_name = INVESTMENT_RISK_TIERS.get(
        data.get("risk_tier", "medium"),
        {},
    ).get("name", "Medium Risk")
    duration_days = max(1, data["duration"] // 86400)
    base_payout = int(data["earnings"])
    if hot:
        base_payout = int(base_payout * (1 + HOT_PICK_BONUS))
    profit = base_payout - data["cost"]
    rate_str = per_hour_str(profit, data["duration"])
    hot_tag = " 🔥 **HOT**" if hot else ""
    return (
        f"**{data['name']}**{hot_tag}\n"
        f"-# `{key}` · {risk_name} · {duration_days}d · "
        f"cost **{fmt_short_money(data['cost'])}** → "
        f"payout **{fmt_short_money(base_payout)}** · "
        f"~**{rate_str}** profit"
    )


def format_position_block(
    inv: dict,
) -> str:
    payout_factor = float(inv["payout_factor"]) if inv["payout_factor"] else 1.0
    base = int(inv["earnings"])
    projected = int(base * payout_factor)
    paid = int(inv["cost"])
    end_unix = int(inv["end_time"].timestamp())
    ready = inv["end_time"] <= datetime.now(timezone.utc)
    status = "🟢 ready to claim" if ready else f"matures <t:{end_unix}:R>"

    risk_tier = inv["risk_tier"] if inv["risk_tier"] else "medium"
    risk_name = INVESTMENT_RISK_TIERS.get(risk_tier, {}).get("name", "Medium Risk")
    fail_chance = INVESTMENT_RISK_TIERS.get(risk_tier, {}).get("fail_chance", 0.10)

    extras: list = []
    if inv.get("hot_pick"):
        extras.append("🔥 hot")
    if (
        payout_factor
        > float(INVESTMENT_RISK_TIERS.get(risk_tier, {}).get("earnings_mod", 1.0))
        * (1.0 + HOT_PICK_BONUS)
        + 0.001
    ):
        extras.append("🔄 compounded")
    elif payout_factor > float(
        INVESTMENT_RISK_TIERS.get(risk_tier, {}).get("earnings_mod", 1.0)
    ) + 0.001 and not inv.get("hot_pick"):
        extras.append("🔄 compounded")
    extras_str = (" · " + " · ".join(extras)) if extras else ""

    return (
        f"`#{inv['id']}` **{inv['name']}**{extras_str}\n"
        f"-# Paid **{fmt_short_money(paid)}** → projected **{fmt_short_money(projected)}** "
        f"({payout_factor:.2f}× factor)\n"
        f"-# {risk_name} · {int(fail_chance * 100)}% fail chance · {status}"
    )
