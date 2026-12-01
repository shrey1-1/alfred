# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import discord

from cogs.economy.modules._header import *
from cogs.economy.modules._base import BaseEcoMixin
from cogs.economy.modules.lottery.helpers import (
    GLOBAL_CYCLE,
    GLOBAL_DORMANT_DAYS,
    REFUND_WINDOW,
    add_to_jackpot,
    compute_tier_price,
    draw_winner,
    fetch_active_lotteries,
    fetch_lottery,
    fetch_tiers,
    fetch_user_active_tickets,
    latest_ended_at,
    parse_duration,
    participant_count,
    pick_random_active_lottery_id,
    user_total_paid,
)
from cogs.economy.modules.lottery.views import (
    LotteryPaginator,
    WithdrawDMView,
    build_lottery_embed,
)

from bot.slug.compat import tr, resolve_locale
from cogs.economy.modules.earn.achievements import grant


DEFAULT_GLOBAL_TIERS = [
    ("Standard", 100),
    ("Premium", 500),
]


class LotteryMixin(BaseEcoMixin):
    async def _lottery_loop(self):
        await self.bot.wait_until_ready()
        while not self.bot.is_closed():
            try:
                await self._end_due_lotteries()
                await self._maybe_start_global()
            except Exception:
                log.exception("lottery loop tick failed")
            await asyncio.sleep(60)

    async def _end_due_lotteries(self):
        rows = await self.bot.db.fetch(
            "SELECT * FROM economy.lotteries WHERE ended = FALSE AND ends_at <= NOW()"
        )
        for lot in rows:
            await self._finalize_lottery(lot)

    async def _maybe_start_global(self):
        db = self.bot.db
        active = await fetch_active_lotteries(db)
        if active:
            return
        last_end = await latest_ended_at(db)
        threshold = datetime.now(timezone.utc) - timedelta(days=GLOBAL_DORMANT_DAYS)
        if last_end and last_end > threshold:
            return
        await self._create_global_lottery()

    async def _create_global_lottery(self):
        db = self.bot.db
        ends_at = datetime.now(timezone.utc) + GLOBAL_CYCLE
        row = await db.fetchrow(
            """
            INSERT INTO economy.lotteries (name, initiator_id, ends_at, is_global, auto_cycle)
            VALUES ($1, $2, $3, TRUE, TRUE)
            RETURNING id
            """,
            "Global Lottery",
            self.bot.user.id,
            ends_at,
        )
        for tier_id, (name, price) in enumerate(DEFAULT_GLOBAL_TIERS):
            await db.execute(
                "INSERT INTO economy.lottery_tiers (lottery_id, tier_id, name, base_price) VALUES ($1, $2, $3, $4)",
                row["id"],
                tier_id,
                name,
                price,
            )
        log.info("Created global lottery #%s", row["id"])

    async def _finalize_lottery(self, lot: dict):
        db = self.bot.db
        winner_id = await draw_winner(db, lot["id"])
        jackpot = int(lot["jackpot_total"])
        if winner_id and jackpot > 0:
            await add_currency(db, winner_id, jackpot)
            await db.execute(
                """
                INSERT INTO economy.transactions (user_id, type, amount, currency, description)
                VALUES ($1, 'lottery_win', $2, 'aura', $3)
                """,
                winner_id,
                jackpot,
                f"Lottery #{lot['id']}: {lot['name']}",
            )
            try:
                await grant(db, winner_id, "first_lottery_win")
            except Exception:
                log.exception("failed to grant lottery achievement")
        await db.execute(
            "UPDATE economy.lotteries SET ended = TRUE, winner_id = $1 WHERE id = $2",
            winner_id,
            lot["id"],
        )
        log.info("Lottery #%s ended — winner=%s jackpot=%s", lot["id"], winner_id, jackpot)
        if lot["auto_cycle"]:
            await self._create_global_lottery()
        await self._notify_winner(lot, winner_id, jackpot)
        asyncio.create_task(self._dm_participants(lot, winner_id, jackpot))

    async def _notify_winner(self, lot: dict, winner_id: Optional[int], jackpot: int):
        if not lot.get("channel_id"):
            return
        try:
            channel = self.bot.get_channel(lot["channel_id"]) or await self.bot.fetch_channel(
                lot["channel_id"]
            )
        except Exception:
            return

        guild_id = channel.guild.id if getattr(channel, "guild", None) else None
        locale = await resolve_locale(self.bot, user_id=winner_id, guild_id=guild_id)
        em = discord.Embed(
            title=await tr("cogs.eco.lottery.ended_title", locale=locale, lottery_id=lot["id"]),
            description=(
                await tr(
                    "cogs.eco.lottery.winner_desc",
                    locale=locale,
                    winner_id=winner_id,
                    jackpot=jackpot,
                )
                if winner_id
                else await tr("cogs.eco.lottery.no_winner", locale=locale)
            ),
            color=COLORS.NEUTRAL,
        )

        if lot.get("message_id"):
            try:
                msg = await channel.fetch_message(lot["message_id"])
                await msg.edit(embed=em, view=None)
            except Exception:
                pass

        try:
            content = f"<@{winner_id}>" if winner_id else None
            allowed = (
                discord.AllowedMentions(users=True) if winner_id else discord.AllowedMentions.none()
            )
            await channel.send(content=content, embed=em, allowed_mentions=allowed)
        except Exception:
            pass

    async def _dm_participants(
        self,
        lot: dict,
        winner_id: Optional[int],
        jackpot: int,
    ):
        """DM each unique participant with their result.

        Batches sends with a small sleep so we don't get hammered by
        Discord's per-channel-create-and-send DM ratelimits.
        """
        db = self.bot.db
        rows = await db.fetch(
            """
            SELECT user_id, COUNT(*) AS tickets, COALESCE(SUM(paid), 0)::bigint AS spent
            FROM economy.lottery_tickets
            WHERE lottery_id = $1
            GROUP BY user_id
            """,
            lot["id"],
        )
        if not rows:
            return

        async def win_embed(user_id: int) -> discord.Embed:
            locale = await resolve_locale(self.bot, user_id=user_id, guild_id=None)
            return discord.Embed(
                title=await tr(
                    "cogs.eco.lottery_dm.winner_title", locale=locale, lottery_id=lot["id"]
                ),
                description=await tr(
                    "cogs.eco.lottery_dm.winner_desc",
                    locale=locale,
                    name=lot["name"],
                    jackpot=jackpot,
                ),
                color=COLORS.NEUTRAL,
            )

        async def loss_embed(user_id: int, tickets: int, spent: int) -> discord.Embed:
            locale = await resolve_locale(self.bot, user_id=user_id, guild_id=None)
            return discord.Embed(
                title=await tr(
                    "cogs.eco.lottery_dm.loser_title", locale=locale, lottery_id=lot["id"]
                ),
                description=await tr(
                    "cogs.eco.lottery_dm.loser_desc",
                    locale=locale,
                    name=lot["name"],
                    tickets=tickets,
                    spent=spent,
                    jackpot=jackpot,
                ),
                color=COLORS.NEUTRAL,
            )

        BATCH_SIZE = 10
        BATCH_PAUSE = 5.0
        sent = 0
        for i, row in enumerate(rows):
            uid = row["user_id"]
            try:
                user = self.bot.get_user(uid) or await self.bot.fetch_user(uid)
                if uid == winner_id:
                    await user.send(embed=await win_embed(uid))
                else:
                    await user.send(
                        embed=await loss_embed(uid, int(row["tickets"]), int(row["spent"]))
                    )
                sent += 1
            except (discord.Forbidden, discord.HTTPException, discord.NotFound):
                pass
            except Exception:
                log.exception("[lottery] dm failed for %s", uid)
            if (i + 1) % BATCH_SIZE == 0:
                await asyncio.sleep(BATCH_PAUSE)
        log.info("[lottery] #%s notified %d/%d participants via DM", lot["id"], sent, len(rows))

    async def route_pay_fee(
        self, fee: int, source_user_id: int, dest_user_id: int
    ) -> Optional[int]:
        if fee <= 0:
            return None
        target = await pick_random_active_lottery_id(self.bot.db)
        if target is None:
            return None
        await add_to_jackpot(self.bot.db, target, fee)
        return target

    async def handle_ticket_purchase(
        self, interaction: discord.Interaction, lottery_id: int, tier_id: int, qty: int
    ):
        if not interaction.response.is_done():
            await interaction.response.defer(ephemeral=True)

        locale = await resolve_locale(
            self.bot,
            user_id=interaction.user.id,
            guild_id=interaction.guild.id if interaction.guild else None,
        )
        db = self.bot.db
        lot = await fetch_lottery(db, lottery_id)
        if lot is None or lot["ended"] or lot["ends_at"] <= datetime.now(timezone.utc):
            return await interaction.followup.send(
                await tr("cogs.eco.lottery.not_active", locale=locale),
                ephemeral=True,
            )

        tier_row = await db.fetchrow(
            "SELECT * FROM economy.lottery_tiers WHERE lottery_id = $1 AND tier_id = $2",
            lot["id"],
            tier_id,
        )
        if not tier_row:
            return await interaction.followup.send(
                await tr("cogs.eco.lottery.invalid_tier", locale=locale),
                ephemeral=True,
            )

        unit = compute_tier_price(int(tier_row["base_price"]), int(lot["jackpot_total"]))
        total = unit * qty

        ok = await remove_currency(db, interaction.user.id, total)
        if not ok:
            return await interaction.followup.send(
                await tr(
                    "cogs.eco.lottery.insufficient_funds",
                    locale=locale,
                    cost=total,
                    qty=qty,
                    tier_name=tier_row["name"],
                ),
                ephemeral=True,
            )

        bonus_qty = 0
        blessing = await get_active_blessing(db, interaction.user.id)
        if blessing:
            bonus_qty = int(qty * float(blessing["multiplier"]))
        effective_qty = qty + bonus_qty

        now = datetime.now(timezone.utc)
        ticket_row = await db.fetchrow(
            """
            INSERT INTO economy.lottery_tickets
                (lottery_id, user_id, tier_id, quantity, paid, refund_window_until)
            VALUES ($1, $2, $3, $4, $5, $6)
            RETURNING id
            """,
            lot["id"],
            interaction.user.id,
            tier_id,
            effective_qty,
            total,
            now + REFUND_WINDOW,
        )
        await add_to_jackpot(db, lot["id"], total)
        await db.execute(
            """
            INSERT INTO economy.transactions (user_id, type, amount, currency, description)
            VALUES ($1, 'lottery_ticket', $2, 'aura', $3)
            """,
            interaction.user.id,
            -total,
            f"Lottery #{lot['id']}: {effective_qty}× {tier_row['name']}",
        )
        await update_quest_progress(db, interaction.user.id, "lottery_buy", qty)

        bonus_str = f" (+{bonus_qty} from blessing ✨)" if bonus_qty > 0 else ""
        await interaction.followup.send(
            await tr(
                "cogs.eco.lottery.bought_success",
                locale=locale,
                qty=qty,
                tier_name=tier_row["name"],
                bonus_str=bonus_str,
                cost=total,
            ),
            ephemeral=True,
        )

        try:
            view = WithdrawDMView(int(ticket_row["id"]), self.handle_withdraw)
            em = discord.Embed(
                title=await tr(
                    "cogs.eco.lottery_dm.purchase_title",
                    locale=locale,
                    lottery_id=lot["id"],
                ),
                description=await tr(
                    "cogs.eco.lottery_dm.purchase_desc",
                    locale=locale,
                    qty=qty,
                    tier_name=tier_row["name"],
                    total=total,
                    refund_deadline=int((now + REFUND_WINDOW).timestamp()),
                ),
                color=COLORS.NEUTRAL,
            )
            await interaction.user.send(embed=em, view=view)
        except discord.Forbidden:
            pass
        except Exception:
            log.exception("DM failed for lottery ticket")

    async def handle_withdraw(self, interaction: discord.Interaction, ticket_id: int):
        db = self.bot.db
        locale = await resolve_locale(
            self.bot,
            user_id=interaction.user.id,
            guild_id=interaction.guild.id if interaction.guild else None,
        )
        ticket = await db.fetchrow(
            "SELECT * FROM economy.lottery_tickets WHERE id = $1",
            ticket_id,
        )
        if not ticket or ticket["refunded_at"] is not None:
            return await interaction.response.send_message(
                await tr("cogs.eco.lottery.refund_not_available", locale=locale),
                ephemeral=True,
            )
        if int(ticket["user_id"]) != interaction.user.id:
            return await interaction.response.send_message(
                await tr("cogs.eco.lottery.not_buyer", locale=locale),
                ephemeral=True,
            )
        if ticket["refund_window_until"] <= datetime.now(timezone.utc):
            return await interaction.response.send_message(
                await tr("cogs.eco.lottery.refund_expired", locale=locale),
                ephemeral=True,
            )
        # Mark it refunded with one conditional update, in one transaction with the payout:
        # slug checked then wrote, so a quick double click refunded the ticket twice.
        async with db.acquire() as conn, conn.transaction():
            claimed = await conn.fetchrow(
                """UPDATE economy.lottery_tickets SET refunded_at = NOW()
                   WHERE id = $1 AND user_id = $2 AND refunded_at IS NULL
                     AND refund_window_until > NOW()
                   RETURNING paid, lottery_id""",
                ticket_id,
                interaction.user.id,
            )
            if claimed is None:
                return await interaction.response.send_message(
                    await tr("cogs.eco.lottery.refund_not_available", locale=locale),
                    ephemeral=True,
                )
            paid = int(claimed["paid"])
            await conn.execute(
                "UPDATE economy.lotteries SET jackpot_total = GREATEST(0, jackpot_total - $1) WHERE id = $2",
                paid,
                claimed["lottery_id"],
            )
            await add_currency(conn, interaction.user.id, paid)
            await conn.execute(
                """
                INSERT INTO economy.transactions (user_id, type, amount, currency, description)
                VALUES ($1, 'lottery_refund', $2, 'aura', $3)
                """,
                interaction.user.id,
                paid,
                f"Lottery #{claimed['lottery_id']} refund",
            )
        if not interaction.response.is_done():
            await interaction.response.send_message(
                await tr("cogs.eco.lottery.refund_success", locale=locale, amount=paid),
                ephemeral=True,
            )

    @hybrid_group(
        name="lottery",
        description="View and participate in active lotteries.",
        invoke_without_command=True,
    )
    async def lottery(self, ctx: Context):
        db = self.bot.db
        active = await fetch_active_lotteries(db)
        if not active:
            return await ctx.neutral(await ctx.tr("cogs.eco.lottery.none_active"))
        view = LotteryPaginator(self, ctx, list(active), ctx.author.id)
        em, _ = await view.render()
        view.message = await ctx.send(embed=em, view=view)

    @lottery.command(
        name="start",
        description="Start a new lottery.",
        brief='"Halloween" 3d "Bronze:100 Silver:500 Gold:2000"',
    )
    @is_owner()
    async def lottery_start(
        self,
        ctx: Context,
        name: str,
        duration: str,
        tiers: str,
    ):
        delta = parse_duration(duration)
        if not delta:
            return await ctx.warn(await ctx.tr("cogs.eco.lottery_start.bad_duration"))
        tier_tokens = [t for t in tiers.split() if t]
        if not tier_tokens:
            return await ctx.warn(await ctx.tr("cogs.eco.lottery_start.no_tiers"))
        parsed = []
        for t in tier_tokens:
            if ":" not in t:
                return await ctx.warn(
                    await ctx.tr("cogs.eco.lottery_start.bad_tier_format", tier=t)
                )
            tname, _, tprice = t.partition(":")
            try:
                p = int(tprice)
            except ValueError:
                return await ctx.warn(
                    await ctx.tr("cogs.eco.lottery_start.bad_price", tier_name=tname)
                )
            if p <= 0:
                return await ctx.warn(
                    await ctx.tr("cogs.eco.lottery_start.price_not_positive", tier_name=tname)
                )
            parsed.append((tname, p))

        ends_at = datetime.now(timezone.utc) + delta
        db = self.bot.db
        row = await db.fetchrow(
            """
            INSERT INTO economy.lotteries (name, initiator_id, ends_at, channel_id)
            VALUES ($1, $2, $3, $4) RETURNING id
            """,
            name,
            ctx.author.id,
            ends_at,
            ctx.channel.id,
        )
        lottery_id = int(row["id"])
        for i, (tname, p) in enumerate(parsed):
            await db.execute(
                "INSERT INTO economy.lottery_tiers (lottery_id, tier_id, name, base_price) VALUES ($1, $2, $3, $4)",
                lottery_id,
                i,
                tname,
                p,
            )

        lot = await fetch_lottery(db, lottery_id)
        tier_rows = await fetch_tiers(db, lottery_id)
        em = build_lottery_embed(
            lot,
            tiers=tier_rows,
            my_paid=0,
            total_participants=0,
            color=COLORS.NEUTRAL,
        )
        view = LotteryPaginator(self, ctx, [lot], ctx.author.id)
        em, _ = await view.render()
        msg = await ctx.send(embed=em, view=view)
        view.message = msg
        await db.execute(
            "UPDATE economy.lotteries SET message_id = $1 WHERE id = $2",
            msg.id,
            lottery_id,
        )

    @lottery.command(
        name="end",
        description="End a lottery early and draw a winner.",
        brief="123",
    )
    @commands.is_owner()
    async def lottery_end(self, ctx: Context, lottery_id: int):
        db = self.bot.db
        lot = await fetch_lottery(db, lottery_id)
        if not lot:
            return await ctx.warn(await ctx.tr("cogs.eco.lottery.not_found"))
        if lot["ended"]:
            return await ctx.warn(await ctx.tr("cogs.eco.lottery.already_ended"))
        await self._finalize_lottery(lot)
        await ctx.approve(await ctx.tr("cogs.eco.lottery_end.success", lottery_id=lottery_id))

    @lottery.command(
        name="info",
        description="Show details on a lottery (active or past).",
        brief="123",
    )
    async def lottery_info(self, ctx: Context, lottery_id: int):
        db = self.bot.db
        lot = await fetch_lottery(db, lottery_id)
        if not lot:
            return await ctx.warn(await ctx.tr("cogs.eco.lottery.not_found"))
        tiers = await fetch_tiers(db, lottery_id)
        my_paid = await user_total_paid(db, lottery_id, ctx.author.id)
        participants = await participant_count(db, lottery_id)
        em = build_lottery_embed(
            lot,
            tiers=tiers,
            my_paid=my_paid,
            total_participants=participants,
            color=COLORS.NEUTRAL,
        )
        if lot["ended"]:
            winner = lot["winner_id"]
            em.add_field(
                name=await ctx.tr("cogs.eco.lottery_info.winner_field"),
                value=(
                    await ctx.tr(
                        "cogs.eco.lottery_info.winner_value",
                        winner_id=winner,
                        jackpot=int(lot["jackpot_total"]),
                    )
                    if winner
                    else await ctx.tr("cogs.eco.lottery_info.no_winner")
                ),
                inline=False,
            )
        await ctx.send(embed=em)
