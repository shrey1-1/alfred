# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

from typing import Optional

import discord

from cogs.economy.modules._header import *
from cogs.economy.modules._base import BaseEcoMixin


REP_TIERS = (
    (-50, "Outlaw", COLORS.DENY),
    (-10, "Suspicious", COLORS.WARN),
    (0, "Neutral", COLORS.NEUTRAL),
    (10, "Trusted", COLORS.NEUTRAL),
    (50, "Respected", COLORS.APPROVE),
    (200, "Pillar", COLORS.APPROVE),
)


def rep_tier(value: int) -> tuple[str, int]:
    name, color = REP_TIERS[2][1], REP_TIERS[2][2]
    for threshold, label, c in REP_TIERS:
        if value >= threshold:
            name, color = label, c
    return name, color


async def get_rep(db, user_id: int) -> int:
    val = await db.fetchval(
        "SELECT rep FROM economy.user_rep WHERE user_id = $1",
        user_id,
    )
    return int(val or 0)


async def bump_rep(db, user_id: int, delta: int) -> int:
    row = await db.fetchrow(
        """
        INSERT INTO economy.user_rep (user_id, rep, last_change_at)
        VALUES ($1, $2, NOW())
        ON CONFLICT (user_id) DO UPDATE
            SET rep = economy.user_rep.rep + EXCLUDED.rep,
                last_change_at = NOW()
        RETURNING rep
        """,
        user_id,
        delta,
    )
    return int(row["rep"]) if row else 0


class ReputationMixin(BaseEcoMixin):
    @command(
        name="reputation",
        description="View your or someone else's reputation.",
        brief="@user",
    )
    async def rep_view(self, ctx: Context, member: Optional[discord.Member] = None) -> None:
        target = member or ctx.author
        rep = await get_rep(self.bot.db, target.id)
        label, color = rep_tier(rep)

        em = Embed(color=color)
        em.set_author(
            name=await ctx.tr("cogs.eco.reputation.view.author", user_name=target.display_name),
            icon_url=getattr(target.display_avatar, "url", None),
        )
        em.description = await ctx.tr(
            "cogs.eco.reputation.view.description",
            standing=label,
            reputation=f"{rep:+d}",
        )
        await ctx.send(embed=em)
