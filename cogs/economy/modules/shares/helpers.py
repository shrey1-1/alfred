# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

from datetime import datetime, timezone
from io import BytesIO

from bot.render import price_chart
from typing import Optional

import discord


from bot.slug.compat import COLORS, EMOJIS
from bot.slug.compat import Context, Embed
from bot.slug.compat import tr

from cogs.economy.helpers import (
    fmt_money,
    fmt_short_money,
    calculate_share_price,
    share_dividend,
)


CHART_BG = "#121214"
CHART_LINE_UP = "#22c55e"
CHART_LINE_DOWN = "#ef4444"
CHART_LINE_FLAT = "#7eb8ff"
CHART_TEXT = "#FAFAFA"
CHART_MUTED = "#8B8D98"


_GUILD_ICON_URL = "https://cdn.discordapp.com/icons/{guild_id}/{icon_hash}.png"


def _icon_url_from_hash(
    guild_id: int,
    icon_hash: Optional[str],
) -> Optional[str]:
    if not icon_hash:
        return None
    return _GUILD_ICON_URL.format(guild_id=guild_id, icon_hash=icon_hash)


async def resolve_guild_identity(
    bot,
    guild_id: int,
) -> tuple[Optional[str], Optional[str], int]:
    guild = bot.get_guild(guild_id)
    if guild is not None:
        return (
            guild.name,
            guild.icon.url if guild.icon else None,
            int(guild.member_count or 0),
        )

    cache = getattr(bot, "guild_cache", None)
    data = None
    if cache is not None:
        try:
            data = await cache.peek(guild_id)
        except Exception:
            data = None
        if data and data.get("member_count") is not None:
            return (
                data.get("name"),
                _icon_url_from_hash(guild_id, data.get("icon")),
                int(data.get("member_count") or 0),
            )

    try:
        fetched = await bot.fetch_guild(guild_id, with_counts=True)
    except (discord.NotFound, discord.Forbidden, discord.HTTPException):
        if data:
            return (
                data.get("name"),
                _icon_url_from_hash(guild_id, data.get("icon")),
                0,
            )
        return None, None, 0

    if cache is not None:
        try:
            await cache.put_async(fetched)
        except Exception:
            pass
    return (
        fetched.name,
        fetched.icon.url if fetched.icon else None,
        int(fetched.approximate_member_count or fetched.member_count or 0),
    )


async def guild_member_count(
    bot,
    guild_id: int,
) -> int:
    _, _, count = await resolve_guild_identity(bot, guild_id)
    return count


