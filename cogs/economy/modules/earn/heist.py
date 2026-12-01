# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

import asyncio
import random
from datetime import datetime, timedelta, timezone
from typing import Optional

import discord
from discord import ui, ButtonStyle

from bot.slug.compat import COLORS, EMOJIS
from bot.slug.compat import log
from bot.slug.compat import Context, Embed
from cogs.economy.helpers import (
    add_currency,
    remove_currency,
    ensure_account,
    get_balance,
    fmt_money,
)
from cogs.economy.modules.earn.runner import (
    apply_jail,
    jail_status,
)
from cogs.economy.modules.earn.achievements import (
    check_counter_milestone,
    grant,
    increment_counter,
)


HEIST_SCENARIOS = [
    ("🏪 Convenience Store", 5_000, 12_000, 0.65, 2_000, 3, 5),
    ("💎 Jewelry Heist", 15_000, 40_000, 0.50, 6_000, 3, 5),
    ("🎰 Casino Vault", 30_000, 80_000, 0.40, 12_000, 3, 5),
    ("🏦 Bank Vault", 60_000, 150_000, 0.30, 25_000, 4, 5),
    ("🏛️ Federal Reserve", 200_000, 500_000, 0.15, 75_000, 5, 5),
]
LOBBY_SECONDS = 60
JAIL_MIN = 60
JAIL_MAX = 180
BAIL_BASE = 15_000


def _success_rate(scenario: tuple, members: int) -> float:
    base = float(scenario[3])
    bonus = (members - scenario[5]) * 0.05
    return min(0.95, max(0.05, base + bonus))


