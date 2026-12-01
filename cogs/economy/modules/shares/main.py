# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

from cogs.economy.modules._header import *
from cogs.economy.modules._base import BaseEcoMixin
from bot.slug.compat import format_timespan
from cogs.economy.helpers import claim_cooldown
from cogs.economy.modules.shares.helpers import (
    add_shares,
    take_shares,
    fetch_listing,
    fetch_history,
    fetch_user_position,
    build_info_payload,
    build_portfolio_embed,
    build_market_embed,
    guild_member_count,
)


class SharesMixin(BaseEcoMixin):
    @hybrid_group(
        name="shares",
        description="View available guild shares.",
        brief="shares",
        aliases=["stock", "stocks", "share"],
        invoke_without_command=True,
    )
    async def shares(
        self,
        ctx: Context,
    ):
        rows = await self.bot.db.fetch("SELECT * FROM economy.guild_shares WHERE listed = TRUE")
        counts: dict[int, int] = {}
        for r in rows:
            counts[r["guild_id"]] = await guild_member_count(
                self.bot,
                r["guild_id"],
            )
        rows = sorted(
            rows,
            key=lambda r: calculate_share_price(
                r["base_price"],
                r["total_bought"],
                r["total_sold"],
                counts.get(r["guild_id"], 0),
            ),
            reverse=True,
        )[:15]
        if not rows:
            up_e = EMOJIS.ECONOMY.GAMBLING_UP or "📈"
            return await ctx.neutral(
                await ctx.tr(
                    "cogs.shares.command_shares.no_listings", up_e=up_e, prefix=ctx.clean_prefix
                )
            )
        em = await build_market_embed(
            listings=[dict(r) for r in rows],
            bot=self.bot,
            prefix=ctx.clean_prefix,
            locale=await ctx.get_locale(),
        )
        await ctx.send(embed=em)

    @shares.command(
        name="info",
        description="View detailed info about a guild's shares (with chart).",
        brief="123456789",
    )
    async def shares_info(
        self,
        ctx: Context,
        guild_id: Optional[int] = None,
    ):
        db = self.bot.db
        gid = guild_id or (ctx.guild.id if ctx.guild else None)
        if not gid:
            return await ctx.warn(await ctx.tr("cogs.shares.error.no_guild_id"))

        listing = await fetch_listing(db, gid)
        if not listing:
            return await ctx.warn(await ctx.tr("cogs.shares.error.no_shares_listed"))

        guild = self.bot.get_guild(gid)
        member_count = await guild_member_count(self.bot, gid)
        history = await fetch_history(db, gid, limit=30)
        user_pos = await fetch_user_position(db, ctx.author.id, gid)

        em, chart_file = await build_info_payload(
            listing=listing,
            member_count=member_count,
            history=history,
            user_position=user_pos,
            bot=self.bot,
            locale=await ctx.get_locale(),
        )
        if chart_file is not None:
            await ctx.send(embed=em, file=chart_file)
        else:
            await ctx.send(embed=em)

    @shares.command(
        name="buy",
        description="Buy shares of a guild.",
        brief="5 123456789",
    )
    async def shares_buy(
        self,
        ctx: Context,
        amount: int = 1,
        guild_id: Optional[int] = None,
    ):
        if amount <= 0:
            return await ctx.warn(await ctx.tr("cogs.shares.error.amount_positive"))
        if amount > SHARE_PER_TRADE_CAP:
            return await ctx.warn(
                await ctx.tr(
                    "cogs.shares.buy.trade_cap_exceeded",
                    SHARE_PER_TRADE_CAP=f"{SHARE_PER_TRADE_CAP:,}",
                )
            )
        db = self.bot.db
        gid = guild_id or (ctx.guild.id if ctx.guild else None)
        if not gid:
            return await ctx.warn(await ctx.tr("cogs.shares.error.no_guild_id"))

        cd_key = f"eco:share_buy_cd:{ctx.author.id}:{gid}"
        cd_left = await self.bot.redis.ttl(cd_key)
        if cd_left and cd_left > 0:
            mins, secs = divmod(int(cd_left), 60)
            return await ctx.warn(
                await ctx.tr("cogs.shares.buy.cooldown_active", gid=gid, mins=mins, secs=secs)
            )

        row = await db.fetchrow(
            "SELECT * FROM economy.guild_shares WHERE guild_id = $1 AND listed = TRUE",
            gid,
        )
        if not row:
            return await ctx.warn(await ctx.tr("cogs.shares.buy.not_listed"))

        guild = self.bot.get_guild(gid)
        mc = await guild_member_count(self.bot, gid)
        existing = await db.fetchrow(
            "SELECT * FROM economy.user_shares WHERE user_id = $1 AND guild_id = $2",
            ctx.author.id,
            gid,
        )
        held = int(existing["shares"]) if existing else 0
        if held + amount > SHARE_PER_USER_CAP:
            allowed = max(0, SHARE_PER_USER_CAP - held)
            return await ctx.warn(
                await ctx.tr(
                    "cogs.shares.buy.user_cap_guild",
                    SHARE_PER_USER_CAP=f"{SHARE_PER_USER_CAP:,}",
                    held=f"{held:,}",
                    allowed=f"{allowed:,}",
                )
            )
        global_held = (
            await db.fetchval(
                "SELECT COALESCE(SUM(shares), 0) FROM economy.user_shares WHERE user_id = $1",
                ctx.author.id,
            )
            or 0
        )
        global_open = (
            await db.fetchval(
                "SELECT COALESCE(SUM(remaining), 0) FROM economy.share_orders WHERE user_id = $1 AND side = 'buy' AND status = 'open'",
                ctx.author.id,
            )
            or 0
        )
        if global_held + global_open + amount > SHARE_PER_USER_GLOBAL_CAP:
            remaining = max(0, SHARE_PER_USER_GLOBAL_CAP - global_held - global_open)
            return await ctx.warn(
                await ctx.tr(
                    "cogs.shares.buy.user_cap_global",
                    SHARE_PER_USER_GLOBAL_CAP=f"{SHARE_PER_USER_GLOBAL_CAP:,}",
                    global_held=f"{global_held:,}",
                    global_open=f"{global_open:,}",
                    remaining=f"{remaining:,}",
                )
            )
        price = buy_share_price(
            row["base_price"],
            row["total_bought"] + amount,
            row["total_sold"],
            mc,
        )
        total_cost = int(price * amount)
        ticker = row["share_name"] or (guild.name if guild else f"Guild {gid}")

        ok = await self._confirm_spend(
            ctx,
            cost=total_cost,
            title=await ctx.tr(
                "cogs.shares.buy.confirm_title", amount=f"{amount:,}", ticker=ticker
            ),
            details=await ctx.tr("cogs.shares.buy.confirm_details", price=f"{int(price):,}"),
        )
        if not ok:
            return

        async with db.acquire() as conn:
            async with conn.transaction():
                if not await remove_currency(conn, ctx.author.id, total_cost):
                    return await ctx.warn(
                        await ctx.tr(
                            "cogs.shares.buy.insufficient_funds",
                            total_cost=fmt_money(total_cost),
                            amount=amount,
                        )
                    )

                await add_shares(conn, ctx.author.id, gid, amount, price)
                await conn.execute(
                    "UPDATE economy.guild_shares SET total_bought = total_bought + $2 WHERE guild_id = $1",
                    gid,
                    amount,
                )
                await conn.execute(
                    "INSERT INTO economy.share_trades (user_id, guild_id, action, shares, price, total) VALUES ($1, $2, 'buy', $3, $4, $5)",
                    ctx.author.id,
                    gid,
                    amount,
                    price,
                    total_cost,
                )
                await conn.execute(
                    "INSERT INTO economy.share_history (guild_id, price) VALUES ($1, $2)",
                    gid,
                    price,
                )
                await update_quest_progress(conn, ctx.author.id, "trade_share")
        await self.bot.redis.set(cd_key, "1", ex=SHARE_BUY_COOLDOWN_S)
        up_e = EMOJIS.ECONOMY.GAMBLING_UP or "📈"
        await ctx.approve(
            await ctx.tr(
                "cogs.shares.buy.success",
                up_e=up_e,
                amount=f"{amount:,}",
                ticker=ticker,
                total_cost=fmt_money(total_cost),
            )
        )

    @shares.command(
        name="sell",
        description="Sell shares of a guild.",
        brief="5 123456789",
    )
    async def shares_sell(
        self,
        ctx: Context,
        amount: int = 1,
        guild_id: Optional[int] = None,
    ):
        if amount <= 0:
            return await ctx.warn(await ctx.tr("cogs.shares.sell.amount_positive"))
        if amount > SHARE_PER_TRADE_CAP:
            return await ctx.warn(
                await ctx.tr(
                    "cogs.shares.sell.trade_cap_exceeded",
                    SHARE_PER_TRADE_CAP=f"{SHARE_PER_TRADE_CAP:,}",
                )
            )
        db = self.bot.db
        gid = guild_id or (ctx.guild.id if ctx.guild else None)
        if not gid:
            return await ctx.warn(await ctx.tr("cogs.shares.error.no_guild_id"))

        position = await db.fetchrow(
            "SELECT * FROM economy.user_shares WHERE user_id = $1 AND guild_id = $2",
            ctx.author.id,
            gid,
        )
        if not position or position["shares"] < amount:
            return await ctx.warn(await ctx.tr("cogs.shares.sell.insufficient_shares"))

        listing = await db.fetchrow(
            "SELECT * FROM economy.guild_shares WHERE guild_id = $1",
            gid,
        )
        guild = self.bot.get_guild(gid)
        mc = await guild_member_count(self.bot, gid)
        price = sell_share_price(
            listing["base_price"],
            listing["total_bought"],
            listing["total_sold"] + amount,
            mc,
        )
        gross_payout = int(price * amount)
        cost_basis = int(position["avg_price"] * amount)
        profit = gross_payout - cost_basis
        tax = int(profit * SHARE_SELL_TAX) if profit > 0 else 0
        total_payout = gross_payout - tax

        from cogs.economy.helpers import adjust_luck

        if profit > 0:
            await adjust_luck(
                self.bot.redis, ctx.author.id, +min(2.0, profit / max(cost_basis, 1) * 4)
            )
        elif profit < 0:
            await adjust_luck(
                self.bot.redis, ctx.author.id, -min(1.5, -profit / max(cost_basis, 1) * 3)
            )

        # Take the shares first and pay only if that worked, in one transaction (slug paid
        # out, then wrote shares = old - n, so two sells at once both got paid).
        async with db.acquire() as conn, conn.transaction():
            if not await take_shares(conn, ctx.author.id, gid, amount):
                return await ctx.warn(await ctx.tr("cogs.shares.sell.insufficient_shares"))
            await add_currency(conn, ctx.author.id, total_payout)
        await db.execute(
            "UPDATE economy.guild_shares SET total_sold = total_sold + $2 WHERE guild_id = $1",
            gid,
            amount,
        )
        await db.execute(
            "INSERT INTO economy.share_trades (user_id, guild_id, action, shares, price, total) VALUES ($1, $2, 'sell', $3, $4, $5)",
            ctx.author.id,
            gid,
            amount,
            price,
            total_payout,
        )
        await db.execute(
            "INSERT INTO economy.share_history (guild_id, price) VALUES ($1, $2)",
            gid,
            price,
        )
        await update_quest_progress(db, ctx.author.id, "trade_share")

        ticker = listing["share_name"] or (guild.name if guild else f"Guild {gid}")
        up_e = EMOJIS.ECONOMY.GAMBLING_UP or "📈"
        down_e = EMOJIS.ECONOMY.GAMBLING_DOWN or "📉"
        net_profit = total_payout - cost_basis
        sign = (
            await ctx.tr("cogs.shares.sell.profit_label", up_e=up_e)
            if net_profit >= 0
            else await ctx.tr("cogs.shares.sell.loss_label", down_e=down_e)
        )
        tax_line = f" (tax: **{fmt_money(tax)}**)" if tax > 0 else ""
        await ctx.approve(
            await ctx.tr(
                "cogs.shares.sell.success",
                amount=f"{amount:,}",
                ticker=ticker,
                total_payout=fmt_money(total_payout),
                tax_line=tax_line,
                sign=sign,
                net_profit=fmt_money(abs(net_profit)),
            )
        )

    @shares.command(
        name="portfolio",
        description="View your share portfolio.",
        brief="@wanderer",
        aliases=["holdings", "folio"],
    )
    async def shares_portfolio(
        self,
        ctx: Context,
        member: Optional[discord.Member] = None,
    ):
        target = member or ctx.author
        db = self.bot.db
        rows = await db.fetch(
            "SELECT * FROM economy.user_shares WHERE user_id = $1 ORDER BY shares DESC",
            target.id,
        )
        holdings: list = []
        for h in rows:
            listing = await fetch_listing(db, h["guild_id"])
            if not listing:
                continue
            entry = dict(h)
            entry["listing"] = listing
            holdings.append(entry)

        em = await build_portfolio_embed(
            user=target, holdings=holdings, bot=self.bot, locale=await ctx.get_locale()
        )
        await ctx.send(embed=em)

    @shares.command(
        name="dividend",
        description="Claim your share dividends.",
        brief="dividend",
        aliases=["div"],
    )
    async def shares_dividend(
        self,
        ctx: Context,
    ):
        db = self.bot.db
        holdings = await db.fetch(
            "SELECT * FROM economy.user_shares WHERE user_id = $1",
            ctx.author.id,
        )
        if not holdings:
            return await ctx.warn(await ctx.tr("cogs.shares.dividend.no_shares"))
        total_div = 0
        lines = []
        for h in holdings:
            listing = await fetch_listing(db, h["guild_id"])
            if not listing:
                continue
            guild = self.bot.get_guild(h["guild_id"])
            mc = await guild_member_count(self.bot, h["guild_id"])
            price = calculate_share_price(
                listing["base_price"],
                listing["total_bought"],
                listing["total_sold"],
                mc,
            )
            div = int(h["shares"] * price * listing["dividend_rate"])
            if div > 0:
                total_div += div
                ticker = listing.get("share_name") or (guild.name if guild else str(h["guild_id"]))
                lines.append(f"• **{ticker}** — {fmt_money(div)}")
        if total_div <= 0:
            return await ctx.neutral(await ctx.tr("cogs.shares.dividend.none_available"))
        # Once a day. slug paid out on every claim, so it could be repeated for unlimited
        # money; the claim is atomic so two at once can't both pay.
        if left := await claim_cooldown(db, ctx.author.id, "dividend"):
            return await ctx.warn(
                f"You've claimed today's dividends. Try again in {format_timespan(left)}."
            )
        await add_currency(db, ctx.author.id, total_div)
        money_e = EMOJIS.ECONOMY.MONEY or "💰"
        await ctx.approve(
            await ctx.tr(
                "cogs.shares.dividend.claimed",
                money_e=money_e,
                total_div=fmt_money(total_div),
                lines="\n".join(lines),
            )
        )

    @shares.command(
        name="history",
        description="View price history for a guild's shares.",
        brief="123456789",
    )
    async def shares_history(
        self,
        ctx: Context,
        guild_id: Optional[int] = None,
    ):
        db = self.bot.db
        gid = guild_id or (ctx.guild.id if ctx.guild else None)
        if not gid:
            return await ctx.warn(await ctx.tr("cogs.shares.history.no_guild_id"))

        listing = await fetch_listing(db, gid)
        if not listing:
            return await ctx.warn(await ctx.tr("cogs.shares.history.no_shares_listed"))

        guild = self.bot.get_guild(gid)
        mc = await guild_member_count(self.bot, gid)
        history = await fetch_history(db, gid, limit=30)
        user_pos = await fetch_user_position(db, ctx.author.id, gid)

        em, chart_file = await build_info_payload(
            listing=listing,
            member_count=mc,
            history=history,
            user_position=user_pos,
            bot=self.bot,
            locale=await ctx.get_locale(),
        )
        em.set_author(
            name=await ctx.tr(
                "cogs.shares.history.author",
                ticker=listing.get("share_name")
                or await ctx.tr("cogs.shares.history.share_fallback"),
            )
        )
        if chart_file is not None:
            await ctx.send(embed=em, file=chart_file)
        else:
            await ctx.send(embed=em)

    @shares.command(
        name="trades",
        description="View recent share trades.",
        brief="@wanderer",
    )
    async def shares_trades(
        self,
        ctx: Context,
        member: Optional[discord.Member] = None,
    ):
        target = member or ctx.author
        db = self.bot.db
        rows = await db.fetch(
            "SELECT * FROM economy.share_trades WHERE user_id = $1 ORDER BY traded_at DESC LIMIT 10",
            target.id,
        )
        if not rows:
            return await ctx.neutral(await ctx.tr("cogs.shares.trades.none_found"))
        lines = []
        for r in rows:
            action = (
                await ctx.tr("cogs.shares.trades.action_buy")
                if r["action"] == "buy"
                else await ctx.tr("cogs.shares.trades.action_sell")
            )
            guild = self.bot.get_guild(r["guild_id"])
            ticker = guild.name[:12] if guild else str(r["guild_id"])
            ts = int(r["traded_at"].timestamp())
            lines.append(
                f"{action} **{ticker}** — {r['shares']}× @ ${int(r['price']):,} = "
                f"{fmt_money(r['total'])} · <t:{ts}:R>"
            )
        em = Embed(color=COLORS.NEUTRAL)
        em.set_author(
            name=await ctx.tr("cogs.shares.trades.author", name=target.display_name),
            icon_url=target.display_avatar.url,
        )
        em.description = "\n".join(lines)
        await ctx.send(embed=em)

    @shares.command(
        name="top",
        description="View top shareholders for a guild.",
        brief="123456789",
    )
    async def shares_top(
        self,
        ctx: Context,
        guild_id: Optional[int] = None,
    ):
        db = self.bot.db
        gid = guild_id or (ctx.guild.id if ctx.guild else None)
        if not gid:
            return await ctx.warn(await ctx.tr("cogs.shares.top.no_guild_id"))
        rows = await db.fetch(
            "SELECT * FROM economy.user_shares WHERE guild_id = $1 ORDER BY shares DESC LIMIT 10",
            gid,
        )
        if not rows:
            return await ctx.neutral(await ctx.tr("cogs.shares.top.none_found"))
        listing = await fetch_listing(db, gid)
        ticker = listing.get("share_name") if listing else str(gid)
        medals = ["🥇", "🥈", "🥉"]
        lines = []
        for i, r in enumerate(rows):
            cached = await self.bot.user_cache.get(r["user_id"])
            display = (
                cached.get("global_name") or cached.get("name")
                if cached
                else f"User {r['user_id']}"
            )
            medal = medals[i] if i < 3 else f"`#{i + 1}`"
            lines.append(f"{medal} **{display}** — {r['shares']:,} shares")
        em = Embed(color=COLORS.NEUTRAL)
        em.set_author(name=await ctx.tr("cogs.shares.top.author", ticker=ticker))
        em.description = "\n".join(lines)
        await ctx.send(embed=em)

    @shares.command(
        name="list",
        description="List your server's shares on the market.",
        brief="100 CYPH",
    )
    @FakePerms("manage_guild")
    async def shares_list_cmd(
        self,
        ctx: Context,
        base_price: int = 100,
        name: Optional[str] = None,
    ):
        db = self.bot.db
        existing = await db.fetchrow(
            "SELECT * FROM economy.guild_shares WHERE guild_id = $1",
            ctx.guild.id,
        )
        if existing and existing["listed"]:
            return await ctx.warn(await ctx.tr("cogs.shares.list.already_listed"))
        ticker = (name or ctx.guild.name)[:8].upper()
        if existing:
            await db.execute(
                "UPDATE economy.guild_shares SET listed = TRUE, base_price = $2, share_name = $3, listed_at = NOW() WHERE guild_id = $1",
                ctx.guild.id,
                float(base_price),
                ticker,
            )
        else:
            await db.execute(
                "INSERT INTO economy.guild_shares (guild_id, base_price, share_name, listed, listed_at) VALUES ($1, $2, $3, TRUE, NOW())",
                ctx.guild.id,
                float(base_price),
                ticker,
            )
        mc = ctx.guild.member_count or 0
        seed_price = calculate_share_price(float(base_price), 0, 0, mc)
        await db.execute(
            "INSERT INTO economy.share_history (guild_id, price) VALUES ($1, $2)",
            ctx.guild.id,
            seed_price,
        )
        up_e = EMOJIS.ECONOMY.GAMBLING_UP or "📈"
        await ctx.approve(
            await ctx.tr(
                "cogs.shares.list.success",
                up_e=up_e,
                ticker=ticker,
                base_price=fmt_money(base_price),
            )
        )

    @shares.command(
        name="delist",
        description="Remove your server's shares from the market.",
        brief="delist",
    )
    @FakePerms("manage_guild")
    async def shares_delist(
        self,
        ctx: Context,
    ):
        result = await self.bot.db.execute(
            "UPDATE economy.guild_shares SET listed = FALSE WHERE guild_id = $1 AND listed = TRUE",
            ctx.guild.id,
        )
        if "UPDATE 0" in result:
            return await ctx.warn(await ctx.tr("cogs.shares.delist.not_listed"))
        down_e = EMOJIS.ECONOMY.GAMBLING_DOWN or "📉"
        await ctx.approve(await ctx.tr("cogs.shares.delist.success", down_e=down_e))

    @shares.command(
        name="setdesc",
        description="Set a description for your server's shares.",
        brief="The best server ever!",
    )
    @FakePerms("manage_guild")
    async def shares_setdesc(
        self,
        ctx: Context,
        *,
        description: str,
    ):
        await self.bot.db.execute(
            "UPDATE economy.guild_shares SET description = $2 WHERE guild_id = $1",
            ctx.guild.id,
            description[:500],
        )
        await ctx.approve(await ctx.tr("cogs.shares.setdesc.success"))

    @shares.command(
        name="setrate",
        description="Set dividend rate (0.001 – 0.01).",
        brief="0.005",
    )
    @FakePerms("manage_guild")
    async def shares_setrate(
        self,
        ctx: Context,
        rate: float,
    ):
        if not 0.001 <= rate <= 0.01:
            return await ctx.warn(await ctx.tr("cogs.shares.setrate.invalid_range"))
        await self.bot.db.execute(
            "UPDATE economy.guild_shares SET dividend_rate = $2 WHERE guild_id = $1",
            ctx.guild.id,
            rate,
        )
        await ctx.approve(await ctx.tr("cogs.shares.setrate.success", rate=f"{rate * 100:.2f}"))

    @shares.command(
        name="rename",
        description="Rename your server's share ticker.",
        brief="CYPH",
    )
    @FakePerms("manage_guild")
    async def shares_rename(
        self,
        ctx: Context,
        *,
        name: str,
    ):
        if len(name) > 8:
            return await ctx.warn(await ctx.tr("cogs.shares.rename.too_long"))
        await self.bot.db.execute(
            "UPDATE economy.guild_shares SET share_name = $2 WHERE guild_id = $1",
            ctx.guild.id,
            name.upper(),
        )
        await ctx.approve(await ctx.tr("cogs.shares.rename.success", name=name.upper()))

    @shares.command(
        name="setprice",
        description="Set base price for shares.",
        brief="500",
    )
    @FakePerms("manage_guild")
    async def shares_setprice(
        self,
        ctx: Context,
        price: int,
    ):
        if price < 10 or price > 100000:
            return await ctx.warn(await ctx.tr("cogs.shares.setprice.invalid_range"))
        await self.bot.db.execute(
            "UPDATE economy.guild_shares SET base_price = $2 WHERE guild_id = $1",
            ctx.guild.id,
            float(price),
        )
        await ctx.approve(await ctx.tr("cogs.shares.setprice.success", price=fmt_money(price)))

    ORDER_TTL_HOURS = 24

    async def _match_orders(
        self,
        gid: int,
        new_id: int,
    ) -> list[dict]:
        """Match the just-inserted order against the resting book.

        Walks crossing orders best-price-first, executes at the resting
        order's limit price (maker pricing), updates remainings, settles
        cash and shares, records fills. Returns the list of fills."""
        db = self.bot.db
        new = await db.fetchrow(
            "SELECT * FROM economy.share_orders WHERE id = $1 FOR UPDATE",
            new_id,
        )
        if not new or new["status"] != "open":
            return []
        if new["side"] == "buy":
            opp_query = """
                SELECT * FROM economy.share_orders
                WHERE guild_id = $1 AND side = 'sell' AND status = 'open'
                  AND limit_price <= $2 AND user_id != $3
                ORDER BY limit_price ASC, created_at ASC
            """
        else:
            opp_query = """
                SELECT * FROM economy.share_orders
                WHERE guild_id = $1 AND side = 'buy' AND status = 'open'
                  AND limit_price >= $2 AND user_id != $3
                ORDER BY limit_price DESC, created_at ASC
            """

        fills: list[dict] = []
        remaining = new["remaining"]
        async with db.acquire() as conn:
            async with conn.transaction():
                # One match per server's market at a time, with the orders locked. slug took
                # its FOR UPDATE outside any transaction (so it locked nothing) and read the
                # resting orders unlocked, so two matches could fill the same order.
                await conn.execute("SELECT pg_advisory_xact_lock($1)", gid)
                new = await conn.fetchrow(
                    "SELECT * FROM economy.share_orders WHERE id = $1 FOR UPDATE", new_id
                )
                if not new or new["status"] != "open":
                    return []
                remaining = new["remaining"]
                opps = await conn.fetch(
                    opp_query + " FOR UPDATE", gid, new["limit_price"], new["user_id"]
                )
                for opp in opps:
                    if remaining <= 0:
                        break
                    fill_n = min(remaining, opp["remaining"])
                    fill_price = int(opp["limit_price"])
                    if new["side"] == "buy":
                        buyer_id = new["user_id"]
                        seller_id = opp["user_id"]
                        buy_oid = new["id"]
                        sell_oid = opp["id"]
                        refund = int(new["limit_price"] - fill_price) * fill_n
                        if refund:
                            await conn.execute(
                                "UPDATE economy.users SET wallet = wallet + $1 WHERE user_id = $2",
                                refund,
                                buyer_id,
                            )
                        await self._credit_shares(conn, buyer_id, gid, fill_n, fill_price)
                        await conn.execute(
                            "UPDATE economy.users SET wallet = wallet + $1 WHERE user_id = $2",
                            fill_price * fill_n,
                            seller_id,
                        )
                    else:
                        buyer_id = opp["user_id"]
                        seller_id = new["user_id"]
                        buy_oid = opp["id"]
                        sell_oid = new["id"]
                        refund = int(opp["limit_price"] - fill_price) * fill_n
                        if refund:
                            await conn.execute(
                                "UPDATE economy.users SET wallet = wallet + $1 WHERE user_id = $2",
                                refund,
                                buyer_id,
                            )
                        await self._credit_shares(conn, buyer_id, gid, fill_n, fill_price)
                        await conn.execute(
                            "UPDATE economy.users SET wallet = wallet + $1 WHERE user_id = $2",
                            fill_price * fill_n,
                            seller_id,
                        )

                    new_opp_remaining = opp["remaining"] - fill_n
                    new_opp_status = "filled" if new_opp_remaining == 0 else "open"
                    new_opp_locked = max(
                        0,
                        opp["locked_amount"] - (fill_n * fill_price if opp["side"] == "buy" else 0),
                    )
                    await conn.execute(
                        "UPDATE economy.share_orders SET remaining = $1, status = $2, locked_amount = $3 WHERE id = $4",
                        new_opp_remaining,
                        new_opp_status,
                        new_opp_locked,
                        opp["id"],
                    )
                    remaining -= fill_n
                    await conn.execute(
                        "INSERT INTO economy.share_fills (guild_id, buy_order_id, sell_order_id, buyer_id, seller_id, shares, price) VALUES ($1, $2, $3, $4, $5, $6, $7)",
                        gid,
                        buy_oid,
                        sell_oid,
                        buyer_id,
                        seller_id,
                        fill_n,
                        fill_price,
                    )
                    fills.append(
                        {
                            "shares": fill_n,
                            "price": fill_price,
                            "with_user": opp["user_id"],
                        }
                    )

                new_status = "filled" if remaining == 0 else "open"
                new_locked_delta = 0
                if new["side"] == "buy":
                    paid = sum(f["shares"] * f["price"] for f in fills)
                    new_locked_delta = paid + sum(
                        f["shares"] * (new["limit_price"] - f["price"]) for f in fills
                    )
                await conn.execute(
                    "UPDATE economy.share_orders SET remaining = $1, status = $2, locked_amount = locked_amount - $3 WHERE id = $4",
                    remaining,
                    new_status,
                    new_locked_delta,
                    new["id"],
                )
        return fills

    async def _credit_shares(
        self,
        conn,
        user_id: int,
        guild_id: int,
        amount: int,
        avg_price: int,
    ) -> None:
        await add_shares(conn, user_id, guild_id, amount, avg_price)

    async def _expire_stale(self, gid: int | None = None) -> None:
        db = self.bot.db
        async with db.acquire() as conn:
            async with conn.transaction():
                stale = await conn.fetch(
                    "SELECT * FROM economy.share_orders WHERE status = 'open' AND expires_at < NOW()"
                    + (" AND guild_id = $1" if gid else ""),
                    *([gid] if gid else []),
                )
                for o in stale:
                    if o["side"] == "buy" and o["locked_amount"] > 0:
                        await conn.execute(
                            "UPDATE economy.users SET wallet = wallet + $1 WHERE user_id = $2",
                            o["locked_amount"],
                            o["user_id"],
                        )
                    elif o["side"] == "sell" and o["remaining"] > 0:
                        await self._credit_shares(
                            conn, o["user_id"], o["guild_id"], o["remaining"], o["avg_price"] or 0
                        )
                    await conn.execute(
                        "UPDATE economy.share_orders SET status = 'expired', locked_amount = 0, remaining = 0 WHERE id = $1",
                        o["id"],
                    )

    @shares.group(
        name="order",
        description="Place limit buy/sell orders against the shares order book.",
        invoke_without_command=True,
    )
    async def shares_order(self, ctx: Context):
        await ctx.send_help(ctx.command)

    @shares_order.command(
        name="buy",
        description="Place a limit buy order — fills at or below your max price.",
        brief="100 1500 123456789",
    )
    async def shares_order_buy(
        self,
        ctx: Context,
        amount: int,
        max_price: int,
        guild_id: Optional[int] = None,
    ):
        if amount <= 0 or amount > SHARE_PER_TRADE_CAP:
            return await ctx.warn(
                await ctx.tr(
                    "cogs.shares.order_buy.invalid_amount",
                    SHARE_PER_TRADE_CAP=f"{SHARE_PER_TRADE_CAP:,}",
                )
            )
        if max_price <= 0:
            return await ctx.warn(await ctx.tr("cogs.shares.order_buy.invalid_price"))
        gid = guild_id or (ctx.guild.id if ctx.guild else None)
        if not gid:
            return await ctx.warn(await ctx.tr("cogs.shares.order_buy.no_guild_id"))

        await self._expire_stale(gid)
        listing = await self.bot.db.fetchrow(
            "SELECT share_name FROM economy.guild_shares WHERE guild_id = $1 AND listed = TRUE",
            gid,
        )
        if not listing:
            return await ctx.warn(await ctx.tr("cogs.shares.order_buy.not_listed"))

        held = (
            await self.bot.db.fetchval(
                "SELECT shares FROM economy.user_shares WHERE user_id = $1 AND guild_id = $2",
                ctx.author.id,
                gid,
            )
            or 0
        )
        open_buys = (
            await self.bot.db.fetchval(
                "SELECT COALESCE(SUM(remaining), 0) FROM economy.share_orders WHERE user_id = $1 AND guild_id = $2 AND side = 'buy' AND status = 'open'",
                ctx.author.id,
                gid,
            )
            or 0
        )
        if held + open_buys + amount > SHARE_PER_USER_CAP:
            return await ctx.warn(
                await ctx.tr(
                    "cogs.shares.order_buy.user_cap",
                    SHARE_PER_USER_CAP=f"{SHARE_PER_USER_CAP:,}",
                    held=f"{held:,}",
                    open_buys=f"{open_buys:,}",
                )
            )
        global_held = (
            await self.bot.db.fetchval(
                "SELECT COALESCE(SUM(shares), 0) FROM economy.user_shares WHERE user_id = $1",
                ctx.author.id,
            )
            or 0
        )
        global_open = (
            await self.bot.db.fetchval(
                "SELECT COALESCE(SUM(remaining), 0) FROM economy.share_orders WHERE user_id = $1 AND side = 'buy' AND status = 'open'",
                ctx.author.id,
            )
            or 0
        )
        if global_held + global_open + amount > SHARE_PER_USER_GLOBAL_CAP:
            remaining = max(0, SHARE_PER_USER_GLOBAL_CAP - global_held - global_open)
            return await ctx.warn(
                await ctx.tr(
                    "cogs.shares.order_buy.global_cap",
                    SHARE_PER_USER_GLOBAL_CAP=f"{SHARE_PER_USER_GLOBAL_CAP:,}",
                    global_held=f"{global_held:,}",
                    global_open=f"{global_open:,}",
                    remaining=f"{remaining:,}",
                )
            )

        lock = max_price * amount
        if not await remove_currency(self.bot.db, ctx.author.id, lock):
            return await ctx.warn(
                await ctx.tr("cogs.shares.order_buy.insufficient_funds", lock=fmt_money(lock))
            )

        ok = await ctx.prompt(
            await ctx.tr(
                "cogs.shares.order_buy.confirm_title",
                amount=f"{amount:,}",
                ticker=listing["share_name"] or gid,
            ),
            await ctx.tr(
                "cogs.shares.order_buy.confirm_details",
                max_price=fmt_money(max_price),
                lock=fmt_money(lock),
            ),
            user=ctx.author,
            timeout=30,
        )
        if not ok:
            await add_currency(self.bot.db, ctx.author.id, lock)
            return

        from datetime import datetime, timedelta, timezone

        expires = datetime.now(timezone.utc) + timedelta(hours=self.ORDER_TTL_HOURS)
        oid = await self.bot.db.fetchval(
            """INSERT INTO economy.share_orders
               (user_id, guild_id, side, shares, remaining, limit_price, locked_amount, expires_at)
               VALUES ($1, $2, 'buy', $3, $3, $4, $5, $6) RETURNING id""",
            ctx.author.id,
            gid,
            amount,
            max_price,
            lock,
            expires,
        )
        fills = await self._match_orders(gid, oid)
        filled = sum(f["shares"] for f in fills)
        await ctx.approve(
            await ctx.tr(
                "cogs.shares.order_buy.success",
                oid=oid,
                filled=f"{filled:,}",
                amount=f"{amount:,}",
                remaining=f"{amount - filled:,}",
                max_price=fmt_money(max_price),
            )
        )

    @shares_order.command(
        name="sell",
        description="Place a limit sell order — fills at or above your min price.",
        brief="100 1500 123456789",
    )
    async def shares_order_sell(
        self,
        ctx: Context,
        amount: int,
        min_price: int,
        guild_id: Optional[int] = None,
    ):
        if amount <= 0 or amount > SHARE_PER_TRADE_CAP:
            return await ctx.warn(
                await ctx.tr(
                    "cogs.shares.order_sell.invalid_amount",
                    SHARE_PER_TRADE_CAP=f"{SHARE_PER_TRADE_CAP:,}",
                )
            )
        if min_price <= 0:
            return await ctx.warn(await ctx.tr("cogs.shares.order_sell.invalid_price"))
        gid = guild_id or (ctx.guild.id if ctx.guild else None)
        if not gid:
            return await ctx.warn(await ctx.tr("cogs.shares.order_sell.no_guild_id"))

        await self._expire_stale(gid)
        position = await self.bot.db.fetchrow(
            "SELECT * FROM economy.user_shares WHERE user_id = $1 AND guild_id = $2",
            ctx.author.id,
            gid,
        )
        if not position or position["shares"] < amount:
            return await ctx.warn(await ctx.tr("cogs.shares.order_sell.insufficient_shares"))

        ok = await ctx.prompt(
            await ctx.tr("cogs.shares.order_sell.confirm_title", amount=f"{amount:,}"),
            await ctx.tr(
                "cogs.shares.order_sell.confirm_details",
                min_price=fmt_money(min_price),
                amount=f"{amount:,}",
            ),
            user=ctx.author,
            timeout=30,
        )
        if not ok:
            return

        from datetime import datetime, timedelta, timezone

        expires = datetime.now(timezone.utc) + timedelta(hours=self.ORDER_TTL_HOURS)
        # Re-check and take the shares at the moment the order is placed, in one
        # transaction: the 30-second confirm above leaves time to sell them another way
        # (slug subtracted without checking, so a holding could go negative).
        async with self.bot.db.acquire() as conn, conn.transaction():
            if not await take_shares(conn, ctx.author.id, gid, amount):
                return await ctx.warn(await ctx.tr("cogs.shares.order_sell.insufficient_shares"))
            oid = await conn.fetchval(
                """INSERT INTO economy.share_orders
                   (user_id, guild_id, side, shares, remaining, limit_price, avg_price, expires_at)
                   VALUES ($1, $2, 'sell', $3, $3, $4, $5, $6) RETURNING id""",
                ctx.author.id,
                gid,
                amount,
                min_price,
                int(position["avg_price"]),
                expires,
            )
        fills = await self._match_orders(gid, oid)
        filled = sum(f["shares"] for f in fills)
        gross = sum(f["shares"] * f["price"] for f in fills)
        await ctx.approve(
            await ctx.tr(
                "cogs.shares.order_sell.success",
                oid=oid,
                filled=f"{filled:,}",
                amount=f"{amount:,}",
                avg_price=fmt_money(gross // filled if filled else min_price),
                gross=fmt_money(gross),
                remaining=f"{amount - filled:,}",
                min_price=fmt_money(min_price),
            )
        )

    @shares.command(
        name="orders",
        description="List your open share orders.",
    )
    async def shares_orders(self, ctx: Context):
        await self._expire_stale()
        rows = await self.bot.db.fetch(
            "SELECT * FROM economy.share_orders WHERE user_id = $1 AND status = 'open' ORDER BY created_at DESC LIMIT 25",
            ctx.author.id,
        )
        if not rows:
            return await ctx.neutral(await ctx.tr("cogs.shares.orders.none_open"))
        lines = []
        for r in rows:
            lines.append(
                f"`#{r['id']}` **{r['side'].upper()}** "
                f"`{r['remaining']:,}/{r['shares']:,}` @ **{fmt_money(r['limit_price'])}** "
                f"in `{r['guild_id']}`"
            )
        em = Embed(
            color=COLORS.NEUTRAL,
            description="\n".join(lines),
        )
        em.set_author(name=await ctx.tr("cogs.shares.orders.author", name=ctx.author.display_name))
        await ctx.send(embed=em)

    @shares.command(
        name="cancel",
        description="Cancel one of your open share orders by id.",
        brief="42",
    )
    async def shares_cancel(self, ctx: Context, order_id: int):
        db = self.bot.db
        async with db.acquire() as conn:
            async with conn.transaction():
                o = await conn.fetchrow(
                    "SELECT * FROM economy.share_orders WHERE id = $1 FOR UPDATE",
                    order_id,
                )
                if not o or o["user_id"] != ctx.author.id:
                    return await ctx.warn(await ctx.tr("cogs.shares.cancel.not_your_order"))
                if o["status"] != "open":
                    return await ctx.warn(
                        await ctx.tr("cogs.shares.cancel.already_closed", status=o["status"])
                    )
                if o["side"] == "buy" and o["locked_amount"] > 0:
                    await conn.execute(
                        "UPDATE economy.users SET wallet = wallet + $1 WHERE user_id = $2",
                        o["locked_amount"],
                        ctx.author.id,
                    )
                elif o["side"] == "sell" and o["remaining"] > 0:
                    await self._credit_shares(
                        conn, ctx.author.id, o["guild_id"], o["remaining"], o["avg_price"] or 0
                    )
                await conn.execute(
                    "UPDATE economy.share_orders SET status = 'cancelled', locked_amount = 0, remaining = 0 WHERE id = $1",
                    order_id,
                )
        await ctx.approve(await ctx.tr("cogs.shares.cancel.success", order_id=order_id))

    @shares.command(
        name="book",
        description="View the top of the order book for a guild's shares.",
    )
    async def shares_book(self, ctx: Context, guild_id: Optional[int] = None):
        gid = guild_id or (ctx.guild.id if ctx.guild else None)
        if not gid:
            return await ctx.warn(await ctx.tr("cogs.shares.book.no_guild_id"))
        await self._expire_stale(gid)
        bids = await self.bot.db.fetch(
            """SELECT limit_price, SUM(remaining)::int AS qty FROM economy.share_orders
               WHERE guild_id = $1 AND side = 'buy' AND status = 'open'
               GROUP BY limit_price ORDER BY limit_price DESC LIMIT 5""",
            gid,
        )
        asks = await self.bot.db.fetch(
            """SELECT limit_price, SUM(remaining)::int AS qty FROM economy.share_orders
               WHERE guild_id = $1 AND side = 'sell' AND status = 'open'
               GROUP BY limit_price ORDER BY limit_price ASC LIMIT 5""",
            gid,
        )
        listing = await self.bot.db.fetchrow(
            "SELECT share_name FROM economy.guild_shares WHERE guild_id = $1",
            gid,
        )
        ticker = (listing["share_name"] if listing else None) or str(gid)
        bid_lines = [f"`{r['qty']:>5,}` @ {fmt_money(r['limit_price'])}" for r in bids] or [
            await ctx.tr("cogs.shares.book.no_bids")
        ]
        ask_lines = [f"`{r['qty']:>5,}` @ {fmt_money(r['limit_price'])}" for r in asks] or [
            await ctx.tr("cogs.shares.book.no_asks")
        ]
        em = Embed(color=COLORS.NEUTRAL)
        em.set_author(name=await ctx.tr("cogs.shares.book.author", ticker=ticker))
        em.add_field(
            name=await ctx.tr("cogs.shares.book.field_bids"),
            value="\n".join(bid_lines),
            inline=True,
        )
        em.add_field(
            name=await ctx.tr("cogs.shares.book.field_asks"),
            value="\n".join(ask_lines),
            inline=True,
        )
        await ctx.send(embed=em)