def render_price_chart(
    history: list,
    *,
    width: int = 900,
    height: int = 320,
    fallback_price: Optional[float] = None,
) -> Optional[BytesIO]:
    if not history and fallback_price is None:
        return None

    if not history and fallback_price is not None:
        synthetic_now = datetime.now(timezone.utc)
        points = [
            {"price": fallback_price, "recorded_at": synthetic_now},
        ]
    elif len(history) == 1:
        existing = history[0]
        ts = existing["recorded_at"]
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        points = [
            {"price": float(existing["price"]), "recorded_at": ts},
            {"price": float(existing["price"]), "recorded_at": datetime.now(timezone.utc)},
        ]
    else:
        points = list(reversed(history))

    prices = [float(r["price"]) for r in points]
    times = []
    for r in points:
        t = r["recorded_at"]
        if t.tzinfo is None:
            t = t.replace(tzinfo=timezone.utc)
        times.append(t)

    diff = prices[-1] - prices[0]
    if diff > 0:
        line_color = CHART_LINE_UP
    elif diff < 0:
        line_color = CHART_LINE_DOWN
    else:
        line_color = CHART_LINE_FLAT

    if len(times) <= 8:
        labels = [t.strftime("%b %d") for t in times]
    else:
        step = max(1, len(times) // 6)
        labels = [t.strftime("%b %d") if i % step == 0 else "" for i, t in enumerate(times)]

    # Drawn with Pillow (bot/render.py); slug used matplotlib and numpy for this one chart.
    return BytesIO(price_chart(prices, labels, line_color, width, height))


def trend_line(
    history: list,
) -> tuple[str, float]:
    if len(history) < 2:
        return ("", 0.0)
    latest = float(history[0]["price"])
    prev = float(history[1]["price"])
    if prev <= 0:
        return ("", 0.0)
    pct = (latest - prev) / prev * 100
    arrow = "📈" if latest > prev else ("📉" if latest < prev else "➖")
    return (f"{arrow} {pct:+.2f}% since last tick", pct)


def trend_window(
    history: list,
    *,
    n: int,
) -> tuple[str, float]:
    if not history or len(history) < 2:
        return ("", 0.0)
    latest = float(history[0]["price"])
    older = float(history[min(len(history) - 1, n - 1)]["price"])
    if older <= 0:
        return ("", 0.0)
    pct = (latest - older) / older * 100
    return (f"{pct:+.2f}%", pct)


async def fetch_history(
    db,
    guild_id: int,
    *,
    limit: int = 30,
) -> list:
    rows = await db.fetch(
        """
        SELECT price, recorded_at
        FROM economy.share_history
        WHERE guild_id = $1
        ORDER BY recorded_at DESC
        LIMIT $2
        """,
        guild_id,
        limit,
    )
    return [dict(r) for r in rows]


async def fetch_listing(
    db,
    guild_id: int,
):
    row = await db.fetchrow(
        "SELECT * FROM economy.guild_shares WHERE guild_id = $1",
        guild_id,
    )
    return dict(row) if row else None


async def fetch_user_position(
    db,
    user_id: int,
    guild_id: int,
):
    row = await db.fetchrow(
        "SELECT * FROM economy.user_shares WHERE user_id = $1 AND guild_id = $2",
        user_id,
        guild_id,
    )
    return dict(row) if row else None


def compute_pnl(
    avg_price: float,
    current_price: float,
    shares: int,
) -> tuple[int, int, float]:
    invested = int(avg_price * shares)
    current = int(current_price * shares)
    pnl = current - invested
    pct = ((current_price - avg_price) / avg_price * 100) if avg_price > 0 else 0.0
    return invested, current, pct


async def build_info_payload(
    *,
    listing: dict,
    member_count: int,
    history: list,
    user_position: Optional[dict],
    bot,
    locale: str = "en",
) -> tuple[Embed, Optional[discord.File]]:
    price = calculate_share_price(
        listing["base_price"],
        listing["total_bought"],
        listing["total_sold"],
        member_count,
    )
    supply = max(0, listing["total_bought"] - listing["total_sold"])
    market_cap = int(price * supply) if supply > 0 else 0

    last_label, last_pct = trend_line(history)
    week_label, _ = trend_window(history, n=min(7, len(history)))
    month_label, _ = trend_window(history, n=min(30, len(history)))

    guild_name, icon_url, _ = await resolve_guild_identity(bot, listing["guild_id"])
    name = listing.get("share_name") or guild_name or "Unknown share"

    color = COLORS.NEUTRAL
    if last_pct > 0:
        color = COLORS.APPROVE
    elif last_pct < 0:
        color = COLORS.DENY

    share_e = EMOJIS.ECONOMY.SHARE or "📊"
    cash_e = EMOJIS.ECONOMY.CASH or "💵"
    money_e = EMOJIS.ECONOMY.MONEY or "💰"
    bank_e = EMOJIS.ECONOMY.BANK or "🏛️"

    em = Embed(color=color)
    em.set_author(
        name=await tr("cogs.shares.info.embed_author", locale=locale, name=name),
        icon_url=icon_url,
    )
    em.title = await tr("cogs.shares.info.embed_title", locale=locale, share_e=share_e, name=name)
    if icon_url:
        em.set_thumbnail(url=icon_url)

    desc_lines: list = []
    desc_lines.append(
        listing.get("description") or await tr("cogs.shares.info.no_description", locale=locale)
    )
    desc_lines.append("")
    desc_lines.append(
        await tr("cogs.shares.info.price_per_share", locale=locale, cash_e=cash_e, price=int(price))
        + (f"  ·  {last_label}" if last_label else "")
    )
    em.description = "\n".join(desc_lines)

    em.add_field(
        name=await tr("cogs.shares.info.field_price", locale=locale, cash_e=cash_e),
        value=f"```ansi\n\x1b[1;32m${int(price):,}\x1b[0m\n```",
        inline=True,
    )
    em.add_field(
        name=await tr("cogs.shares.info.field_cap", locale=locale, share_e=share_e),
        value=f"```\n{fmt_short_money(market_cap)}\n```",
        inline=True,
    )
    em.add_field(
        name=await tr("cogs.shares.info.field_supply", locale=locale),
        value=f"```\n{supply:,}\n```",
        inline=True,
    )
    em.add_field(
        name=await tr("cogs.shares.info.field_base", locale=locale, bank_e=bank_e),
        value=f"```\n${int(listing['base_price']):,}\n```",
        inline=True,
    )
    em.add_field(
        name=await tr("cogs.shares.info.field_yield", locale=locale),
        value=f"```\n{float(listing['dividend_rate']) * 100:.2f}%\n```",
        inline=True,
    )
    em.add_field(
        name=await tr("cogs.shares.info.field_members", locale=locale),
        value=f"```\n{member_count:,}\n```",
        inline=True,
    )

    if week_label or month_label:
        change_value_lines = []
        if week_label:
            change_value_lines.append(f"7-tick: **{week_label}**")
        if month_label:
            change_value_lines.append(f"30-tick: **{month_label}**")
        em.add_field(
            name=await tr("cogs.shares.info.field_trends", locale=locale),
            value="\n".join(change_value_lines),
            inline=False,
        )

    if user_position and user_position["shares"] > 0:
        invested, current, pct = compute_pnl(
            float(user_position["avg_price"]),
            price,
            int(user_position["shares"]),
        )
        pnl = current - invested
        pnl_arrow = "🟢" if pnl >= 0 else "🔴"
        em.add_field(
            name=await tr("cogs.shares.info.field_your_position", locale=locale),
            value=(
                f"**{user_position['shares']:,}** shares · "
                f"avg buy **${int(user_position['avg_price']):,}**\n"
                f"Invested **{fmt_money(invested)}** → "
                f"current **{fmt_money(current)}** · "
                f"{pnl_arrow} **{pct:+.2f}%** (P&L {fmt_money(pnl)})"
            ),
            inline=False,
        )
    else:
        em.add_field(
            name=await tr("cogs.shares.info.field_your_position", locale=locale),
            value=await tr("cogs.shares.info.no_position", locale=locale),
            inline=False,
        )

    chart_buf = render_price_chart(history, fallback_price=price)
    file: Optional[discord.File] = None
    if chart_buf is not None:
        file = discord.File(chart_buf, filename="share_chart.png")
        em.set_image(url="attachment://share_chart.png")

    history_note = await tr("cogs.shares.info.ticks_recorded", locale=locale, count=len(history))
    if len(history) < 2:
        history_note += await tr("cogs.shares.info.chart_filling", locale=locale)
    em.set_footer(text=f"guild_id: {listing['guild_id']} · {history_note}")
    return em, file


async def build_portfolio_embed(
    *,
    user,
    holdings: list,
    bot,
    locale: str = "en",
) -> Embed:
    em = Embed(color=COLORS.NEUTRAL)
    em.set_author(
        name=await tr("cogs.shares.portfolio.embed_author", locale=locale, user=user.display_name),
        icon_url=user.display_avatar.url,
    )
    if not holdings:
        em.description = await tr("cogs.shares.portfolio.empty", locale=locale)
        return em

    total_invested = 0
    total_current = 0
    lines = []
    for h in holdings:
        listing = h.get("listing")
        guild_name, _, mc = await resolve_guild_identity(bot, h["guild_id"])
        if not listing:
            continue
        price = calculate_share_price(
            listing["base_price"],
            listing["total_bought"],
            listing["total_sold"],
            mc,
        )
        invested, current, pct = compute_pnl(
            float(h["avg_price"]),
            price,
            int(h["shares"]),
        )
        total_invested += invested
        total_current += current
        arrow = "🟢" if current >= invested else "🔴"
        name = listing.get("share_name") or guild_name or f"Guild {h['guild_id']}"
        lines.append(
            f"{arrow} **{name}** — **{h['shares']:,}** shares\n"
            f"-# avg ${int(h['avg_price']):,} · now ${int(price):,} · "
            f"{fmt_short_money(invested)} → {fmt_short_money(current)} ({pct:+.2f}%)"
        )

    em.description = "\n\n".join(lines)
    pnl = total_current - total_invested
    pct_total = (
        ((total_current - total_invested) / total_invested * 100) if total_invested > 0 else 0.0
    )

    em.add_field(
        name=await tr("cogs.shares.portfolio.field_invested", locale=locale),
        value=f"```\n{fmt_money(total_invested)}\n```",
        inline=True,
    )
    em.add_field(
        name=await tr("cogs.shares.portfolio.field_current_value", locale=locale),
        value=f"```\n{fmt_money(total_current)}\n```",
        inline=True,
    )
    color_seq = "\x1b[1;32m" if pnl >= 0 else "\x1b[1;31m"
    sign = "+" if pnl >= 0 else ""
    em.add_field(
        name=await tr(
            "cogs.shares.portfolio.field_pnl", locale=locale, pct_total=f"{pct_total:+.2f}"
        ),
        value=f"```ansi\n{color_seq}{sign}{fmt_money(pnl)}\x1b[0m\n```",
        inline=True,
    )
    return em


async def build_market_embed(
    *,
    listings: list,
    bot,
    prefix: str = ",",
    locale: str = "en",
) -> Embed:
    share_e = EMOJIS.ECONOMY.SHARE or "📊"
    cash_e = EMOJIS.ECONOMY.CASH or "💵"
    em = Embed(color=COLORS.NEUTRAL)
    share_pe = discord.PartialEmoji.from_str(share_e) if share_e.startswith("<") else None
    em.set_author(
        name=await tr("cogs.shares.market.embed_author", locale=locale),
        icon_url=share_pe.url if (share_pe and share_pe.id) else None,
    )
    if not listings:
        em.description = await tr("cogs.shares.market.no_listings", locale=locale)
        return em

    medals = ["🥇", "🥈", "🥉"]
    lines = []
    total_cap = 0
    for i, row in enumerate(listings):
        guild_name, _, mc = await resolve_guild_identity(bot, row["guild_id"])
        price = calculate_share_price(
            row["base_price"],
            row["total_bought"],
            row["total_sold"],
            mc,
        )
        supply = max(0, row["total_bought"] - row["total_sold"])
        market_cap = int(price * supply) if supply > 0 else 0
        total_cap += market_cap
        name = row.get("share_name") or guild_name or f"Guild {row['guild_id']}"
        medal = medals[i] if i < 3 else f"`#{i + 1}`"
        lines.append(
            f"{medal} **{name}** — {cash_e} **${int(price):,}**\n"
            f"-# `{row['guild_id']}` · supply **{supply:,}** · "
            f"cap **{fmt_short_money(market_cap)}** · "
            f"members **{mc:,}**"
        )

    em.description = "\n\n".join(lines)
    em.add_field(
        name=await tr("cogs.shares.market.field_listings", locale=locale),
        value=f"```\n{len(listings)}\n```",
        inline=True,
    )
    em.add_field(
        name=await tr("cogs.shares.market.field_combined_cap", locale=locale, share_e=share_e),
        value=f"```\n{fmt_short_money(total_cap)}\n```",
        inline=True,
    )
    em.set_footer(text=await tr("cogs.shares.market.footer", locale=locale, prefix=prefix))
    return em


# slug read a holding and then wrote absolute values (shares = old + n), so two trades on
# the same holding at once could create or lose shares and money. These do it in one
# statement each.
async def add_shares(conn, user_id: int, guild_id: int, amount: int, price) -> None:
    """Add shares and move the average buy price, atomically."""
    await conn.execute(
        """INSERT INTO economy.user_shares (user_id, guild_id, shares, avg_price)
           VALUES ($1, $2, $3, $4)
           ON CONFLICT (user_id, guild_id) DO UPDATE SET
               avg_price = (economy.user_shares.avg_price * economy.user_shares.shares
                            + EXCLUDED.avg_price * EXCLUDED.shares)
                           / NULLIF(economy.user_shares.shares + EXCLUDED.shares, 0),
               shares = economy.user_shares.shares + EXCLUDED.shares""",
        user_id,
        guild_id,
        amount,
        price,
    )


async def take_shares(conn, user_id: int, guild_id: int, amount: int) -> bool:
    """Remove `amount` shares if the holding has them; False (and no change) if not."""
    left = await conn.fetchval(
        """UPDATE economy.user_shares SET shares = shares - $3
           WHERE user_id = $1 AND guild_id = $2 AND shares >= $3
           RETURNING shares""",
        user_id,
        guild_id,
        amount,
    )
    if left is None:
        return False
    if left <= 0:
        await conn.execute(
            "DELETE FROM economy.user_shares WHERE user_id = $1 AND guild_id = $2 AND shares <= 0",
            user_id,
            guild_id,
        )
    return True