class HeistLobbyView(ui.View):
    def __init__(self, cog, ctx: Context, scenario: tuple, heist_id: int):
        super().__init__(timeout=None)
        self.cog = cog
        self.ctx = ctx
        self.scenario = scenario
        self.heist_id = heist_id
        self.message: Optional[discord.Message] = None
        self.members: list[int] = [ctx.author.id]
        self.lock = asyncio.Lock()
        self.resolved = False
        self._closer: Optional[asyncio.Task] = None
        self.lobby_end_at = datetime.now(timezone.utc) + timedelta(seconds=LOBBY_SECONDS)

    def start_countdown(self) -> None:
        if self._closer is None or self._closer.done():
            self._closer = asyncio.create_task(self._auto_close())

    async def _auto_close(self) -> None:
        try:
            await asyncio.sleep(LOBBY_SECONDS)
        except asyncio.CancelledError:
            return
        await self._finish()

    async def _finish(self) -> None:
        async with self.lock:
            if self.resolved:
                return
            self.resolved = True
        if self._closer and not self._closer.done():
            self._closer.cancel()
        try:
            await self.cog.resolve_heist(
                self.ctx,
                self.scenario,
                self.heist_id,
                self.members,
                self.message,
            )
        except Exception:
            log.exception("heist resolve failed (heist_id=%s)", self.heist_id)
        finally:
            self.stop()
            if self.message is not None:
                try:
                    await self.message.edit(view=None)
                except Exception:
                    pass

    async def _refresh_lobby(self):
        em = await self.cog.build_lobby_embed(
            self.ctx,
            self.scenario,
            self.heist_id,
            self.members,
            self.lobby_end_at,
        )
        try:
            if self.message:
                await self.message.edit(embed=em, view=self)
        except Exception:
            pass

    @ui.button(
        label="Join Heist",
        style=ButtonStyle.secondary,
    )
    async def join(self, interaction: discord.Interaction, _: ui.Button):
        crew_full = False
        buy_in = int(self.scenario[4])
        deducted = False
        try:
            async with self.lock:
                if self.resolved:
                    return await interaction.response.send_message(
                        await self.ctx.tr("cogs.eco.heist.already_closed"),
                        ephemeral=True,
                    )
                user_id = interaction.user.id
                if user_id in self.members:
                    return await interaction.response.send_message(
                        await self.ctx.tr("cogs.eco.heist.already_in"), ephemeral=True
                    )
                if len(self.members) >= self.scenario[6]:
                    return await interaction.response.send_message(
                        await self.ctx.tr("cogs.eco.heist.crew_full"), ephemeral=True
                    )
                db = self.cog.bot.db
                await ensure_account(db, user_id)
                jail = await jail_status(db, user_id)
                if jail:
                    return await interaction.response.send_message(
                        await self.ctx.tr("cogs.eco.heist.in_jail"),
                        ephemeral=True,
                    )
                bal = await get_balance(db, user_id)
                if bal["wallet"] < buy_in:
                    return await interaction.response.send_message(
                        await self.ctx.tr("cogs.eco.heist.insufficient_buyin", buy_in=buy_in),
                        ephemeral=True,
                    )
                ok = await remove_currency(db, user_id, buy_in)
                if not ok:
                    return await interaction.response.send_message(
                        await self.ctx.tr("cogs.eco.heist.deduct_failed"),
                        ephemeral=True,
                    )
                deducted = True
                await db.execute(
                    "INSERT INTO economy.heist_members (heist_id, user_id) VALUES ($1, $2) ON CONFLICT DO NOTHING",
                    self.heist_id,
                    user_id,
                )
                self.members.append(user_id)
                await interaction.response.send_message(
                    await self.ctx.tr("cogs.eco.heist.joined", buy_in=buy_in),
                    ephemeral=True,
                )
                crew_full = len(self.members) >= self.scenario[6]
        except Exception:
            log.exception("heist join error (heist_id=%s)", self.heist_id)
            if deducted:
                await add_currency(self.cog.bot.db, interaction.user.id, buy_in)
            if not interaction.response.is_done():
                await interaction.response.send_message(
                    await self.ctx.tr("cogs.eco.heist.join_error"),
                    ephemeral=True,
                )
            return
        await self._refresh_lobby()
        if crew_full:
            await self._finish()

    @ui.button(label="Bail", style=ButtonStyle.secondary)
    async def bail(self, interaction: discord.Interaction, _: ui.Button):
        async with self.lock:
            user_id = interaction.user.id
            if user_id == self.ctx.author.id:
                return await interaction.response.send_message(
                    await self.ctx.tr("cogs.eco.heist.leader_cant_bail"),
                    ephemeral=True,
                )
            if user_id not in self.members:
                return await interaction.response.send_message(
                    await self.ctx.tr("cogs.eco.heist.not_in_heist"), ephemeral=True
                )
            db = self.cog.bot.db
            buy_in = int(self.scenario[4])
            await add_currency(db, user_id, buy_in)
            await db.execute(
                "DELETE FROM economy.heist_members WHERE heist_id = $1 AND user_id = $2",
                self.heist_id,
                user_id,
            )
            self.members.remove(user_id)
            await interaction.response.send_message(
                await self.ctx.tr("cogs.eco.heist.bailed", buy_in=buy_in),
                ephemeral=True,
            )
            await self._refresh_lobby()

    async def on_timeout(self):
        await self._finish()


