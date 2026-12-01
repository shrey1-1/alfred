# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

from cogs.economy.modules._header import *
from cogs.economy.modules._base import BaseEcoMixin
from cogs.economy.modules.gambling.games import (
    BlackjackView,
    CoinflipView,
    CrashView,
    DiceView,
    HighLowView,
    KenoView,
    MinesView,
    RouletteView,
    RPSView,
    ScratchView,
    SlotsView,
    TowerView,
)
from contextlib import suppress

import discord
from cogs.economy.modules.giveaway.helper import maybe_hint


class GamblingMixin(BaseEcoMixin):
    async def _send_with_hint(
        self,
        ctx: Context,
        **kwargs,
    ):
        view = kwargs.get("view")
        if view is not None and hasattr(view, "setup_labels"):
            await view.setup_labels(ctx)
            if "embed" in kwargs and hasattr(view, "embed"):
                kwargs["embed"] = view.embed
        msg = await ctx.send(**kwargs)
        hint = await maybe_hint(self.bot, ctx.author.id)
        if hint:
            with suppress(discord.HTTPException):
                await ctx.send(hint)
        return msg

    @command(
        name="blackjack",
        description="Play Blackjack — beat the dealer without busting.",
        brief="500",
        aliases=["bj"],
    )
    @cooldown(1, 5, BucketType.user)
    async def blackjack(
        self,
        ctx: Context,
        bet: int,
    ):
        if not await self._validate_bet(ctx, bet):
            return
        bal = await get_balance(self.bot.db, ctx.author.id)
        view = BlackjackView(self, ctx, bet, wallet=int(bal["wallet"]))
        view.message = await self._send_with_hint(ctx, view=view)

    @command(
        name="roulette",
        description="Bet on color or parity at the roulette wheel.",
        brief="500",
        aliases=["rl"],
    )
    @cooldown(1, 5, BucketType.user)
    async def roulette(
        self,
        ctx: Context,
        bet: int,
    ):
        if not await self._check_bet(ctx, bet):
            return
        bal = await get_balance(self.bot.db, ctx.author.id)
        view = RouletteView(self, ctx, bet, wallet=int(bal["wallet"]))
        view.message = await self._send_with_hint(ctx, view=view)

    @command(
        name="slots",
        description="Spin the slot machine.",
        brief="500",
        aliases=["slot"],
    )
    @cooldown(1, 5, BucketType.user)
    async def slots(
        self,
        ctx: Context,
        bet: int,
    ):
        if not await self._check_bet(ctx, bet):
            return
        bal = await get_balance(self.bot.db, ctx.author.id)
        view = SlotsView(self, ctx, bet, wallet=int(bal["wallet"]))
        view.message = await self._send_with_hint(ctx, view=view)

    @command(
        name="crash",
        description="Cash out before the multiplier crashes.",
        brief="500",
    )
    @cooldown(1, 5, BucketType.user)
    async def crash(
        self,
        ctx: Context,
        bet: int,
    ):
        if not await self._validate_bet(ctx, bet, max_bet=50_000):
            return
        bal = await get_balance(self.bot.db, ctx.author.id)
        view = CrashView(self, ctx, bet, wallet=int(bal["wallet"]))
        view.message = await self._send_with_hint(ctx, view=view)

        while not view.crashed and not view.cashed_out:
            await asyncio.sleep(3.0)
            if view.cashed_out or view.crashed:
                break
            view.multiplier = round(view.multiplier + random.uniform(0.04, 0.15), 2)
            if view.multiplier >= view.crash_point:
                await view.crashed_out()
                break
            if view.cashed_out or view.crashed:
                break
            view.build()
            try:
                await view.message.edit(view=view)
            except discord.HTTPException:
                break

    @command(
        name="coinflip",
        description="Flip a coin — heads or tails?",
        brief="500",
        aliases=["cf", "flip"],
    )
    @cooldown(1, 5, BucketType.user)
    async def coinflip(
        self,
        ctx: Context,
        bet: int,
    ):
        if not await self._check_bet(ctx, bet):
            return
        bal = await get_balance(self.bot.db, ctx.author.id)
        view = CoinflipView(self, ctx, bet, wallet=int(bal["wallet"]))
        view.message = await self._send_with_hint(ctx, view=view)

    @command(
        name="dice",
        description="Stake-style dice — pick over/under, multiplier scales with your odds.",
        brief="500",
        aliases=["roll"],
    )
    @cooldown(1, 5, BucketType.user)
    async def dice(
        self,
        ctx: Context,
        bet: int,
    ):
        if not await self._check_bet(ctx, bet):
            return
        bal = await get_balance(self.bot.db, ctx.author.id)
        view = DiceView(self, ctx, bet, wallet=int(bal["wallet"]))
        view.message = await self._send_with_hint(ctx, view=view)

    @command(
        name="rps",
        description="Rock paper scissors against the bot.",
        brief="500",
    )
    @cooldown(1, 5, BucketType.user)
    async def rps(
        self,
        ctx: Context,
        bet: int,
    ):
        if not await self._check_bet(ctx, bet):
            return
        bal = await get_balance(self.bot.db, ctx.author.id)
        view = RPSView(self, ctx, bet, wallet=int(bal["wallet"]))
        view.message = await self._send_with_hint(ctx, view=view)

    @command(
        name="scratch",
        description="Scratch a card — pick three tiles, hope for big symbols.",
        brief="500",
        aliases=["sc"],
    )
    @cooldown(1, 5, BucketType.user)
    async def scratch(
        self,
        ctx: Context,
        bet: int,
    ):
        if not await self._validate_bet(ctx, bet, max_bet=50_000):
            return
        bal = await get_balance(self.bot.db, ctx.author.id)
        view = ScratchView(self, ctx, bet, wallet=int(bal["wallet"]))
        view.message = await self._send_with_hint(ctx, view=view)

    @command(
        name="mines",
        description="Mines — reveal gems for multipliers, avoid the bombs.",
        brief="500",
    )
    @cooldown(1, 5, BucketType.user)
    async def mines(
        self,
        ctx: Context,
        bet: int,
    ):
        if not await self._check_bet(ctx, bet):
            return
        bal = await get_balance(self.bot.db, ctx.author.id)
        view = MinesView(self, ctx, bet, wallet=int(bal["wallet"]))
        view.message = await self._send_with_hint(ctx, view=view)

    @command(
        name="tower",
        description="Climb the tower — every floor multiplies, falls cost everything.",
        brief="500",
    )
    @cooldown(1, 5, BucketType.user)
    async def tower(
        self,
        ctx: Context,
        bet: int,
    ):
        if not await self._validate_bet(ctx, bet):
            return
        view = TowerView(self, ctx, bet)
        view.message = await self._send_with_hint(ctx, embed=view.embed, view=view)

    @command(
        name="keno",
        description="Pick 5 numbers from 1–20. Match more, win more.",
        brief="500",
    )
    @cooldown(1, 5, BucketType.user)
    async def keno(
        self,
        ctx: Context,
        bet: int,
    ):
        if not await self._check_bet(ctx, bet):
            return
        bal = await get_balance(self.bot.db, ctx.author.id)
        view = KenoView(self, ctx, bet, wallet=int(bal["wallet"]))
        view.message = await self._send_with_hint(ctx, view=view)