class HeistMixin:
    async def build_lobby_embed(
        self,
        ctx: Context,
        scenario: tuple,
        heist_id: int,
        members: list[int],
        lobby_end_at: Optional[datetime] = None,
    ) -> Embed:
        text, lo, hi, base_rate, buy_in, mn, mx = scenario
        end_at = lobby_end_at or (datetime.now(timezone.utc) + timedelta(seconds=LOBBY_SECONDS))
        em = Embed(color=COLORS.WARN)
        em.set_author(
            name=f"{text} — Heist #{heist_id}",
            icon_url=getattr(ctx.author.display_avatar, "url", None),
        )
        em.description = (
            f"**Crew leader:** {ctx.author.mention}\n"
            f"**Buy-in:** **${buy_in:,}** per member\n"
            f"**Crew size:** {mn}–{mx} members\n"
            f"**Payout pool:** **${lo:,}–${hi:,}**\n"
            f"**Base success:** **{int(base_rate * 100)}%** (+5% per member over min)\n\n"
            f"-# Click **Join Heist** to lock your buy-in. Lobby closes <t:{int(end_at.timestamp())}:R>."
        )
        if members:
            em.add_field(
                name=f"Crew ({len(members)})",
                value="\n".join(f"• <@{uid}>" for uid in members),
                inline=False,
            )
        return em

    async def resolve_heist(
        self,
        ctx: Context,
        scenario: tuple,
        heist_id: int,
        members: list[int],
        message: Optional[discord.Message],
    ):
        db = self.bot.db
        text, lo, hi, _, buy_in, mn, mx = scenario

        if len(members) < mn:
            for uid in members:
                await add_currency(db, uid, buy_in)
            await db.execute(
                "UPDATE economy.heists SET completed = TRUE, succeeded = FALSE WHERE id = $1",
                heist_id,
            )
            em = Embed(color=COLORS.DENY)
            em.set_author(
                name=f"{EMOJIS.CONTEXT.DENY} "
                + await ctx.tr("cogs.eco.heist.cancelled", heist_id=heist_id)
            )
            em.description = await ctx.tr(
                "cogs.eco.heist.not_enough_crew",
                needed=mn,
                got=len(members),
            )
            try:
                if message:
                    await message.edit(embed=em, view=None)
            except Exception:
                pass
            return

        success = random.random() < _success_rate(scenario, len(members))
        await db.execute(
            "UPDATE economy.heists SET completed = TRUE, succeeded = $1 WHERE id = $2",
            success,
            heist_id,
        )

        if success:
            payout_total = random.randint(lo, hi)
            per = payout_total // len(members)
            for uid in members:
                await add_currency(db, uid, per + buy_in)
                try:
                    await db.execute(
                        "INSERT INTO economy.transactions (user_id, type, amount, currency, description) VALUES ($1, 'heist', $2, 'aura', $3)",
                        uid,
                        per,
                        f"heist {heist_id} share",
                    )
                except Exception:
                    log.exception("heist payout tx insert failed")
                try:
                    await grant(db, uid, "first_heist", notify_channel=ctx.channel)
                except Exception:
                    log.exception("heist achievement failed")
            await db.execute(
                "UPDATE economy.heists SET payout_total = $1 WHERE id = $2",
                payout_total,
                heist_id,
            )
            em = Embed(color=COLORS.APPROVE)
            em.set_author(
                name=f"{EMOJIS.CONTEXT.APPROVE} "
                + await ctx.tr("cogs.eco.heist.successful", heist_id=heist_id, text=text)
            )
            em.description = await ctx.tr(
                "cogs.eco.heist.success_details",
                text=text,
                member_count=len(members),
                payout_total=payout_total,
                per=per,
                buy_in=buy_in,
            ) + "\n".join(f"💰 <@{uid}> received **${per + buy_in:,}**" for uid in members)
        else:
            jail_minutes = random.randint(JAIL_MIN, JAIL_MAX)
            bail_amount = BAIL_BASE + jail_minutes * 200
            for uid in members:
                await apply_jail(
                    db,
                    uid,
                    minutes=jail_minutes,
                    bail=bail_amount,
                    reason=f"heist {heist_id}: {text}",
                )
                try:
                    await db.execute(
                        "INSERT INTO economy.transactions (user_id, type, amount, currency, description) VALUES ($1, 'heist_loss', $2, 'aura', $3)",
                        uid,
                        -buy_in,
                        f"heist {heist_id} buy-in lost",
                    )
                except Exception:
                    log.exception("heist loss tx insert failed")
                try:
                    await increment_counter(db, uid, "jailings")
                    await grant(db, uid, "first_jail", notify_channel=ctx.channel)
                    await check_counter_milestone(db, uid, "jailings", notify_channel=ctx.channel)
                except Exception:
                    log.exception("heist achievement (fail) failed")
            em = Embed(color=COLORS.DENY)
            em.set_author(
                name="💀 " + await ctx.tr("cogs.eco.heist.failed", heist_id=heist_id, text=text)
            )
            em.description = await ctx.tr(
                "cogs.eco.heist.failure_details",
                member_count=len(members),
                jail_minutes=jail_minutes,
                bail_amount=bail_amount,
                buy_in=buy_in,
            ) + "\n".join(f"🔒 <@{uid}>" for uid in members)

        try:
            if message:
                await message.edit(embed=em, view=None)
        except Exception:
            pass
