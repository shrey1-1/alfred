# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

import asyncio
import random
import time
from types import SimpleNamespace
from typing import Optional

import discord
from discord import ui, ButtonStyle, TextStyle, SelectOption

from bot.slug.compat import COLORS, EMOJIS
from bot.slug.compat import log
from bot.slug.compat import Context, Embed
from bot.slug.compat import tr, resolve_locale
from cogs.economy.helpers import (
    add_currency,
    remove_currency,
    get_balance,
    fmt_money,
    fmt_short_money,
    add_xp,
    update_quest_progress,
    get_gamble_multiplier,
    roulette_color,
    roulette_color_emoji,
    generate_scratch_grid,
    SCRATCH_SYMBOLS,
    SLOT_SYMBOLS,
    slot_result,
    new_deck,
    draw_card,
    hand_total,
    gambling_payout,
    adjust_luck,
    gambling_loss_amount,
    get_luck,
    luck_payout_multiplier,
)


HISTORY_LIMIT = 6
MIN_BET = 100
MAX_BET = 10_000_000

CRASH_HOUSE_EDGE = 0.28
CRASH_INSTANT_BUST_RATE = 0.20
CRASH_MAX_POINT = 3.5


def _roll_crash_point() -> float:
    h = random.random()
    if h < CRASH_INSTANT_BUST_RATE:
        return 1.0
    raw = (100 * (1 - CRASH_HOUSE_EDGE)) / (1 - h)
    return round(min(CRASH_MAX_POINT, max(1.0, raw / 100)), 2)


class PersistentPlayAgain(
    ui.DynamicItem[ui.Button],
    template=r"^economy:(?P<game>[a-z]+):again:(?P<user>\d+):(?P<bet>\d+)$",
):
    """Stable Play Again button — survives restarts via DynamicItem dispatch."""

    def __init__(self, game: str, user_id: int, bet: int):
        super().__init__(
            ui.Button(
                style=ButtonStyle.primary,
                label="Play Again",
                custom_id=f"economy:{game}:again:{user_id}:{bet}",
            )
        )
        self.game = game
        self.user_id = user_id
        self.bet = bet

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["game"], int(match["user"]), int(match["bet"]))

    async def callback(self, interaction: discord.Interaction):
        bot = interaction.client
        locale = await resolve_locale(
            bot,
            user_id=interaction.user.id,
            guild_id=interaction.guild.id if interaction.guild else None,
        )
        if interaction.user.id != self.user_id:
            return await interaction.response.send_message(
                await tr("cogs.eco.gambling.not_your_game", locale=locale),
                ephemeral=True,
            )
        cmd = bot.get_command(self.game)
        if cmd is None:
            return await interaction.response.send_message(
                await tr("cogs.eco.gambling.game_unavailable", locale=locale, game_name=self.game),
                ephemeral=True,
            )

        buckets = getattr(cmd, "_buckets", None)
        if buckets is not None and buckets.valid:
            fake_msg = SimpleNamespace(
                author=SimpleNamespace(id=interaction.user.id),
                guild=SimpleNamespace(id=interaction.guild_id) if interaction.guild_id else None,
                channel=SimpleNamespace(id=interaction.channel_id),
            )
            now = time.time()
            bucket = buckets.get_bucket(fake_msg, now)
            if bucket is not None:
                retry = bucket.update_rate_limit(now)
                if retry:
                    return await interaction.response.send_message(
                        await tr(
                            "cogs.eco.gambling.rate_limit",
                            locale=locale,
                            retry_seconds=f"{retry:.1f}",
                        ),
                        ephemeral=True,
                    )

        try:
            await interaction.response.defer()
        except Exception:
            pass
        try:
            ctx = await bot.get_context(interaction.message)
            ctx.author = interaction.user
            ctx.command = cmd
            await ctx.invoke(cmd, bet=self.bet)
        except Exception as exc:
            log.exception("[play-again] %s failed: %s", self.game, exc)
            try:
                await interaction.followup.send(
                    await tr("cogs.eco.gambling.play_again_failed", locale=locale, error=str(exc)),
                    ephemeral=True,
                )
            except Exception:
                pass


def _again_button(game: str, user_id: int, bet: int) -> ui.Button:
    """Helper: build a Play Again button whose custom_id maps to PersistentPlayAgain."""
    return ui.Button(
        label="Play Again",
        style=ButtonStyle.primary,
        custom_id=f"economy:{game}:again:{user_id}:{bet}",
    )


def _parse_emoji(value: Optional[str]):
    """Coerce an emoji constant into something Button(emoji=...) accepts.

    `EMOJIS.*` constants are stored as `<:name:id>` / `<a:name:id>` strings;
    discord.py needs a PartialEmoji for those, otherwise the literal text
    ends up rendered inside the button label. Unicode strings pass through.
    """
    if not value:
        return None
    if value.startswith("<") and value.endswith(">"):
        try:
            return discord.PartialEmoji.from_str(value)
        except Exception:
            return None
    return value


async def _timeout_container(ctx, *, refunded: int = 0) -> ui.Container:
    """Build a "took too long" container with the hourglass icon."""
    hg = EMOJIS.CONTEXT.HOURGLASS
    icon = f"{hg} " if hg else ""
    locale = await resolve_locale(
        ctx.bot, user_id=ctx.author.id, guild_id=ctx.guild.id if ctx.guild else None
    )
    if refunded > 0:
        text = await tr(
            "cogs.eco.gambling.timeout_refunded",
            locale=locale,
            user_mention=ctx.author.mention,
            refunded_amount=f"{refunded:,}",
        )
    else:
        text = await tr(
            "cogs.eco.gambling.timeout_closed",
            locale=locale,
            user_mention=ctx.author.mention,
        )
    body = f"{icon}{text}"
    return ui.Container(ui.TextDisplay(body), accent_colour=COLORS.WARN)


async def _ago(timestamp: float, *, locale: str = "en") -> str:
    diff = max(0, int(time.time() - timestamp))
    if diff < 60:
        return await tr("cogs.eco.gambling.ago_just_now", locale=locale)
    if diff < 3600:
        return await tr("cogs.eco.gambling.ago_minutes_v2", locale=locale, minutes=diff // 60)
    if diff < 86400:
        return await tr("cogs.eco.gambling.ago_hours_v2", locale=locale, hours=diff // 3600)
    return await tr("cogs.eco.gambling.ago_days_v2", locale=locale, days=diff // 86400)


DICE_MIN_TARGET = 2
DICE_MAX_TARGET = 98
DICE_HOUSE_EDGE = 0.99


def _dice_calc(target: int, direction: str) -> tuple[float, float]:
    chance = (100 - target) if direction == "over" else target
    chance = max(1, min(99, chance))
    multi = round(DICE_HOUSE_EDGE * 100 / chance, 2)
    return float(chance), multi


class _DiceDirectionSelect(ui.Select):
    def __init__(self, view: "DiceView"):
        self.view_ref = view
        super().__init__(
            placeholder=f"Roll {view.direction.title()}",
            options=[
                SelectOption(label="Roll Over", value="over", default=view.direction == "over"),
                SelectOption(label="Roll Under", value="under", default=view.direction == "under"),
            ],
            min_values=1,
            max_values=1,
        )

    async def callback(self, interaction: discord.Interaction):
        if interaction.user.id != self.view_ref.ctx.author.id:
            locale = await resolve_locale(
                self.view_ref.cog.bot,
                user_id=interaction.user.id,
                guild_id=interaction.guild.id if interaction.guild else None,
            )
            return await interaction.response.send_message(
                await tr("cogs.eco.gambling.dice.not_your_session", locale=locale), ephemeral=True
            )
        self.view_ref.direction = self.values[0]
        self.view_ref.build()
        await interaction.response.edit_message(view=self.view_ref)


class _DiceBetModal(ui.Modal):
    def __init__(
        self,
        view: "DiceView",
        title_text: str = "Change Bet",
    ):
        super().__init__(title=title_text)
        self.view_ref = view
        effective_max = min(100_000, view.wallet)
        self.field = ui.TextInput(
            label=f"Bet ({MIN_BET:,}–{effective_max:,})",
            default=str(view.bet),
            min_length=1,
            max_length=12,
            style=TextStyle.short,
            required=True,
        )
        self.add_item(self.field)

    async def on_submit(self, interaction: discord.Interaction):
        locale = await resolve_locale(
            self.view_ref.cog.bot,
            user_id=interaction.user.id,
            guild_id=interaction.guild.id if interaction.guild else None,
        )
        try:
            new_bet = int(self.field.value.replace(",", "").replace("_", ""))
        except (TypeError, ValueError):
            return await interaction.response.send_message(
                await tr("cogs.eco.gambling.dice.bet_not_number", locale=locale), ephemeral=True
            )
        if new_bet < MIN_BET or new_bet > 100_000:
            return await interaction.response.send_message(
                await tr(
                    "cogs.eco.gambling.dice.bet_out_of_range", locale=locale, min_bet=f"{MIN_BET:,}"
                ),
                ephemeral=True,
            )
        bal = await get_balance(self.view_ref.cog.bot.db, self.view_ref.ctx.author.id)
        wallet = int(bal["wallet"])
        if new_bet > wallet:
            return await interaction.response.send_message(
                await tr(
                    "cogs.eco.gambling.dice.insufficient_funds",
                    locale=locale,
                    wallet_amount=f"{wallet:,}",
                ),
                ephemeral=True,
            )
        self.view_ref.bet = new_bet
        self.view_ref.wallet = int(bal["wallet"])
        self.view_ref.build()
        await interaction.response.edit_message(view=self.view_ref)


class _DiceTargetModal(ui.Modal):
    def __init__(
        self,
        view: "DiceView",
        title_text: str = "Change Target",
    ):
        super().__init__(title=title_text)
        self.view_ref = view
        self.field = ui.TextInput(
            label=f"Target ({DICE_MIN_TARGET}–{DICE_MAX_TARGET})",
            default=str(view.target),
            min_length=1,
            max_length=2,
            style=TextStyle.short,
            required=True,
        )
        self.add_item(self.field)

    async def on_submit(self, interaction: discord.Interaction):
        locale = await resolve_locale(
            self.view_ref.cog.bot,
            user_id=interaction.user.id,
            guild_id=interaction.guild.id if interaction.guild else None,
        )
        try:
            new_target = int(self.field.value)
        except (TypeError, ValueError):
            return await interaction.response.send_message(
                await tr("cogs.eco.gambling.dice.target_not_number", locale=locale), ephemeral=True
            )
        if new_target < DICE_MIN_TARGET or new_target > DICE_MAX_TARGET:
            return await interaction.response.send_message(
                await tr(
                    "cogs.eco.gambling.dice.target_out_of_range",
                    locale=locale,
                    dice_min_target=DICE_MIN_TARGET,
                    dice_max_target=DICE_MAX_TARGET,
                ),
                ephemeral=True,
            )
        self.view_ref.target = new_target
        self.view_ref.build()
        await interaction.response.edit_message(view=self.view_ref)


class DiceView(ui.LayoutView):
    def __init__(self, cog, ctx: Context, bet: int, wallet: int = 0):
        super().__init__(timeout=300)
        self.cog = cog
        self.ctx = ctx
        self.bet = bet
        self.wallet = wallet
        self.target = 50
        self.direction = "over"
        self.history: list[dict] = []
        self.status: Optional[str] = None
        self.ended = False
        self.message: Optional[discord.Message] = None
        self._header_text = (
            "Set your number, call your shot. The roll lands somewhere between **0.00** and **99.99** — "
            "win if it lands the way you predict. Tighter calls pay more, safer calls pay less."
        )
        self.build()

    async def setup_labels(self, ctx: Context):
        locale = await resolve_locale(
            self.cog.bot, user_id=ctx.author.id, guild_id=ctx.guild.id if ctx.guild else None
        )
        self._header_text = await tr("cogs.eco.gambling.dice.header_description", locale=locale)
        self.build()

    async def _refresh_wallet(self):
        bal = await get_balance(self.cog.bot.db, self.ctx.author.id)
        self.wallet = int(bal["wallet"])

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return interaction.user.id == self.ctx.author.id

    def build(self):
        self.clear_items()
        chance, multi = _dice_calc(self.target, self.direction)
        E = EMOJIS.ECONOMY
        coin = E.GAMBLING_COIN
        chips = E.GAMBLING_CHIPS
        up = E.GAMBLING_UP
        down = E.GAMBLING_DOWN
        trend = E.GAMBLING_TREND
        chart = E.GAMBLING_CHART
        dice_icon = E.GAMBLING_DICE
        dir_arrow = up if self.direction == "over" else down

        header = f"## {dice_icon} Dice\n{self._header_text}"
        items: list = [ui.TextDisplay(header)]
        stats = " · ".join(
            [
                f"{coin} **${self.wallet:,}**",
                f"{chips} **${self.bet:,}**",
                f"{dir_arrow} **{self.target}**",
                f"{trend} **{multi:.2f}x**",
                f"{chart} **{chance:.2f}%**",
            ]
        )
        items.append(ui.TextDisplay(stats))
        if self.status:
            items.append(ui.TextDisplay(f"-# {self.status}"))

        if self.history:
            items.append(ui.Separator())
            history_lines = ["**Recent Rolls**"]
            for h in self.history:
                check = EMOJIS.CONTEXT.APPROVE if h["won"] else EMOJIS.CONTEXT.DENY
                arrow = up if h["direction"] == "over" else down
                outcome_color = "+" if h["won"] else "-"
                history_lines.append(
                    f"{check} `{outcome_color} {h['roll']:>5.2f}` "
                    f"{arrow} {h['target']} · {trend} **{h['multi']:.2f}x** · "
                    f"{h['result_text']} -# *{h.get('ago_text', '')}*"
                )
            items.append(ui.TextDisplay("\n".join(history_lines)))

        items.append(ui.Separator())

        roll_btn = ui.Button(label="Roll", style=ButtonStyle.primary, disabled=self.ended)
        roll_btn.callback = self._on_roll
        target_btn = ui.Button(
            label="Change Target", style=ButtonStyle.secondary, disabled=self.ended
        )
        target_btn.callback = self._on_change_target
        end_btn = ui.Button(label="End", style=ButtonStyle.danger, disabled=self.ended)
        end_btn.callback = self._on_end
        items.append(ui.ActionRow(roll_btn, target_btn, end_btn))
        if not self.ended:
            items.append(ui.ActionRow(_DiceDirectionSelect(self)))

        accent = COLORS.APPROVE if (self.history and self.history[0]["won"]) else COLORS.NEUTRAL
        if self.ended:
            accent = COLORS.WARN
        self.add_item(ui.Container(*items, accent_colour=accent))

    async def _on_change_bet(self, interaction: discord.Interaction):
        locale = await resolve_locale(
            self.cog.bot,
            user_id=interaction.user.id,
            guild_id=interaction.guild.id if interaction.guild else None,
        )
        title_text = await tr("cogs.eco.gambling.dice.change_bet_title", locale=locale)
        await interaction.response.send_modal(_DiceBetModal(self, title_text=title_text))

    async def _on_change_target(self, interaction: discord.Interaction):
        locale = await resolve_locale(
            self.cog.bot,
            user_id=interaction.user.id,
            guild_id=interaction.guild.id if interaction.guild else None,
        )
        title_text = await tr("cogs.eco.gambling.dice.change_target_title", locale=locale)
        await interaction.response.send_modal(_DiceTargetModal(self, title_text=title_text))

    async def _on_end(self, interaction: discord.Interaction):
        self.ended = True
        locale = await resolve_locale(
            self.cog.bot,
            user_id=interaction.user.id,
            guild_id=interaction.guild.id if interaction.guild else None,
        )
        self.status = await tr("cogs.eco.gambling.dice.table_closed", locale=locale)
        self.build()
        await interaction.response.edit_message(view=self)
        self.stop()

    async def _on_roll(self, interaction: discord.Interaction):
        locale = await resolve_locale(
            self.cog.bot,
            user_id=interaction.user.id,
            guild_id=interaction.guild.id if interaction.guild else None,
        )
        if self.ended:
            return await interaction.response.send_message(
                await tr("cogs.eco.gambling.session_ended", locale=locale), ephemeral=True
            )
        await interaction.response.defer()
        db = self.cog.bot.db
        user_id = self.ctx.author.id
        bal = await get_balance(db, user_id)
        self.wallet = int(bal["wallet"])
        if bal["wallet"] < self.bet:
            self.status = await tr(
                "cogs.eco.gambling.not_enough_dallars", locale=locale, needed_amount=f"{self.bet:,}"
            )
            self.build()
            return await interaction.edit_original_response(view=self)

        ok = await remove_currency(db, user_id, self.bet)
        if not ok:
            self.status = await tr("cogs.eco.gambling.could_not_deduct", locale=locale)
            self.build()
            return await interaction.edit_original_response(view=self)

        roll = round(random.uniform(0, 99.99), 2)
        chance, multi = _dice_calc(self.target, self.direction)
        won = (roll > self.target) if self.direction == "over" else (roll < self.target)
        if won:
            gross = int(self.bet * multi)
            payout, mult = await gambling_payout(db, self.cog.bot.redis, user_id, self.bet, gross)
            net = payout - self.bet
            tag = "" if mult >= 0.99 else f" *(luck adj {mult:.0%})*"
            result_text = await tr(
                "cogs.eco.gambling.dice.history_won",
                locale=locale,
                net_amount=f"{net:,}",
                luck_tag=tag,
            )
        else:
            await adjust_luck(self.cog.bot.redis, user_id, -0.6)
            lost, refund = await gambling_loss_amount(db, user_id, self.bet)
            payout = 0
            result_text = await tr(
                "cogs.eco.gambling.dice.history_lost", locale=locale, lost_amount=f"{lost:,}"
            )

        now = time.time()
        ago_text = await _ago(now, locale=locale)
        self.history.insert(
            0,
            {
                "roll": roll,
                "target": self.target,
                "direction": self.direction,
                "multi": multi,
                "won": won,
                "result_text": result_text,
                "ts": now,
                "ago_text": ago_text,
            },
        )
        self.history = self.history[:HISTORY_LIMIT]
        self.status = None
        try:
            tx_amount = (payout - self.bet) if won else -lost
            await db.execute(
                "INSERT INTO economy.transactions (user_id, type, amount, currency, description) VALUES ($1, 'dice', $2, 'aura', $3)",
                user_id,
                tx_amount,
                f"dice {self.direction} {self.target}: rolled {roll:.2f}",
            )
        except Exception:
            log.exception("dice transaction insert failed")
        await add_xp(db, user_id, 5)
        await update_quest_progress(db, user_id, "gamble_count")
        await self._refresh_wallet()
        self.build()
        await interaction.edit_original_response(view=self)

    async def on_timeout(self):
        if self.ended:
            return
        self.ended = True
        try:
            self.clear_items()
            self.add_item(await _timeout_container(self.ctx))
            if self.message:
                await self.message.edit(view=self)
        except Exception:
            pass


GRID_SIZE = 25
GRID_COLS = 5
MINES_HOUSE_EDGE = 0.97
MIN_MINES = 3
MAX_MINES = 24


def _mines_multiplier(mines: int, gems_found: int) -> float:
    if gems_found == 0:
        return 1.0
    multi = 1.0
    for i in range(gems_found):
        safe = GRID_SIZE - mines - i
        total = GRID_SIZE - i
        if safe <= 0:
            return float("inf")
        multi *= total / safe
    return multi * MINES_HOUSE_EDGE


class _MinesBetModal(ui.Modal):
    def __init__(
        self,
        view: "MinesView",
        title_text: str = "Change Bet",
    ):
        super().__init__(title=title_text)
        self.view_ref = view
        effective_max = min(100_000, view.wallet)
        self.field = ui.TextInput(
            label=f"Bet ({MIN_BET:,}–{effective_max:,})",
            default=str(view.bet),
            min_length=1,
            max_length=12,
            style=TextStyle.short,
            required=True,
        )
        self.add_item(self.field)

    async def on_submit(self, interaction: discord.Interaction):
        locale = await resolve_locale(
            self.view_ref.cog.bot,
            user_id=interaction.user.id,
            guild_id=interaction.guild.id if interaction.guild else None,
        )
        try:
            new_bet = int(self.field.value.replace(",", "").replace("_", ""))
        except (TypeError, ValueError):
            return await interaction.response.send_message(
                await tr("cogs.eco.gambling.mines.bet_not_number", locale=locale), ephemeral=True
            )
        if new_bet < MIN_BET or new_bet > 100_000:
            return await interaction.response.send_message(
                await tr(
                    "cogs.eco.gambling.mines.bet_out_of_range",
                    locale=locale,
                    min_bet=f"{MIN_BET:,}",
                ),
                ephemeral=True,
            )
        bal = await get_balance(self.view_ref.cog.bot.db, self.view_ref.ctx.author.id)
        wallet = int(bal["wallet"])
        if new_bet > wallet:
            return await interaction.response.send_message(
                await tr(
                    "cogs.eco.gambling.mines.insufficient_funds",
                    locale=locale,
                    wallet_amount=f"{wallet:,}",
                ),
                ephemeral=True,
            )
        self.view_ref.bet = new_bet
        self.view_ref.wallet = wallet
        self.view_ref.build()
        await interaction.response.edit_message(view=self.view_ref)


class _MinesCountModal(ui.Modal):
    def __init__(
        self,
        view: "MinesView",
        title_text: str = "Change Mine Count",
    ):
        super().__init__(title=title_text)
        self.view_ref = view
        self.field = ui.TextInput(
            label=f"Mines ({MIN_MINES}–{MAX_MINES})",
            default=str(view.mine_count),
            min_length=1,
            max_length=2,
            style=TextStyle.short,
            required=True,
        )
        self.add_item(self.field)

    async def on_submit(self, interaction: discord.Interaction):
        locale = await resolve_locale(
            self.view_ref.cog.bot,
            user_id=interaction.user.id,
            guild_id=interaction.guild.id if interaction.guild else None,
        )
        try:
            new_count = int(self.field.value)
        except (TypeError, ValueError):
            return await interaction.response.send_message(
                await tr("cogs.eco.gambling.mines.count_not_number", locale=locale), ephemeral=True
            )
        if new_count < MIN_MINES or new_count > MAX_MINES:
            return await interaction.response.send_message(
                await tr(
                    "cogs.eco.gambling.mines.count_out_of_range",
                    locale=locale,
                    min_mines=MIN_MINES,
                    max_mines=MAX_MINES,
                ),
                ephemeral=True,
            )
        self.view_ref.mine_count = new_count
        self.view_ref.mines = set(random.sample(range(GRID_SIZE), new_count))
        self.view_ref.build()
        await interaction.response.edit_message(view=self.view_ref)


class MinesView(ui.LayoutView):
    def __init__(
        self,
        cog,
        ctx: Context,
        bet: int,
        mine_count: int = 3,
        wallet: int = 0,
    ):
        super().__init__(timeout=600)
        self.cog = cog
        self.ctx = ctx
        self.bet = bet
        self.wallet = wallet
        self.mine_count = mine_count
        self.message: Optional[discord.Message] = None
        self.mines: set[int] = set(random.sample(range(GRID_SIZE), mine_count))
        self.revealed: set[int] = set()
        self.gems_found = 0
        self.bet_locked = False
        self.game_over = False
        self.cashed_out = False
        self.outcome_text: Optional[str] = None
        self.outcome_emoji: Optional[str] = None
        self._estimated_payout: int = 0
        self._header_text = (
            "Plant some mines, then start digging. Every safe pick boosts your payout — "
            "cash out before greed catches up. One wrong tile and the round's done."
        )
        self.build()

    async def setup_labels(self, ctx: Context):
        locale = await resolve_locale(
            self.cog.bot, user_id=ctx.author.id, guild_id=ctx.guild.id if ctx.guild else None
        )
        self._header_text = await tr("cogs.eco.gambling.mines.header_description", locale=locale)
        self.build()

    async def _refresh_wallet(self):
        bal = await get_balance(self.cog.bot.db, self.ctx.author.id)
        self.wallet = int(bal["wallet"])
        await self._update_estimated_payout()

    async def _update_estimated_payout(self):
        """Pre-compute the estimated cash out amount including luck adjustment."""
        gross = int(self.bet * self.current_multi)
        if gross > self.bet:
            luck = await get_luck(self.cog.bot.redis, self.ctx.author.id)
            mult = luck_payout_multiplier(luck)
            self._estimated_payout = max(0, int(gross * mult))
        else:
            self._estimated_payout = gross

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return interaction.user.id == self.ctx.author.id

    @property
    def current_multi(self) -> float:
        return _mines_multiplier(self.mine_count, self.gems_found)

    @property
    def safe_total(self) -> int:
        return GRID_SIZE - self.mine_count

    def build(self):
        self.clear_items()
        E = EMOJIS.ECONOMY
        coin = E.GAMBLING_COIN
        chips = E.GAMBLING_CHIPS
        bomb = E.GAMBLING_BOMB or "💣"
        trend = E.GAMBLING_TREND

        header = f"## {bomb} Mines\n{self._header_text}"
        stats = " · ".join(
            [
                f"{coin} **${self.wallet:,}**",
                f"{chips} **${self.bet:,}**",
                f"{bomb} **{self.mine_count}**",
                f"{trend} **{self.current_multi:.2f}x**",
                f"**{self.gems_found}/{self.safe_total}** clean",
            ]
        )
        items: list = [
            ui.TextDisplay(header),
            ui.TextDisplay(stats),
            ui.Separator(),
        ]

        for row in range(GRID_COLS):
            tile_buttons = []
            for col in range(GRID_COLS):
                idx = row * GRID_COLS + col
                tile_buttons.append(self._tile_button(idx))
            items.append(ui.ActionRow(*tile_buttons))

        items.append(ui.Separator())

        if self.game_over:
            label = self.outcome_text or "Game over"
            style = ButtonStyle.success if self.cashed_out else ButtonStyle.danger
            outcome_btn = ui.Button(
                label=label,
                style=style,
                disabled=True,
                emoji=_parse_emoji(self.outcome_emoji),
            )
            items.append(ui.ActionRow(outcome_btn))
        else:
            cash_btn = ui.Button(
                label=(
                    f"Cash Out (${self._estimated_payout:,})" if self.gems_found > 0 else "Cash Out"
                ),
                style=ButtonStyle.success,
                disabled=self.gems_found == 0,
            )
            cash_btn.callback = self._on_cash_out
            mines_btn = ui.Button(
                label="Change Mines", style=ButtonStyle.secondary, disabled=self.bet_locked
            )
            mines_btn.callback = self._on_change_mines
            end_btn = ui.Button(label="End", style=ButtonStyle.danger)
            end_btn.callback = self._on_end
            items.append(ui.ActionRow(cash_btn, mines_btn, end_btn))

        if self.game_over:
            accent = COLORS.APPROVE if self.cashed_out else COLORS.DENY
        else:
            accent = COLORS.NEUTRAL
        self.add_item(ui.Container(*items, accent_colour=accent))

    def _tile_button(self, idx: int) -> ui.Button:
        revealed = idx in self.revealed
        is_mine_revealed = self.game_over and idx in self.mines
        if revealed:
            gem_emoji = _parse_emoji(EMOJIS.ECONOMY.GAMBLING_GEM) or "💎"
            btn = ui.Button(
                emoji=gem_emoji,
                style=ButtonStyle.success,
                disabled=True,
            )
        elif is_mine_revealed:
            mine_emoji = _parse_emoji(EMOJIS.ECONOMY.GAMBLING_MINES) or "💥"
            btn = ui.Button(
                emoji=mine_emoji,
                style=ButtonStyle.danger,
                disabled=True,
            )
        elif self.game_over:
            btn = ui.Button(label="?", style=ButtonStyle.secondary, disabled=True)
        else:
            btn = ui.Button(label="?", style=ButtonStyle.secondary)
            btn.callback = self._make_tile_callback(idx)
        return btn

    def _make_tile_callback(self, idx: int):
        async def _cb(interaction: discord.Interaction):
            if getattr(self, "_processing", False) or self.game_over or idx in self.revealed:
                return
            self._processing = True
            try:
                await _inner_cb(interaction)
            finally:
                self._processing = False

        async def _inner_cb(interaction: discord.Interaction):
            if self.game_over:
                try:
                    await interaction.response.defer()
                except Exception:
                    pass
                return

            db = self.cog.bot.db
            locale = await resolve_locale(
                self.cog.bot,
                user_id=interaction.user.id,
                guild_id=interaction.guild.id if interaction.guild else None,
            )
            if not self.bet_locked:
                bal = await get_balance(db, self.ctx.author.id)
                if bal["wallet"] < self.bet:
                    return await interaction.response.send_message(
                        await tr(
                            "cogs.eco.gambling.mines.insufficient_wallet",
                            locale=locale,
                            wallet_amount=f"{bal['wallet']:,}",
                        ),
                        ephemeral=True,
                    )
                ok = await remove_currency(db, self.ctx.author.id, self.bet)
                if not ok:
                    return await interaction.response.send_message(
                        await tr("cogs.eco.gambling.could_not_deduct", locale=locale),
                        ephemeral=True,
                    )
                self.bet_locked = True
            if idx in self.mines:
                self.game_over = True
                self.cashed_out = False
                self.outcome_emoji = (
                    EMOJIS.ECONOMY.GAMBLING_EXPLODE or EMOJIS.ECONOMY.GAMBLING_MINES or "💥"
                )
                lost, refund = await gambling_loss_amount(db, self.ctx.author.id, self.bet)
                self.outcome_text = await tr(
                    "cogs.eco.gambling.mines.hit_mine", locale=locale, lost_amount=f"{lost:,}"
                )
                await adjust_luck(self.cog.bot.redis, self.ctx.author.id, -0.6)
                try:
                    await self.cog.bot.db.execute(
                        "INSERT INTO economy.transactions (user_id, type, amount, currency, description) VALUES ($1, 'mines', $2, 'aura', $3)",
                        self.ctx.author.id,
                        -lost,
                        f"mines: {self.mine_count} mines, hit at tile {idx}",
                    )
                except Exception:
                    log.exception("mines loss tx insert failed")
                await add_xp(self.cog.bot.db, self.ctx.author.id, 3)
                await update_quest_progress(self.cog.bot.db, self.ctx.author.id, "gamble_count")
                await self._refresh_wallet()
                self.build()
                try:
                    await interaction.response.edit_message(view=self)
                except Exception:
                    try:
                        await interaction.followup.edit_message(interaction.message.id, view=self)
                    except Exception:
                        pass
                self.stop()
                return
            self.revealed.add(idx)
            self.gems_found += 1
            await self._refresh_wallet()
            if self.gems_found >= self.safe_total:
                await self._cash_out_internal(interaction, auto=True)
                return
            self.build()
            try:
                await interaction.response.edit_message(view=self)
            except Exception:
                try:
                    await interaction.followup.edit_message(interaction.message.id, view=self)
                except Exception:
                    pass

        return _cb

    async def _on_cash_out(self, interaction: discord.Interaction):
        if getattr(self, "_processing", False) or self.gems_found == 0 or self.game_over:
            return
        self._processing = True
        try:
            await self._cash_out_internal(interaction)
        finally:
            self._processing = False

    async def _cash_out_internal(self, interaction: discord.Interaction, *, auto: bool = False):
        if not interaction.response.is_done():
            await interaction.response.defer()
        gross = int(self.bet * self.current_multi)
        db = self.cog.bot.db
        winnings, _ = await gambling_payout(
            db, self.cog.bot.redis, self.ctx.author.id, self.bet, gross
        )
        net = winnings - self.bet
        try:
            await db.execute(
                "INSERT INTO economy.transactions (user_id, type, amount, currency, description) VALUES ($1, 'mines', $2, 'aura', $3)",
                self.ctx.author.id,
                net,
                f"mines: cashed out {self.gems_found} gems × {self.current_multi:.2f}",
            )
        except Exception:
            log.exception("mines cashout tx insert failed")
        await add_xp(db, self.ctx.author.id, 10)
        await update_quest_progress(db, self.ctx.author.id, "gamble_count")
        await self._refresh_wallet()
        self.cashed_out = True
        self.game_over = True
        prefix = "Cleared the board!" if auto else "Cashed out"
        self.outcome_text = f"{prefix} (${winnings:,})"
        self.build()
        await interaction.edit_original_response(view=self)
        self.stop()

    async def _on_change_bet(self, interaction: discord.Interaction):
        locale = await resolve_locale(
            self.cog.bot,
            user_id=interaction.user.id,
            guild_id=interaction.guild.id if interaction.guild else None,
        )
        if self.bet_locked:
            return await interaction.response.send_message(
                await tr("cogs.eco.gambling.mines.bet_locked", locale=locale), ephemeral=True
            )
        title_text = await tr("cogs.eco.gambling.mines.change_bet_title", locale=locale)
        await interaction.response.send_modal(_MinesBetModal(self, title_text=title_text))

    async def _on_change_mines(self, interaction: discord.Interaction):
        locale = await resolve_locale(
            self.cog.bot,
            user_id=interaction.user.id,
            guild_id=interaction.guild.id if interaction.guild else None,
        )
        if self.bet_locked:
            return await interaction.response.send_message(
                await tr("cogs.eco.gambling.mines.count_locked", locale=locale), ephemeral=True
            )
        title_text = await tr("cogs.eco.gambling.mines.change_count_title", locale=locale)
        await interaction.response.send_modal(_MinesCountModal(self, title_text=title_text))

    async def _on_end(self, interaction: discord.Interaction):
        locale = await resolve_locale(
            self.cog.bot,
            user_id=interaction.user.id,
            guild_id=interaction.guild.id if interaction.guild else None,
        )
        if self.bet_locked and not self.game_over:
            return await interaction.response.send_message(
                await tr("cogs.eco.gambling.mines.cant_end_game", locale=locale),
                ephemeral=True,
            )
        self.game_over = True
        self.outcome_text = await tr("cogs.eco.gambling.session_ended", locale=locale)
        self.build()
        await interaction.response.edit_message(view=self)
        self.stop()

    async def on_timeout(self):
        if self.game_over:
            return
        self.game_over = True
        refunded = 0
        if self.bet_locked and self.gems_found > 0:
            try:
                gross = int(self.bet * self.current_multi)
                await gambling_payout(
                    self.cog.bot.db, self.cog.bot.redis, self.ctx.author.id, self.bet, gross
                )
                self.cashed_out = True
            except Exception:
                pass
        elif self.bet_locked:
            try:
                await add_currency(self.cog.bot.db, self.ctx.author.id, self.bet)
                refunded = self.bet
            except Exception:
                pass
        try:
            self.clear_items()
            self.add_item(await _timeout_container(self.ctx, refunded=refunded))
            if self.message:
                await self.message.edit(view=self)
        except Exception:
            pass


class CoinflipView(ui.LayoutView):
    def __init__(self, cog, ctx: Context, bet: int, wallet: int = 0):
        super().__init__(timeout=60)
        self.cog = cog
        self.ctx = ctx
        self.bet = bet
        self.wallet = wallet
        self.outcome: Optional[str] = None
        self.won: Optional[bool] = None
        self.flipped: Optional[str] = None
        self.choice: Optional[str] = None
        self.message: Optional[discord.Message] = None
        self._header_text = "Pick heads or tails. 50/50 — double or nothing."
        self.build()

    async def setup_labels(self, ctx: Context):
        locale = await resolve_locale(
            self.cog.bot, user_id=ctx.author.id, guild_id=ctx.guild.id if ctx.guild else None
        )
        self._header_text = await tr("cogs.eco.gambling.coinflip.header_description", locale=locale)
        self.build()

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return interaction.user.id == self.ctx.author.id

    def build(self):
        self.clear_items()
        E = EMOJIS.ECONOMY
        coin = E.GAMBLING_COIN
        chips = E.GAMBLING_CHIPS

        header = f"## {coin} Coinflip\n{self._header_text}"
        stats = f"{coin} **${self.wallet:,}** · {chips} **${self.bet:,}**"
        items: list = [ui.TextDisplay(header), ui.TextDisplay(stats)]

        if self.outcome:
            items.append(ui.Separator())
            items.append(ui.TextDisplay(self.outcome))

        items.append(ui.Separator())
        if self.won is None:
            heads = ui.Button(label="Heads", style=ButtonStyle.primary)
            heads.callback = self._make_flip("heads")
            tails = ui.Button(label="Tails", style=ButtonStyle.secondary)
            tails.callback = self._make_flip("tails")
            items.append(ui.ActionRow(heads, tails))
        else:
            again = _again_button("coinflip", self.ctx.author.id, self.bet)
            items.append(ui.ActionRow(again))
            self.timeout = None

        accent = (
            COLORS.APPROVE if self.won else (COLORS.DENY if self.won is False else COLORS.NEUTRAL)
        )
        self.add_item(ui.Container(*items, accent_colour=accent))

    def _make_flip(self, choice: str):
        async def _cb(interaction: discord.Interaction):
            if getattr(self, "_processing", False) or self.won is not None:
                return await interaction.response.defer()
            self._processing = True
            try:
                await interaction.response.defer()
                db = self.cog.bot.db
                user_id = self.ctx.author.id
                locale = await resolve_locale(
                    self.cog.bot,
                    user_id=interaction.user.id,
                    guild_id=interaction.guild.id if interaction.guild else None,
                )
                bal = await get_balance(db, user_id)
                self.wallet = int(bal["wallet"])
                if bal["wallet"] < self.bet:
                    self.outcome = await tr(
                        "cogs.eco.gambling.coinflip.not_enough",
                        locale=locale,
                        needed_amount=f"{self.bet:,}",
                    )
                    self.build()
                    return await interaction.edit_original_response(view=self)
                ok = await remove_currency(db, user_id, self.bet)
                if not ok:
                    self.outcome = await tr(
                        "cogs.eco.gambling.coinflip.deduct_failed", locale=locale
                    )
                    self.build()
                    return await interaction.edit_original_response(view=self)

                result = random.choice(["heads", "tails"])
                self.choice = choice
                self.flipped = result
                self.won = choice == result
                multi = await get_gamble_multiplier(db, user_id)
                if self.won:
                    gross = int(self.bet * 2 * multi)
                    payout, _ = await gambling_payout(
                        db, self.cog.bot.redis, user_id, self.bet, gross
                    )
                    net = payout - self.bet
                    self.outcome = await tr(
                        "cogs.eco.gambling.coinflip.won",
                        locale=locale,
                        result=result.upper(),
                        winnings=f"{net:,}",
                    )
                else:
                    await adjust_luck(self.cog.bot.redis, user_id, -0.6)
                    lost, refund = await gambling_loss_amount(db, user_id, self.bet)
                    payout = 0
                    self.outcome = await tr(
                        "cogs.eco.gambling.coinflip.lost",
                        locale=locale,
                        result=result.upper(),
                        choice=choice.upper(),
                        lost_amount=f"{lost:,}",
                    )
                try:
                    await db.execute(
                        "INSERT INTO economy.transactions (user_id, type, amount, currency, description) VALUES ($1, 'coinflip', $2, 'aura', $3)",
                        user_id,
                        (payout - self.bet) if self.won else -lost,
                        f"coinflip: called {choice}, landed {result}",
                    )
                except Exception:
                    log.exception("coinflip tx failed")
                await add_xp(db, user_id, 5)
                await update_quest_progress(db, user_id, "gamble_count")
                bal = await get_balance(db, user_id)
                self.wallet = int(bal["wallet"])
                self.build()
                await interaction.edit_original_response(view=self)
            except Exception:
                log.exception("coinflip flip failed")
                try:
                    err_locale = await resolve_locale(
                        self.cog.bot,
                        user_id=interaction.user.id,
                        guild_id=interaction.guild.id if interaction.guild else None,
                    )
                    await interaction.followup.send(
                        await tr("cogs.eco.gambling.generic_error", locale=err_locale),
                        ephemeral=True,
                    )
                except Exception:
                    pass
            finally:
                self._processing = False

        return _cb

    async def _on_again(self, interaction: discord.Interaction):
        self.outcome = None
        self.won = None
        self.flipped = None
        self.choice = None
        self.build()
        await interaction.response.edit_message(view=self)

    async def on_timeout(self):
        if self.message is None:
            return
        try:
            self.clear_items()
            self.add_item(await _timeout_container(self.ctx))
            await self.message.edit(view=self)
        except Exception:
            pass


class RPSView(ui.LayoutView):
    _BEATS = {"rock": "scissors", "paper": "rock", "scissors": "paper"}
    _CHOICES = ("rock", "paper", "scissors")

    def __init__(self, cog, ctx: Context, bet: int, wallet: int = 0):
        super().__init__(timeout=60)
        self.cog = cog
        self.ctx = ctx
        self.bet = bet
        self.wallet = wallet
        self.outcome: Optional[str] = None
        self.result: Optional[str] = None
        self.message: Optional[discord.Message] = None
        self._title_text = "Rock Paper Scissors"
        self._header_text = "Beat the bot. Tie returns your bet, win pays double, loss takes it."
        self.build()

    async def setup_labels(self, ctx: Context):
        locale = await resolve_locale(
            self.cog.bot, user_id=ctx.author.id, guild_id=ctx.guild.id if ctx.guild else None
        )
        self._title_text = await tr("cogs.eco.gambling.rps.title", locale=locale)
        self._header_text = await tr("cogs.eco.gambling.rps.header_description", locale=locale)
        self.build()

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return interaction.user.id == self.ctx.author.id

    def build(self):
        self.clear_items()
        E = EMOJIS.ECONOMY
        coin = E.GAMBLING_COIN
        chips = E.GAMBLING_CHIPS

        header = f"## {self._title_text}\n{self._header_text}"
        stats = f"{coin} **${self.wallet:,}** · {chips} **${self.bet:,}**"
        items: list = [ui.TextDisplay(header), ui.TextDisplay(stats)]

        if self.outcome:
            items.append(ui.Separator())
            items.append(ui.TextDisplay(self.outcome))

        items.append(ui.Separator())
        if self.result is None:
            buttons = []
            for c in self._CHOICES:
                btn = ui.Button(label=c.title(), style=ButtonStyle.secondary)
                btn.callback = self._make_play(c)
                buttons.append(btn)
            items.append(ui.ActionRow(*buttons))
        else:
            again = _again_button("rps", self.ctx.author.id, self.bet)
            items.append(ui.ActionRow(again))
            self.timeout = None

        accent = (
            COLORS.APPROVE
            if self.result == "win"
            else (COLORS.DENY if self.result == "loss" else COLORS.NEUTRAL)
        )
        self.add_item(ui.Container(*items, accent_colour=accent))

    def _make_play(self, choice: str):
        async def _cb(interaction: discord.Interaction):
            if getattr(self, "_processing", False) or self.result is not None:
                return await interaction.response.defer()
            self._processing = True
            try:
                await interaction.response.defer()
                db = self.cog.bot.db
                user_id = self.ctx.author.id
                locale = await resolve_locale(
                    self.cog.bot,
                    user_id=interaction.user.id,
                    guild_id=interaction.guild.id if interaction.guild else None,
                )
                bal = await get_balance(db, user_id)
                self.wallet = int(bal["wallet"])
                if bal["wallet"] < self.bet:
                    self.outcome = await tr(
                        "cogs.eco.gambling.rps.not_enough",
                        locale=locale,
                        needed_amount=f"{self.bet:,}",
                    )
                    self.build()
                    return await interaction.edit_original_response(view=self)
                ok = await remove_currency(db, user_id, self.bet)
                if not ok:
                    self.outcome = await tr("cogs.eco.gambling.rps.deduct_failed", locale=locale)
                    self.build()
                    return await interaction.edit_original_response(view=self)

                bot_choice = random.choice(self._CHOICES)
                tx_amount: int
                if choice == bot_choice:
                    self.result = "tie"
                    await add_currency(db, user_id, self.bet)
                    self.outcome = await tr(
                        "cogs.eco.gambling.rps.tie",
                        locale=locale,
                        choice=choice.title(),
                        bot_choice=bot_choice.title(),
                    )
                    tx_amount = 0
                elif self._BEATS[choice] == bot_choice:
                    self.result = "win"
                    multi = await get_gamble_multiplier(db, user_id)
                    gross = int(self.bet * 2 * multi)
                    payout, _ = await gambling_payout(
                        db, self.cog.bot.redis, user_id, self.bet, gross
                    )
                    net = payout - self.bet
                    self.outcome = await tr(
                        "cogs.eco.gambling.rps.won",
                        locale=locale,
                        choice=choice.title(),
                        bot_choice=bot_choice.title(),
                        winnings=f"{net:,}",
                    )
                    tx_amount = net
                else:
                    self.result = "loss"
                    await adjust_luck(self.cog.bot.redis, user_id, -0.6)
                    lost, refund = await gambling_loss_amount(db, user_id, self.bet)
                    self.outcome = await tr(
                        "cogs.eco.gambling.rps.lost",
                        locale=locale,
                        choice=choice.title(),
                        bot_choice=bot_choice.title(),
                        lost_amount=f"{lost:,}",
                    )
                    tx_amount = -lost

                try:
                    await db.execute(
                        "INSERT INTO economy.transactions (user_id, type, amount, currency, description) VALUES ($1, 'rps', $2, 'aura', $3)",
                        user_id,
                        tx_amount,
                        f"rps: {choice} vs {bot_choice} ({self.result})",
                    )
                except Exception:
                    log.exception("rps tx failed")
                await add_xp(db, user_id, 5)
                await update_quest_progress(db, user_id, "gamble_count")
                bal = await get_balance(db, user_id)
                self.wallet = int(bal["wallet"])
                self.build()
                await interaction.edit_original_response(view=self)
            except Exception:
                log.exception("rps play failed")
                try:
                    err_locale = await resolve_locale(
                        self.cog.bot,
                        user_id=interaction.user.id,
                        guild_id=interaction.guild.id if interaction.guild else None,
                    )
                    await interaction.followup.send(
                        await tr("cogs.eco.gambling.generic_error", locale=err_locale),
                        ephemeral=True,
                    )
                except Exception:
                    pass
            finally:
                self._processing = False

        return _cb

    async def _on_again(self, interaction: discord.Interaction):
        self.outcome = None
        self.result = None
        self.build()
        await interaction.response.edit_message(view=self)

    async def on_timeout(self):
        if self.message is None:
            return
        try:
            self.clear_items()
            self.add_item(await _timeout_container(self.ctx))
            await self.message.edit(view=self)
        except Exception:
            pass


class HighLowView(ui.LayoutView):
    def __init__(self, cog, ctx: Context, bet: int, wallet: int = 0):
        super().__init__(timeout=60)
        self.cog = cog
        self.ctx = ctx
        self.bet = bet
        self.wallet = wallet
        self.hint = random.randint(15, 85)
        self.secret: Optional[int] = None
        self.outcome: Optional[str] = None
        self.won: Optional[bool] = None
        self.message: Optional[discord.Message] = None
        self._title_text = "High Low"
        self._header_text = "Bot picks a hidden number 1–100. Guess if the secret is **higher** or **lower** than the hint."
        self._hint_label_tmpl = "Hint **{hint}**"
        self.build()

    async def setup_labels(self, ctx: Context):
        locale = await resolve_locale(
            self.cog.bot, user_id=ctx.author.id, guild_id=ctx.guild.id if ctx.guild else None
        )
        self._title_text = await tr("cogs.eco.gambling.highlow.title", locale=locale)
        self._header_text = await tr("cogs.eco.gambling.highlow.header_description", locale=locale)
        self._hint_label_tmpl = await tr(
            "cogs.eco.gambling.highlow.hint_label", locale=locale, hint="{hint}"
        )
        self.build()

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return interaction.user.id == self.ctx.author.id

    def build(self):
        self.clear_items()
        E = EMOJIS.ECONOMY
        coin = E.GAMBLING_COIN
        chips = E.GAMBLING_CHIPS
        up = E.GAMBLING_UP
        down = E.GAMBLING_DOWN

        header = f"## {self._title_text}\n{self._header_text}"
        hint_label = self._hint_label_tmpl.format(hint=self.hint)
        stats = f"{coin} **${self.wallet:,}** · {chips} **${self.bet:,}** · {hint_label}"
        items: list = [ui.TextDisplay(header), ui.TextDisplay(stats)]

        if self.outcome:
            items.append(ui.Separator())
            items.append(ui.TextDisplay(self.outcome))

        items.append(ui.Separator())
        if self.won is None:
            higher_multi = 95.0 / (100 - self.hint + 1)
            lower_multi = 95.0 / self.hint
            higher = ui.Button(
                label=f"Higher ({higher_multi:.2f}x)",
                style=ButtonStyle.primary,
                emoji=up if up else None,
            )
            higher.callback = self._make_guess("higher")
            lower = ui.Button(
                label=f"Lower ({lower_multi:.2f}x)",
                style=ButtonStyle.secondary,
                emoji=down if down else None,
            )
            lower.callback = self._make_guess("lower")
            items.append(ui.ActionRow(higher, lower))
        else:
            again = _again_button("highlow", self.ctx.author.id, self.bet)
            items.append(ui.ActionRow(again))
            self.timeout = None

        accent = (
            COLORS.APPROVE if self.won else (COLORS.DENY if self.won is False else COLORS.NEUTRAL)
        )
        self.add_item(ui.Container(*items, accent_colour=accent))

    def _make_guess(self, guess: str):
        async def _cb(interaction: discord.Interaction):
            if getattr(self, "_processing", False) or self.won is not None:
                return await interaction.response.defer()
            self._processing = True
            self.won = False
            try:
                await interaction.response.defer()
                await _inner_cb(interaction)
            except Exception:
                log.exception("highlow guess failed")
                try:
                    err_locale = await resolve_locale(
                        self.cog.bot,
                        user_id=interaction.user.id,
                        guild_id=interaction.guild.id if interaction.guild else None,
                    )
                    await interaction.followup.send(
                        await tr("cogs.eco.gambling.generic_error", locale=err_locale),
                        ephemeral=True,
                    )
                except Exception:
                    pass
            finally:
                self._processing = False

        async def _inner_cb(interaction: discord.Interaction):
            db = self.cog.bot.db
            user_id = self.ctx.author.id
            locale = await resolve_locale(
                self.cog.bot,
                user_id=interaction.user.id,
                guild_id=interaction.guild.id if interaction.guild else None,
            )
            bal = await get_balance(db, user_id)
            self.wallet = int(bal["wallet"])
            if bal["wallet"] < self.bet:
                self.won = None
                self.outcome = await tr(
                    "cogs.eco.gambling.highlow.not_enough",
                    locale=locale,
                    needed_amount=f"{self.bet:,}",
                )
                self.build()
                return await interaction.edit_original_response(view=self)
            ok = await remove_currency(db, user_id, self.bet)
            if not ok:
                self.won = None
                self.outcome = await tr("cogs.eco.gambling.highlow.deduct_failed", locale=locale)
                self.build()
                return await interaction.edit_original_response(view=self)

            secret = random.randint(1, 100)
            self.secret = secret
            won = (
                (guess == "higher" and secret > self.hint)
                or (guess == "lower" and secret < self.hint)
                or (secret == self.hint)
            )
            self.won = won
            if won:
                base_chance = (100 - self.hint + 1) if guess == "higher" else self.hint
                base_multi = 95.0 / base_chance
                multi = await get_gamble_multiplier(db, user_id)
                gross = int(self.bet * base_multi * multi)
                payout, _ = await gambling_payout(db, self.cog.bot.redis, user_id, self.bet, gross)
                net = payout - self.bet
                tie = (
                    (await tr("cogs.eco.gambling.highlow.tie_counts", locale=locale))
                    if secret == self.hint
                    else ""
                )
                self.outcome = await tr(
                    "cogs.eco.gambling.highlow.won",
                    locale=locale,
                    secret=secret,
                    guess=guess,
                    tie_text=tie,
                    winnings=f"{net:,}",
                )
                tx_amount = net
            else:
                await adjust_luck(self.cog.bot.redis, user_id, -0.6)
                lost, refund = await gambling_loss_amount(db, user_id, self.bet)
                self.outcome = await tr(
                    "cogs.eco.gambling.highlow.lost",
                    locale=locale,
                    secret=secret,
                    guess=guess,
                    lost_amount=f"{lost:,}",
                )
                tx_amount = -lost
            try:
                await db.execute(
                    "INSERT INTO economy.transactions (user_id, type, amount, currency, description) VALUES ($1, 'highlow', $2, 'aura', $3)",
                    user_id,
                    tx_amount,
                    f"highlow: hint {self.hint}, secret {secret}, guess {guess}",
                )
            except Exception:
                log.exception("highlow tx failed")
            await add_xp(db, user_id, 5)
            await update_quest_progress(db, user_id, "gamble_count")
            bal = await get_balance(db, user_id)
            self.wallet = int(bal["wallet"])
            self.build()
            await interaction.edit_original_response(view=self)

        return _cb

    async def _on_again(self, interaction: discord.Interaction):
        self.hint = random.randint(15, 85)
        self.secret = None
        self.outcome = None
        self.won = None
        self.build()
        await interaction.response.edit_message(view=self)

    async def on_timeout(self):
        if self.message is None:
            return
        try:
            self.clear_items()
            self.add_item(await _timeout_container(self.ctx))
            await self.message.edit(view=self)
        except Exception:
            pass


class BlackjackView(ui.LayoutView):
    def __init__(
        self,
        cog,
        ctx: Context,
        bet: int,
        wallet: int = 0,
    ):
        super().__init__(timeout=180)
        self.cog = cog
        self.ctx = ctx
        self.bet = bet
        self.wallet = wallet
        self.deck = new_deck()
        random.shuffle(self.deck)
        self.player = [draw_card(self.deck), draw_card(self.deck)]
        self.dealer = [draw_card(self.deck), draw_card(self.deck)]
        self.done = False
        self.outcome: Optional[str] = None
        self.result: Optional[str] = None
        self.message: Optional[discord.Message] = None
        self._title_text = "Blackjack"
        self._header_text = (
            "Get as close to **21** as possible without going over. "
            "Dealer hits to 17. Beat the dealer's total to win."
        )
        self.build()

    async def setup_labels(self, ctx: Context):
        locale = await resolve_locale(
            self.cog.bot, user_id=ctx.author.id, guild_id=ctx.guild.id if ctx.guild else None
        )
        self._title_text = await tr("cogs.eco.gambling.blackjack.title", locale=locale)
        self._header_text = await tr(
            "cogs.eco.gambling.blackjack.header_description", locale=locale
        )
        self.build()

    async def _refresh_wallet(self):
        bal = await get_balance(self.cog.bot.db, self.ctx.author.id)
        self.wallet = int(bal["wallet"])

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return interaction.user.id == self.ctx.author.id

    def build(self):
        self.clear_items()
        E = EMOJIS.ECONOMY
        coin = E.GAMBLING_COIN
        chips = E.GAMBLING_CHIPS

        pt = hand_total(self.player)
        dt = hand_total(self.dealer) if self.done else "?"
        p_cards = " ".join(f"`{c}`" for c in self.player)
        d_cards = (
            " ".join(f"`{c}`" for c in self.dealer) if self.done else f"`{self.dealer[0]}` `??`"
        )

        header = f"## {self._title_text}\n{self._header_text}"
        stats = " · ".join(
            [
                f"{coin} **${self.wallet:,}**",
                f"{chips} **${self.bet:,}**",
                f"You **{pt}**",
                f"Dealer **{dt}**",
            ]
        )

        items: list = [
            ui.TextDisplay(header),
            ui.TextDisplay(stats),
            ui.Separator(),
            ui.TextDisplay(f"**Your hand:** {p_cards}\n**Dealer:** {d_cards}"),
        ]

        if self.outcome:
            items.append(ui.Separator())
            items.append(ui.TextDisplay(self.outcome))

        items.append(ui.Separator())

        if self.done:
            again = _again_button("blackjack", self.ctx.author.id, self.bet)
            items.append(ui.ActionRow(again))
            self.timeout = None
        else:
            hit_btn = ui.Button(label="Hit", style=ButtonStyle.success)
            hit_btn.callback = self._on_hit
            stand_btn = ui.Button(label="Stand", style=ButtonStyle.primary)
            stand_btn.callback = self._on_stand
            double_btn = ui.Button(label="Double", style=ButtonStyle.secondary)
            double_btn.callback = self._on_double
            surrender_btn = ui.Button(label="Surrender", style=ButtonStyle.danger)
            surrender_btn.callback = self._on_surrender
            items.append(ui.ActionRow(hit_btn, stand_btn, double_btn, surrender_btn))

        accent = COLORS.NEUTRAL
        if self.result == "win":
            accent = COLORS.APPROVE
        elif self.result == "lose":
            accent = COLORS.DENY
        elif self.result == "push":
            accent = COLORS.WARN
        self.add_item(ui.Container(*items, accent_colour=accent))

    async def _finish(self, interaction: discord.Interaction, result: str):
        self.done = True
        self.result = result
        db = self.cog.bot.db
        multi = await get_gamble_multiplier(db, self.ctx.author.id)
        approve = EMOJIS.CONTEXT.APPROVE
        deny = EMOJIS.CONTEXT.DENY
        locale = await resolve_locale(
            self.cog.bot,
            user_id=interaction.user.id,
            guild_id=interaction.guild.id if interaction.guild else None,
        )

        if result == "win":
            gross = int(self.bet * 2 * multi)
            payout, _ = await gambling_payout(
                db, self.cog.bot.redis, self.ctx.author.id, self.bet, gross
            )
            net = payout - self.bet
            won_text = await tr(
                "cogs.eco.gambling.blackjack.won", locale=locale, net_amount=f"{net:,}"
            )
            self.outcome = f"{approve} {won_text}"
        elif result == "lose":
            await adjust_luck(self.cog.bot.redis, self.ctx.author.id, -0.6)
            lost, refund = await gambling_loss_amount(db, self.ctx.author.id, self.bet)
            payout = 0
            lost_text = await tr(
                "cogs.eco.gambling.blackjack.lost", locale=locale, lost_amount=f"{lost:,}"
            )
            self.outcome = f"{deny} {lost_text}"
        elif result == "push":
            payout = 0
            await add_currency(db, self.ctx.author.id, self.bet)
            self.outcome = await tr("cogs.eco.gambling.blackjack.push", locale=locale)
        elif result == "surrender":
            refund = self.bet // 2
            await add_currency(db, self.ctx.author.id, refund)
            self.outcome = await tr(
                "cogs.eco.gambling.blackjack.surrender", locale=locale, refund_amount=f"{refund:,}"
            )
            self.result = "lose"
            payout = refund

        try:
            if result == "win":
                tx = payout - self.bet
            elif result == "lose":
                tx = -lost
            elif result == "surrender":
                tx = -(self.bet - self.bet // 2)
            else:
                tx = 0
            await db.execute(
                "INSERT INTO economy.transactions (user_id, type, amount, currency, description) VALUES ($1, 'blackjack', $2, 'aura', $3)",
                self.ctx.author.id,
                tx,
                f"blackjack: player {hand_total(self.player)}, dealer {hand_total(self.dealer)} ({result})",
            )
        except Exception:
            log.exception("blackjack tx failed")

        await add_xp(db, self.ctx.author.id, 10 if result == "win" else 5)
        await update_quest_progress(db, self.ctx.author.id, "gamble_count")
        await self._refresh_wallet()
        self.build()
        await interaction.edit_original_response(view=self)

    async def _on_hit(self, interaction: discord.Interaction):
        if getattr(self, "_processing", False) or self.done:
            return await interaction.response.defer()
        self._processing = True
        try:
            await interaction.response.defer()
            await self._inner_on_hit(interaction)
        finally:
            self._processing = False

    async def _inner_on_hit(self, interaction: discord.Interaction):
        self.player.append(draw_card(self.deck))
        pt = hand_total(self.player)
        if pt > 21:
            return await self._finish(interaction, "lose")
        if pt == 21:
            return await self._auto_stand(interaction)
        self.build()
        await interaction.edit_original_response(view=self)

    async def _auto_stand(self, interaction: discord.Interaction):
        while hand_total(self.dealer) < 17:
            self.dealer.append(draw_card(self.deck))
        pt = hand_total(self.player)
        dt = hand_total(self.dealer)
        if dt > 21 or pt > dt:
            return await self._finish(interaction, "win")
        if pt < dt:
            return await self._finish(interaction, "lose")
        return await self._finish(interaction, "push")

    async def _on_stand(self, interaction: discord.Interaction):
        if getattr(self, "_processing", False) or self.done:
            return await interaction.response.defer()
        self._processing = True
        try:
            await interaction.response.defer()
            await self._auto_stand(interaction)
        finally:
            self._processing = False

    async def _on_double(self, interaction: discord.Interaction):
        if getattr(self, "_processing", False) or self.done:
            return await interaction.response.defer()
        self._processing = True
        try:
            await interaction.response.defer()
            await self._inner_on_double(interaction)
        finally:
            self._processing = False

    async def _inner_on_double(self, interaction: discord.Interaction):
        db = self.cog.bot.db
        ok = await remove_currency(db, self.ctx.author.id, self.bet)
        if not ok:
            locale = await resolve_locale(
                self.cog.bot,
                user_id=interaction.user.id,
                guild_id=interaction.guild.id if interaction.guild else None,
            )
            return await interaction.followup.send(
                await tr("cogs.eco.gambling.blackjack.insufficient_double", locale=locale),
                ephemeral=True,
            )
        self.bet *= 2
        self.player.append(draw_card(self.deck))
        if hand_total(self.player) > 21:
            return await self._finish(interaction, "lose")
        await self._auto_stand(interaction)

    async def _on_surrender(self, interaction: discord.Interaction):
        if getattr(self, "_processing", False) or self.done:
            return await interaction.response.defer()
        self._processing = True
        try:
            await interaction.response.defer()
            await self._finish(interaction, "surrender")
        finally:
            self._processing = False

    async def _on_again(self, interaction: discord.Interaction):
        db = self.cog.bot.db
        locale = await resolve_locale(
            self.cog.bot,
            user_id=interaction.user.id,
            guild_id=interaction.guild.id if interaction.guild else None,
        )
        bal = await get_balance(db, self.ctx.author.id)
        self.wallet = int(bal["wallet"])
        if bal["wallet"] < self.bet:
            self.outcome = await tr(
                "cogs.eco.gambling.blackjack.not_enough",
                locale=locale,
                needed_amount=f"{self.bet:,}",
            )
            self.build()
            return await interaction.response.edit_message(view=self)
        ok = await remove_currency(db, self.ctx.author.id, self.bet)
        if not ok:
            self.outcome = await tr("cogs.eco.gambling.blackjack.deduct_failed", locale=locale)
            self.build()
            return await interaction.response.edit_message(view=self)
        self.deck = new_deck()
        random.shuffle(self.deck)
        self.player = [draw_card(self.deck), draw_card(self.deck)]
        self.dealer = [draw_card(self.deck), draw_card(self.deck)]
        self.done = False
        self.outcome = None
        self.result = None
        await self._refresh_wallet()
        self.build()
        await interaction.response.edit_message(view=self)

    async def on_timeout(self):
        if self.done or self.message is None:
            return
        self.done = True
        try:
            await add_currency(self.cog.bot.db, self.ctx.author.id, self.bet)
        except Exception:
            pass
        try:
            self.clear_items()
            self.add_item(await _timeout_container(self.ctx, refunded=self.bet))
            await self.message.edit(view=self)
        except Exception:
            pass


class RouletteView(ui.LayoutView):
    def __init__(
        self,
        cog,
        ctx: Context,
        bet: int,
        wallet: int = 0,
    ):
        super().__init__(timeout=60)
        self.cog = cog
        self.ctx = ctx
        self.bet = bet
        self.wallet = wallet
        self.spun = False
        self.outcome: Optional[str] = None
        self.result: Optional[str] = None
        self.message: Optional[discord.Message] = None
        self._title_text = "Roulette"
        self._header_text = (
            "Pick a color, parity, or single number. Color/parity pays **2x**, "
            "green and single numbers pay **35x**."
        )
        self._low_placeholder = "Numbers 0-18"
        self._high_placeholder = "Numbers 19-36"
        self.build()

    async def setup_labels(self, ctx: Context):
        locale = await resolve_locale(
            self.cog.bot, user_id=ctx.author.id, guild_id=ctx.guild.id if ctx.guild else None
        )
        self._title_text = await tr("cogs.eco.gambling.roulette.title", locale=locale)
        self._header_text = await tr("cogs.eco.gambling.roulette.header_description", locale=locale)
        self._low_placeholder = await tr(
            "cogs.eco.gambling.roulette.low_placeholder", locale=locale
        )
        self._high_placeholder = await tr(
            "cogs.eco.gambling.roulette.high_placeholder", locale=locale
        )
        self.build()

    async def _refresh_wallet(self):
        bal = await get_balance(self.cog.bot.db, self.ctx.author.id)
        self.wallet = int(bal["wallet"])

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return interaction.user.id == self.ctx.author.id

    def build(self):
        self.clear_items()
        E = EMOJIS.ECONOMY
        coin = E.GAMBLING_COIN
        chips = E.GAMBLING_CHIPS

        header = f"## {self._title_text}\n{self._header_text}"
        stats = f"{coin} **${self.wallet:,}** · {chips} **${self.bet:,}**"
        items: list = [ui.TextDisplay(header), ui.TextDisplay(stats)]

        if self.outcome:
            items.append(ui.Separator())
            items.append(ui.TextDisplay(self.outcome))

        items.append(ui.Separator())

        if not self.spun:
            red_emoji = E.GAMBLING_ROULETTERED or None
            black_emoji = E.GAMBLING_ROULETTEBLACK or None
            green_emoji = E.GAMBLING_ROULETTEGREEN or None

            red_btn = ui.Button(label="Red", style=ButtonStyle.danger, emoji=red_emoji)
            red_btn.callback = self._make_color("red")
            black_btn = ui.Button(label="Black", style=ButtonStyle.secondary, emoji=black_emoji)
            black_btn.callback = self._make_color("black")
            green_btn = ui.Button(label="Green", style=ButtonStyle.success, emoji=green_emoji)
            green_btn.callback = self._make_color("green")
            odd_btn = ui.Button(label="Odd", style=ButtonStyle.primary, emoji="1️⃣")
            odd_btn.callback = self._make_parity("odd")
            even_btn = ui.Button(label="Even", style=ButtonStyle.primary, emoji="2️⃣")
            even_btn.callback = self._make_parity("even")
            items.append(ui.ActionRow(red_btn, black_btn, green_btn, odd_btn, even_btn))

            low_select = ui.Select(
                placeholder=self._low_placeholder,
                options=[
                    SelectOption(
                        label=str(n),
                        value=str(n),
                        description=f"Bet on {n}",
                        emoji=roulette_color_emoji(n) or None,
                    )
                    for n in range(0, 19)
                ],
            )
            low_select.callback = self._on_number_select
            items.append(ui.ActionRow(low_select))

            high_select = ui.Select(
                placeholder=self._high_placeholder,
                options=[
                    SelectOption(
                        label=str(n),
                        value=str(n),
                        description=f"Bet on {n}",
                        emoji=roulette_color_emoji(n) or None,
                    )
                    for n in range(19, 37)
                ],
            )
            high_select.callback = self._on_number_select
            items.append(ui.ActionRow(high_select))
        else:
            again = _again_button("roulette", self.ctx.author.id, self.bet)
            items.append(ui.ActionRow(again))
            self.timeout = None

        accent = COLORS.NEUTRAL
        if self.result == "win":
            accent = COLORS.APPROVE
        elif self.result == "lose":
            accent = COLORS.DENY
        self.add_item(ui.Container(*items, accent_colour=accent))

    async def _spin_and_resolve(
        self,
        interaction: discord.Interaction,
        bet_type: str,
        bet_value: str,
    ):
        if getattr(self, "_processing", False) or self.spun:
            return
        self._processing = True
        try:
            await self._inner_spin_and_resolve(interaction, bet_type, bet_value)
        finally:
            self._processing = False

    async def _inner_spin_and_resolve(
        self,
        interaction: discord.Interaction,
        bet_type: str,
        bet_value: str,
    ):
        if self.spun:
            return
        if not interaction.response.is_done():
            await interaction.response.defer()
        db = self.cog.bot.db
        locale = await resolve_locale(
            self.cog.bot,
            user_id=interaction.user.id,
            guild_id=interaction.guild.id if interaction.guild else None,
        )
        bal = await get_balance(db, self.ctx.author.id)
        self.wallet = int(bal["wallet"])
        if bal["wallet"] < self.bet:
            self.outcome = await tr(
                "cogs.eco.gambling.roulette.not_enough",
                locale=locale,
                needed_amount=f"{self.bet:,}",
            )
            self.build()
            return await interaction.edit_original_response(view=self)
        ok = await remove_currency(db, self.ctx.author.id, self.bet)
        if not ok:
            self.outcome = await tr("cogs.eco.gambling.roulette.deduct_failed", locale=locale)
            self.build()
            return await interaction.edit_original_response(view=self)

        result = random.randint(0, 36)
        result_color = roulette_color(result)
        result_emoji = roulette_color_emoji(result)
        won = False
        payout = 0
        multi = await get_gamble_multiplier(db, self.ctx.author.id)

        if bet_type == "color":
            if bet_value == result_color:
                pay_multi = 35 if bet_value == "green" else 2
                payout = int(self.bet * pay_multi * multi)
                won = True
        elif bet_type == "parity":
            if result != 0 and (
                (bet_value == "odd" and result % 2 == 1)
                or (bet_value == "even" and result % 2 == 0)
            ):
                payout = int(self.bet * 2 * multi)
                won = True
        elif bet_type == "number":
            if int(bet_value) == result:
                payout = int(self.bet * 35 * multi)
                won = True

        approve = EMOJIS.CONTEXT.APPROVE
        deny = EMOJIS.CONTEXT.DENY
        if won:
            payout, _ = await gambling_payout(
                db, self.cog.bot.redis, self.ctx.author.id, self.bet, payout
            )
            net = payout - self.bet
            self.result = "win"
            self.outcome = await tr(
                "cogs.eco.gambling.roulette.won",
                locale=locale,
                result=result,
                result_emoji=result_emoji,
                winnings=f"{net:,}",
            )
            tx = net
        else:
            self.result = "lose"
            await adjust_luck(self.cog.bot.redis, self.ctx.author.id, -0.6)
            lost, refund = await gambling_loss_amount(db, self.ctx.author.id, self.bet)
            self.outcome = await tr(
                "cogs.eco.gambling.roulette.lost",
                locale=locale,
                result=result,
                result_emoji=result_emoji,
                lost_amount=f"{lost:,}",
            )
            tx = -lost

        self.spun = True
        try:
            await db.execute(
                "INSERT INTO economy.transactions (user_id, type, amount, currency, description) VALUES ($1, 'roulette', $2, 'aura', $3)",
                self.ctx.author.id,
                tx,
                f"roulette: bet {bet_type}={bet_value}, landed {result} ({result_color})",
            )
        except Exception:
            log.exception("roulette tx failed")
        await add_xp(db, self.ctx.author.id, 8)
        await update_quest_progress(db, self.ctx.author.id, "gamble_count")
        await self._refresh_wallet()
        self.build()
        await interaction.edit_original_response(view=self)

    def _make_color(self, color: str):
        async def _cb(interaction: discord.Interaction):
            await self._spin_and_resolve(interaction, "color", color)

        return _cb

    def _make_parity(self, parity: str):
        async def _cb(interaction: discord.Interaction):
            await self._spin_and_resolve(interaction, "parity", parity)

        return _cb

    async def _on_number_select(self, interaction: discord.Interaction):
        value = interaction.data.get("values", [None])[0] if interaction.data else None
        if value is None:
            return
        await self._spin_and_resolve(interaction, "number", str(value))

    async def _on_again(self, interaction: discord.Interaction):
        self.spun = False
        self.outcome = None
        self.result = None
        await self._refresh_wallet()
        self.build()
        await interaction.response.edit_message(view=self)

    async def on_timeout(self):
        if self.message is None:
            return
        try:
            self.clear_items()
            self.add_item(await _timeout_container(self.ctx))
            await self.message.edit(view=self)
        except Exception:
            pass


class SlotsView(ui.LayoutView):
    def __init__(
        self,
        cog,
        ctx: Context,
        bet: int,
        wallet: int = 0,
    ):
        super().__init__(timeout=60)
        self.cog = cog
        self.ctx = ctx
        self.bet = bet
        self.wallet = wallet
        self.reels: list[str] = ["?", "?", "?"]
        self.spun = False
        self.spinning = False
        self.outcome: Optional[str] = None
        self.result: Optional[str] = None
        self.message: Optional[discord.Message] = None
        self._title_text = "Slots"
        self._header_text = (
            "Spin three reels. Match the symbols for a payout — three matching pays best."
        )
        self.build()

    async def setup_labels(self, ctx: Context):
        locale = await resolve_locale(
            self.cog.bot, user_id=ctx.author.id, guild_id=ctx.guild.id if ctx.guild else None
        )
        self._title_text = await tr("cogs.eco.gambling.slots.title", locale=locale)
        self._header_text = await tr("cogs.eco.gambling.slots.header_description", locale=locale)
        self.build()

    async def _refresh_wallet(self):
        bal = await get_balance(self.cog.bot.db, self.ctx.author.id)
        self.wallet = int(bal["wallet"])

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return interaction.user.id == self.ctx.author.id and not self.spinning

    def build(self):
        self.clear_items()
        E = EMOJIS.ECONOMY
        coin = E.GAMBLING_COIN
        chips = E.GAMBLING_CHIPS

        header = f"## {self._title_text}\n{self._header_text}"
        stats = f"{coin} **${self.wallet:,}** · {chips} **${self.bet:,}**"
        reels_display = f"## {self.reels[0]}    {self.reels[1]}    {self.reels[2]}"

        items: list = [
            ui.TextDisplay(header),
            ui.TextDisplay(stats),
            ui.Separator(),
            ui.TextDisplay(reels_display),
        ]

        if self.outcome:
            items.append(ui.Separator())
            items.append(ui.TextDisplay(self.outcome))

        items.append(ui.Separator())

        if not self.spun:
            spin_btn = ui.Button(label="Spin", style=ButtonStyle.primary, disabled=self.spinning)
            spin_btn.callback = self._on_spin
            items.append(ui.ActionRow(spin_btn))
        else:
            again = _again_button("slots", self.ctx.author.id, self.bet)
            items.append(ui.ActionRow(again))
            self.timeout = None

        accent = COLORS.NEUTRAL
        if self.result == "win":
            accent = COLORS.APPROVE
        elif self.result == "lose":
            accent = COLORS.DENY
        self.add_item(ui.Container(*items, accent_colour=accent))

    async def _on_spin(self, interaction: discord.Interaction):
        if getattr(self, "_processing", False) or self.spinning or self.spun:
            return
        self._processing = True
        try:
            await self._inner_on_spin(interaction)
        finally:
            self._processing = False

    async def _inner_on_spin(self, interaction: discord.Interaction):
        if self.spinning or self.spun:
            return
        await interaction.response.defer()
        db = self.cog.bot.db
        locale = await resolve_locale(
            self.cog.bot,
            user_id=interaction.user.id,
            guild_id=interaction.guild.id if interaction.guild else None,
        )
        bal = await get_balance(db, self.ctx.author.id)
        self.wallet = int(bal["wallet"])
        if bal["wallet"] < self.bet:
            self.outcome = await tr(
                "cogs.eco.gambling.slots.not_enough", locale=locale, needed_amount=f"{self.bet:,}"
            )
            self.build()
            return await interaction.edit_original_response(view=self)
        ok = await remove_currency(db, self.ctx.author.id, self.bet)
        if not ok:
            self.outcome = await tr("cogs.eco.gambling.slots.deduct_failed", locale=locale)
            self.build()
            return await interaction.edit_original_response(view=self)

        self.spinning = True
        for _ in range(3):
            self.reels = [random.choice(SLOT_SYMBOLS) for _ in range(3)]
            self.build()
            try:
                await interaction.edit_original_response(view=self)
            except Exception:
                pass
            await asyncio.sleep(0.5)

        reels, multi = slot_result()
        self.reels = list(reels)
        gamble_multi = await get_gamble_multiplier(db, self.ctx.author.id)
        total_multi = multi * gamble_multi

        approve = EMOJIS.CONTEXT.APPROVE
        deny = EMOJIS.CONTEXT.DENY
        if multi > 0:
            winnings = int(self.bet * total_multi)
            await add_currency(db, self.ctx.author.id, winnings)
            net = winnings - self.bet
            self.result = "win"
            won_text = await tr(
                "cogs.eco.gambling.slots.won",
                locale=locale,
                winnings=f"{net:,}",
                multiplier=f"{total_multi:.2f}",
            )
            self.outcome = f"{approve} {won_text}"
            tx = net
        else:
            self.result = "lose"
            lost, refund = await gambling_loss_amount(db, self.ctx.author.id, self.bet)
            lost_text = await tr(
                "cogs.eco.gambling.slots.lost",
                locale=locale,
                lost_amount=f"{lost:,}",
            )
            self.outcome = f"{deny} {lost_text}"
            tx = -lost

        try:
            await db.execute(
                "INSERT INTO economy.transactions (user_id, type, amount, currency, description) VALUES ($1, 'slots', $2, 'aura', $3)",
                self.ctx.author.id,
                tx,
                f"slots: {' '.join(self.reels)}",
            )
        except Exception:
            log.exception("slots tx failed")
        await add_xp(db, self.ctx.author.id, 8)
        await update_quest_progress(db, self.ctx.author.id, "gamble_count")
        await self._refresh_wallet()
        self.spinning = False
        self.spun = True
        self.build()
        try:
            await interaction.edit_original_response(view=self)
        except Exception:
            pass

    async def _on_again(self, interaction: discord.Interaction):
        db = self.cog.bot.db
        bal = await get_balance(db, self.ctx.author.id)
        self.wallet = int(bal["wallet"])
        if bal["wallet"] < self.bet:
            locale = await resolve_locale(
                self.cog.bot,
                user_id=interaction.user.id,
                guild_id=interaction.guild.id if interaction.guild else None,
            )
            self.outcome = await tr(
                "cogs.eco.gambling.slots.not_enough_again",
                locale=locale,
                needed_amount=f"{self.bet:,}",
            )
            self.build()
            return await interaction.response.edit_message(view=self)
        self.spun = False
        self.spinning = False
        self.result = None
        self.outcome = None
        self.reels = [SLOT_SYMBOLS[0]] * 3
        await self._on_spin(interaction)

    async def on_timeout(self):
        if self.message is None:
            return
        try:
            self.clear_items()
            self.add_item(await _timeout_container(self.ctx))
            await self.message.edit(view=self)
        except Exception:
            pass


class CrashView(ui.LayoutView):
    def __init__(
        self,
        cog,
        ctx: Context,
        bet: int,
        wallet: int = 0,
    ):
        super().__init__(timeout=120)
        self.cog = cog
        self.ctx = ctx
        self.bet = bet
        self.wallet = wallet
        self.multiplier = 1.0
        self.crashed = False
        self.cashed_out = False
        self.crash_point = _roll_crash_point()
        self.outcome: Optional[str] = None
        self.result: Optional[str] = None
        self.message: Optional[discord.Message] = None
        self._title_text = "Crash"
        self._header_text = (
            "The multiplier rises in real-time. Cash out before it crashes — "
            "wait too long and you lose everything."
        )
        self.build()

    async def setup_labels(self, ctx: Context):
        locale = await resolve_locale(
            self.cog.bot, user_id=ctx.author.id, guild_id=ctx.guild.id if ctx.guild else None
        )
        self._title_text = await tr("cogs.eco.gambling.crash.title", locale=locale)
        self._header_text = await tr("cogs.eco.gambling.crash.header_description", locale=locale)
        self.build()

    async def _refresh_wallet(self):
        bal = await get_balance(self.cog.bot.db, self.ctx.author.id)
        self.wallet = int(bal["wallet"])

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return interaction.user.id == self.ctx.author.id

    def build(self):
        self.clear_items()
        E = EMOJIS.ECONOMY
        coin = E.GAMBLING_COIN
        chips = E.GAMBLING_CHIPS
        trend = E.GAMBLING_TREND

        header = f"## {self._title_text}\n{self._header_text}"
        potential = int(self.bet * self.multiplier)
        stats = " · ".join(
            [
                f"{coin} **${self.wallet:,}**",
                f"{chips} **${self.bet:,}**",
                f"{trend} **{self.multiplier:.2f}x**",
                f"Potential **${potential:,}**",
            ]
        )
        items: list = [ui.TextDisplay(header), ui.TextDisplay(stats)]

        if self.outcome:
            items.append(ui.Separator())
            items.append(ui.TextDisplay(self.outcome))

        items.append(ui.Separator())

        cashout_btn = ui.Button(
            label=f"Cash Out (${potential:,})",
            style=ButtonStyle.success,
            emoji=_parse_emoji(E.GAMBLING_GEM) or "💎",
            disabled=self.cashed_out or self.crashed,
        )
        cashout_btn.callback = self._on_cashout
        items.append(ui.ActionRow(cashout_btn))

        accent = COLORS.NEUTRAL
        if self.result == "win":
            accent = COLORS.APPROVE
        elif self.result == "lose":
            accent = COLORS.DENY
        self.add_item(ui.Container(*items, accent_colour=accent))

    async def _on_cashout(self, interaction: discord.Interaction):
        if getattr(self, "_processing", False) or self.cashed_out or self.crashed:
            return
        self._processing = True
        try:
            await self._inner_on_cashout(interaction)
        finally:
            self._processing = False

    async def _inner_on_cashout(self, interaction: discord.Interaction):
        try:
            await interaction.response.defer()
        except Exception:
            pass

        if self.cashed_out or self.crashed:
            return

        self.cashed_out = True
        db = self.cog.bot.db
        net = 0

        locale = await resolve_locale(
            self.cog.bot,
            user_id=interaction.user.id,
            guild_id=interaction.guild.id if interaction.guild else None,
        )
        try:
            gamble_multi = await get_gamble_multiplier(db, self.ctx.author.id)
            winnings = int(self.bet * self.multiplier * gamble_multi)
            await add_currency(db, self.ctx.author.id, winnings)
            net = winnings - self.bet
            self.result = "win"
            won_text = await tr(
                "cogs.eco.gambling.crash.won",
                locale=locale,
                multiplier=f"{self.multiplier:.2f}",
                winnings=f"{net:,}",
            )
            self.outcome = f"{EMOJIS.CONTEXT.APPROVE} {won_text}"
            await self._refresh_wallet()
            self.build()
        except Exception:
            log.exception("crash cashout: pre-response work failed")
            try:
                await interaction.followup.send(
                    await tr("cogs.eco.gambling.crash.cashout_error", locale=locale),
                    ephemeral=True,
                )
            except Exception:
                pass
            self.stop()
            return

        try:
            await interaction.edit_original_response(view=self)
        except Exception:
            log.exception("crash cashout: edit_original_response failed")
            if self.message:
                try:
                    await self.message.edit(view=self)
                except Exception:
                    log.exception("crash cashout: message.edit fallback failed")

        try:
            await db.execute(
                "INSERT INTO economy.transactions (user_id, type, amount, currency, description) VALUES ($1, 'crash', $2, 'aura', $3)",
                self.ctx.author.id,
                net,
                f"crash: cashed at {self.multiplier:.2f}x",
            )
        except Exception:
            log.exception("crash cashout tx failed")
        try:
            await add_xp(db, self.ctx.author.id, 12)
            await update_quest_progress(db, self.ctx.author.id, "gamble_count")
        except Exception:
            log.exception("crash cashout: xp/quest update failed")
        self.stop()

    async def crashed_out(self):
        if self.cashed_out or self.crashed:
            return
        self.crashed = True
        db = self.cog.bot.db
        self.result = "lose"
        lost, refund = await gambling_loss_amount(db, self.ctx.author.id, self.bet)
        locale = await resolve_locale(
            self.cog.bot,
            user_id=self.ctx.author.id,
            guild_id=self.ctx.guild.id if self.ctx.guild else None,
        )
        lost_text = await tr(
            "cogs.eco.gambling.crash.lost",
            locale=locale,
            crash_point=f"{self.crash_point:.2f}",
            lost_amount=f"{lost:,}",
        )
        self.outcome = f"{EMOJIS.CONTEXT.DENY} {lost_text}"
        try:
            await db.execute(
                "INSERT INTO economy.transactions (user_id, type, amount, currency, description) VALUES ($1, 'crash', $2, 'aura', $3)",
                self.ctx.author.id,
                -lost,
                f"crash: crashed at {self.crash_point:.2f}x",
            )
        except Exception:
            log.exception("crash loss tx failed")
        await add_xp(db, self.ctx.author.id, 5)
        await update_quest_progress(db, self.ctx.author.id, "gamble_count")
        self.build()
        try:
            if self.message:
                await self.message.edit(view=self)
        except Exception:
            pass
        self.stop()

    async def on_timeout(self):
        if self.cashed_out or self.crashed or self.message is None:
            return
        try:
            await add_currency(self.cog.bot.db, self.ctx.author.id, self.bet)
        except Exception:
            pass
        try:
            self.clear_items()
            self.add_item(await _timeout_container(self.ctx, refunded=self.bet))
            await self.message.edit(view=self)
        except Exception:
            pass


class _ScratchTileButton(ui.Button):
    def __init__(self, view_ref: "ScratchView", row_idx: int, col_idx: int, symbol: tuple):
        super().__init__(style=ButtonStyle.secondary, label="?")
        self.view_ref = view_ref
        self.row_idx = row_idx
        self.col_idx = col_idx
        self.symbol = symbol
        self.revealed = False

    async def callback(self, interaction: discord.Interaction):
        if (
            getattr(self.view_ref, "_processing", False)
            or self.revealed
            or self.view_ref.scratches_left <= 0
            or self.view_ref.done
        ):
            return
        self.view_ref._processing = True
        try:
            await self._inner_callback(interaction)
        finally:
            self.view_ref._processing = False

    async def _inner_callback(self, interaction: discord.Interaction):
        if self.revealed or self.view_ref.scratches_left <= 0 or self.view_ref.done:
            return
        if not interaction.response.is_done():
            try:
                await interaction.response.defer()
            except discord.HTTPException:
                pass
        self.revealed = True
        self.disabled = True
        self.label = self.symbol[0]
        self.style = ButtonStyle.success if self.symbol[1] > 0 else ButtonStyle.secondary
        self.view_ref.current_winnings += self.symbol[1] * (self.view_ref.bet // 5)
        self.view_ref.scratches_left -= 1
        if self.view_ref.scratches_left <= 0:
            await self.view_ref._finish(interaction)
        else:
            self.view_ref.build()
            try:
                await interaction.edit_original_response(view=self.view_ref)
            except discord.HTTPException:
                if self.view_ref.message:
                    try:
                        await self.view_ref.message.edit(view=self.view_ref)
                    except Exception:
                        pass


class ScratchView(ui.LayoutView):
    SCRATCHES_TOTAL = 3
    GRID_ROWS = 3
    GRID_COLS = 4

    def __init__(
        self,
        cog,
        ctx: Context,
        bet: int,
        wallet: int = 0,
    ):
        super().__init__(timeout=120)
        self.cog = cog
        self.ctx = ctx
        self.bet = bet
        self.wallet = wallet
        self.grid = generate_scratch_grid()
        self.tiles: list[list[_ScratchTileButton]] = [
            [_ScratchTileButton(self, r, c, self.grid[r][c]) for c in range(self.GRID_COLS)]
            for r in range(self.GRID_ROWS)
        ]
        self.scratches_left = self.SCRATCHES_TOTAL
        self.current_winnings = 0
        self.done = False
        self.outcome: Optional[str] = None
        self.result: Optional[str] = None
        self.message: Optional[discord.Message] = None
        self._title_text = "Scratch Card"
        self._header_text = (
            "Reveal **3 tiles**. Each symbol returns a fraction of your bet — you only "
            "**net profit** if your three reveals total more than your bet. "
            "🔴 = nothing · 🛡️ = small · 💎/🟢 = medium · 🏆/👑 = jackpot."
        )
        self.build()

    async def setup_labels(self, ctx: Context):
        locale = await resolve_locale(
            self.cog.bot, user_id=ctx.author.id, guild_id=ctx.guild.id if ctx.guild else None
        )
        self._title_text = await tr("cogs.eco.gambling.scratch.title", locale=locale)
        self._header_text = await tr("cogs.eco.gambling.scratch.header_description", locale=locale)
        self.build()

    async def _refresh_wallet(self):
        bal = await get_balance(self.cog.bot.db, self.ctx.author.id)
        self.wallet = int(bal["wallet"])

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return interaction.user.id == self.ctx.author.id

    def build(self):
        self.clear_items()
        E = EMOJIS.ECONOMY
        coin = E.GAMBLING_COIN
        chips = E.GAMBLING_CHIPS

        header = f"## {self._title_text}\n{self._header_text}"
        stats = " · ".join(
            [
                f"{coin} **${self.wallet:,}**",
                f"{chips} **${self.bet:,}**",
                f"Scratches **{self.scratches_left}/{self.SCRATCHES_TOTAL}**",
                f"Winnings **${self.current_winnings:,}**",
            ]
        )
        items: list = [
            ui.TextDisplay(header),
            ui.TextDisplay(stats),
            ui.Separator(),
        ]

        for row_buttons in self.tiles:
            items.append(ui.ActionRow(*row_buttons))

        if self.outcome:
            items.append(ui.Separator())
            items.append(ui.TextDisplay(self.outcome))

        accent = COLORS.NEUTRAL
        if self.result == "win":
            accent = COLORS.APPROVE
        elif self.result == "lose":
            accent = COLORS.DENY
        self.add_item(ui.Container(*items, accent_colour=accent))

    async def _finish(self, interaction: discord.Interaction):
        self.done = True
        for row in self.tiles:
            for btn in row:
                btn.disabled = True
                if not btn.revealed:
                    btn.label = btn.symbol[0]
        net = self.current_winnings - self.bet
        db = self.cog.bot.db
        if self.current_winnings > 0:
            await add_currency(db, self.ctx.author.id, self.current_winnings)
        approve = EMOJIS.CONTEXT.APPROVE
        deny = EMOJIS.CONTEXT.DENY
        locale = await resolve_locale(
            self.cog.bot,
            user_id=self.ctx.author.id,
            guild_id=self.ctx.guild.id if self.ctx.guild else None,
        )
        if net >= 0:
            self.result = "win"
            won_text = await tr("cogs.eco.gambling.scratch.won", locale=locale, winnings=f"{net:,}")
            self.outcome = f"{approve} {won_text}"
        else:
            self.result = "lose"
            lost_text = await tr(
                "cogs.eco.gambling.scratch.lost", locale=locale, lost_amount=f"{abs(net):,}"
            )
            self.outcome = f"{deny} {lost_text}"
        try:
            await db.execute(
                "INSERT INTO economy.transactions (user_id, type, amount, currency, description) VALUES ($1, 'scratch', $2, 'aura', $3)",
                self.ctx.author.id,
                net,
                "scratch card",
            )
        except Exception:
            log.exception("scratch tx failed")
        await add_xp(db, self.ctx.author.id, 8)
        await update_quest_progress(db, self.ctx.author.id, "gamble_count")
        await self._refresh_wallet()
        self.build()
        try:
            if interaction.response.is_done():
                await interaction.edit_original_response(view=self)
            else:
                await interaction.response.edit_message(view=self)
        except discord.HTTPException:
            if self.message:
                try:
                    await self.message.edit(view=self)
                except Exception:
                    pass
        self.stop()

    async def on_timeout(self):
        if self.done or self.message is None:
            return
        self.done = True
        refunded = 0
        try:
            if self.scratches_left == self.SCRATCHES_TOTAL:
                await add_currency(self.cog.bot.db, self.ctx.author.id, self.bet)
                refunded = self.bet
            elif self.current_winnings > 0:
                await add_currency(self.cog.bot.db, self.ctx.author.id, self.current_winnings)
        except Exception:
            pass
        try:
            self.clear_items()
            self.add_item(await _timeout_container(self.ctx, refunded=refunded))
            await self.message.edit(view=self)
        except Exception:
            pass


TOWER_MULTIPLIERS = [1.0, 1.25, 1.5, 1.75, 2.0, 2.5, 2.75, 3.0, 3.5]
TOWER_MAX_FALLS = 5
TOWER_CLIMB_SUCCESS = 0.63
TOWER_AUTO_DELAY = 3.5
TOWER_FALL_DROP = 1


class TowerView(ui.View):
    def __init__(self, cog, ctx: Context, bet: int):
        super().__init__(timeout=120)
        self.cog = cog
        self.ctx = ctx
        self.bet = bet
        self.step = 0
        self.falls = 0
        self.max_falls = TOWER_MAX_FALLS
        self.game_over = False
        self.auto_running = False
        self._processing = False
        self.embed: Optional[Embed] = None
        self.message: Optional[discord.Message] = None
        self._intro_tmpl = "> Fall {max_falls} times and you will lose everything!"
        self._falls_label = "Falls"
        self._multiplier_label = "Multiplier"
        self._winnings_label = "Winnings"
        self.update_embed()

    async def setup_labels(self, ctx: Context):
        locale = await resolve_locale(
            self.cog.bot, user_id=ctx.author.id, guild_id=ctx.guild.id if ctx.guild else None
        )
        self._intro_tmpl = await tr(
            "cogs.eco.gambling.tower.intro", locale=locale, max_falls="{max_falls}"
        )
        self._falls_label = await tr("cogs.eco.gambling.tower.falls_field", locale=locale)
        self._multiplier_label = await tr("cogs.eco.gambling.tower.multiplier_field", locale=locale)
        self._winnings_label = await tr("cogs.eco.gambling.tower.winnings_field", locale=locale)
        self.update_embed()

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return interaction.user.id == self.ctx.author.id

    def update_embed(self):
        current_multi = TOWER_MULTIPLIERS[self.step]
        winnings = int(self.bet * current_multi)

        tower_visual = []
        for i in range(len(TOWER_MULTIPLIERS) - 1, -1, -1):
            mult = TOWER_MULTIPLIERS[i]
            if i == self.step:
                indicator = "🔷"
                style = f"**{mult}x**"
            else:
                indicator = "🔹"
                style = f"{mult}x"
            tower_visual.append(f"{indicator} {style}")
        tower_str = "\n".join(tower_visual)

        self.embed = Embed(color=COLORS.NEUTRAL)
        self.embed.set_author(
            name=f"Tower | {fmt_money(winnings)}",
            icon_url=self.ctx.author.display_avatar.url,
        )
        self.embed.description = self._intro_tmpl.format(max_falls=self.max_falls)
        self.embed.add_field(
            name=self._falls_label, value=f"> {self.falls} / {self.max_falls}", inline=True
        )
        self.embed.add_field(name=self._multiplier_label, value=tower_str, inline=True)
        self.embed.add_field(
            name=self._winnings_label, value=f"> {fmt_money(winnings)}", inline=True
        )

        for child in self.children:
            if not isinstance(child, ui.Button):
                continue
            if self.game_over:
                child.disabled = True
                continue
            if child.label == "Exit":
                child.disabled = self.step > 0 or self.falls > 0 or self.auto_running
            elif child.label in ("Auto Climb", "Stop Climbing"):
                child.disabled = False
            elif child.label == "Climb":
                child.disabled = self.auto_running
            elif child.label == "Collect":
                child.disabled = self.auto_running or self.step == 0

    @ui.button(label="Climb", style=ButtonStyle.blurple)
    async def climb(self, interaction: discord.Interaction, button: ui.Button):
        if self.game_over or self.auto_running or self._processing:
            return
        self._processing = True
        try:
            if self.step >= len(TOWER_MULTIPLIERS) - 1:
                return await self._end(interaction, win=True)
            if random.random() < TOWER_CLIMB_SUCCESS:
                self.step += 1
            else:
                self.step = max(0, self.step - TOWER_FALL_DROP)
                self.falls += 1
            if self.falls >= self.max_falls:
                return await self._end(interaction, win=False)
            self.update_embed()
            await interaction.response.edit_message(embed=self.embed, view=self)
        finally:
            self._processing = False

    @ui.button(label="Collect", style=ButtonStyle.green)
    async def collect(self, interaction: discord.Interaction, button: ui.Button):
        if self.game_over or self._processing:
            return
        locale = await resolve_locale(
            self.cog.bot,
            user_id=interaction.user.id,
            guild_id=interaction.guild.id if interaction.guild else None,
        )
        if self.auto_running:
            return await interaction.response.send_message(
                await tr("cogs.eco.gambling.tower.stop_auto", locale=locale),
                ephemeral=True,
            )
        if self.step == 0:
            return await interaction.response.send_message(
                await tr("cogs.eco.gambling.tower.climb_first", locale=locale),
                ephemeral=True,
            )
        self._processing = True
        try:
            if not interaction.response.is_done():
                await interaction.response.defer()
            await self._end(interaction, win=True)
        except Exception:
            log.exception("tower collect failed")
        finally:
            self._processing = False

    @ui.button(label="Auto Climb", style=ButtonStyle.gray)
    async def auto_toggle(self, interaction: discord.Interaction, button: ui.Button):
        if self.game_over or self._processing:
            return
        self._processing = True
        try:
            if self.auto_running:
                self.auto_running = False
                button.label = "Auto Climb"
                self.update_embed()
                await interaction.response.edit_message(embed=self.embed, view=self)
            else:
                self.auto_running = True
                button.label = "Stop Climbing"
                self.update_embed()
                await interaction.response.edit_message(embed=self.embed, view=self)
                asyncio.create_task(self._auto_loop())
        finally:
            self._processing = False

    @ui.button(label="Exit", style=ButtonStyle.red)
    async def exit_game(self, interaction: discord.Interaction, button: ui.Button):
        if self.game_over or self.auto_running:
            return
        locale = await resolve_locale(
            self.cog.bot,
            user_id=interaction.user.id,
            guild_id=interaction.guild.id if interaction.guild else None,
        )
        if self.step == 0 and self.falls == 0:
            db = self.cog.bot.db
            await add_currency(db, self.ctx.author.id, self.bet)
            self.game_over = True
            for child in self.children:
                child.disabled = True
            self.embed.description = await tr("cogs.eco.gambling.tower.cancelled", locale=locale)
            await interaction.response.edit_message(embed=self.embed, view=self)
            self.stop()
        else:
            await interaction.response.send_message(
                await tr("cogs.eco.gambling.tower.cant_exit", locale=locale),
                ephemeral=True,
            )

    async def _auto_loop(self):
        while self.auto_running and not self.game_over:
            await asyncio.sleep(TOWER_AUTO_DELAY)
            if not self.auto_running or self.game_over:
                return
            if self.step >= len(TOWER_MULTIPLIERS) - 1:
                return await self._end_no_interaction(win=True)
            if random.random() < TOWER_CLIMB_SUCCESS:
                self.step += 1
            else:
                self.step = max(0, self.step - TOWER_FALL_DROP)
                self.falls += 1
            if self.falls >= self.max_falls:
                return await self._end_no_interaction(win=False)
            self.update_embed()
            try:
                if self.message:
                    await self.message.edit(embed=self.embed, view=self)
            except Exception:
                pass

    async def on_timeout(self):
        if self.game_over:
            return
        self.game_over = True
        self.auto_running = False
        for child in self.children:
            child.disabled = True
        db = self.cog.bot.db
        await add_currency(db, self.ctx.author.id, self.bet)
        hg = EMOJIS.CONTEXT.HOURGLASS or "⌛"
        em = Embed(color=COLORS.WARN)
        locale = await resolve_locale(
            self.cog.bot,
            user_id=self.ctx.author.id,
            guild_id=self.ctx.guild.id if self.ctx.guild else None,
        )
        refund_text = await tr(
            "cogs.eco.gambling.tower.timeout_refund",
            locale=locale,
            refund_amount=f"{self.bet:,}",
        )
        em.description = f"{hg} {self.ctx.author.mention} took too long — {refund_text}"
        if self.message:
            try:
                await self.message.edit(content=None, embed=em, view=None)
            except Exception:
                pass

    async def _end(self, interaction: discord.Interaction, *, win: bool):
        await self._finalize(win)
        try:
            if interaction.response.is_done():
                await interaction.edit_original_response(embed=self.embed, view=self)
            else:
                await interaction.response.edit_message(embed=self.embed, view=self)
        except Exception:
            try:
                if self.message:
                    await self.message.edit(embed=self.embed, view=self)
            except Exception:
                pass
        self.stop()

    async def _end_no_interaction(self, *, win: bool):
        await self._finalize(win)
        try:
            if self.message:
                await self.message.edit(embed=self.embed, view=self)
        except Exception:
            pass
        self.stop()

    async def _finalize(self, win: bool):
        self.game_over = True
        self.auto_running = False
        for child in self.children:
            child.disabled = True
            if isinstance(child, ui.Button) and child.label == "Stop Climbing":
                child.label = "Auto Climb"

        db = self.cog.bot.db
        current_multi = TOWER_MULTIPLIERS[self.step]
        gross = int(self.bet * current_multi)
        approve = EMOJIS.CONTEXT.APPROVE
        deny = EMOJIS.CONTEXT.DENY

        locale = await resolve_locale(
            self.cog.bot,
            user_id=self.ctx.author.id,
            guild_id=self.ctx.guild.id if self.ctx.guild else None,
        )
        if win:
            winnings, mult = await gambling_payout(
                db,
                self.cog.bot.redis,
                self.ctx.author.id,
                self.bet,
                gross,
            )
            net = winnings - self.bet
            tag = "" if mult >= 0.99 else f" *(luck adj {mult:.0%})*"
            reason = await tr(
                "cogs.eco.gambling.tower.cashed_out",
                locale=locale,
                winnings_display=fmt_short_money(winnings),
                adjustment_tag=tag,
            )
            color = 0x57F287
            tx = net
        else:
            await adjust_luck(self.cog.bot.redis, self.ctx.author.id, -0.6)
            lost, refund = await gambling_loss_amount(db, self.ctx.author.id, self.bet)
            winnings = 0
            reason = await tr(
                "cogs.eco.gambling.tower.fell_too_many",
                locale=locale,
                lost_amount=f"{lost:,}",
            )
            color = 0xED4245
            tx = -lost

        try:
            await db.execute(
                "INSERT INTO economy.transactions (user_id, type, amount, currency, description) VALUES ($1, 'tower', $2, 'aura', $3)",
                self.ctx.author.id,
                tx,
                f"tower: step {self.step}, falls {self.falls} ({'win' if win else 'loss'})",
            )
        except Exception:
            log.exception("tower tx failed")
        await add_xp(db, self.ctx.author.id, 10 if win else 5)
        await update_quest_progress(db, self.ctx.author.id, "gamble_count")

        self.update_embed()
        self.embed.description = f"{approve if win else deny} {self.ctx.author.mention}: {reason}"
        self.embed.color = color


KENO_PAYOUTS = {1: 0.1, 2: 0.19, 3: 0.58, 4: 3.5, 5: 13.03}
KENO_PICK_COUNT = 5
KENO_NUMBERS = 20


class _KenoNumberButton(ui.Button):
    def __init__(self, view_ref: "KenoView", number: int):
        super().__init__(style=ButtonStyle.secondary, label=str(number))
        self.view_ref = view_ref
        self.number = number
        self.selected = False

    async def callback(self, interaction: discord.Interaction):
        if self.view_ref.played:
            return
        if self.selected:
            self.selected = False
            self.view_ref.selected_numbers.discard(self.number)
        elif len(self.view_ref.selected_numbers) < KENO_PICK_COUNT:
            self.selected = True
            self.view_ref.selected_numbers.add(self.number)
        self.view_ref.build()
        await interaction.response.edit_message(view=self.view_ref)


class KenoView(ui.LayoutView):
    def __init__(
        self,
        cog,
        ctx: Context,
        bet: int,
        wallet: int = 0,
    ):
        super().__init__(timeout=120)
        self.cog = cog
        self.ctx = ctx
        self.bet = bet
        self.wallet = wallet
        self.selected_numbers: set[int] = set()
        self.drawn: set[int] = set()
        self.matches: set[int] = set()
        self.played = False
        self.outcome: Optional[str] = None
        self.result: Optional[str] = None
        self.message: Optional[discord.Message] = None
        self.number_buttons: list[_KenoNumberButton] = [
            _KenoNumberButton(self, n) for n in range(1, KENO_NUMBERS + 1)
        ]
        self.build()

    async def _refresh_wallet(self):
        bal = await get_balance(self.cog.bot.db, self.ctx.author.id)
        self.wallet = int(bal["wallet"])

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return interaction.user.id == self.ctx.author.id

    def build(self):
        self.clear_items()
        E = EMOJIS.ECONOMY
        coin = E.GAMBLING_COIN
        chips = E.GAMBLING_CHIPS

        payout_table = " · ".join(f"**{k}/5** = {v}x" for k, v in KENO_PAYOUTS.items())
        header = (
            "## Keno\n"
            "Pick **5 numbers** from 1–20. The bot draws 5 of its own. "
            f"Match more to pay more.\n-# Payouts: {payout_table}"
        )
        stats = " · ".join(
            [
                f"{coin} **${self.wallet:,}**",
                f"{chips} **${self.bet:,}**",
                f"Picked **{len(self.selected_numbers)}/{KENO_PICK_COUNT}**",
            ]
        )
        items: list = [
            ui.TextDisplay(header),
            ui.TextDisplay(stats),
            ui.Separator(),
        ]

        for btn in self.number_buttons:
            btn.disabled = self.played
            if self.played:
                if btn.number in self.matches:
                    btn.style = ButtonStyle.success
                elif btn.number in self.drawn:
                    btn.style = ButtonStyle.primary
                elif btn.number in self.selected_numbers:
                    btn.style = ButtonStyle.danger
                else:
                    btn.style = ButtonStyle.secondary
            else:
                btn.style = ButtonStyle.primary if btn.selected else ButtonStyle.secondary

        for row in range(4):
            row_buttons = self.number_buttons[row * 5 : (row + 1) * 5]
            items.append(ui.ActionRow(*row_buttons))

        if self.outcome:
            items.append(ui.Separator())
            items.append(ui.TextDisplay(self.outcome))

        items.append(ui.Separator())

        if not self.played:
            play_btn = ui.Button(
                label="Draw",
                style=ButtonStyle.success,
                disabled=len(self.selected_numbers) != KENO_PICK_COUNT,
            )
            play_btn.callback = self._on_play
            quick_btn = ui.Button(label="Quick Pick", style=ButtonStyle.primary)
            quick_btn.callback = self._on_quick
            clear_btn = ui.Button(label="Clear", style=ButtonStyle.danger)
            clear_btn.callback = self._on_clear
            items.append(ui.ActionRow(play_btn, quick_btn, clear_btn))
        else:
            again = _again_button("keno", self.ctx.author.id, self.bet)
            items.append(ui.ActionRow(again))
            self.timeout = None

        accent = COLORS.NEUTRAL
        if self.result == "win":
            accent = COLORS.APPROVE
        elif self.result == "lose":
            accent = COLORS.DENY
        self.add_item(ui.Container(*items, accent_colour=accent))

    async def _on_play(self, interaction: discord.Interaction):
        if getattr(self, "_processing", False) or self.played:
            return await interaction.response.defer()
        locale = await resolve_locale(
            self.cog.bot,
            user_id=interaction.user.id,
            guild_id=interaction.guild.id if interaction.guild else None,
        )
        if len(self.selected_numbers) != KENO_PICK_COUNT:
            return await interaction.response.send_message(
                await tr(
                    "cogs.eco.gambling.keno.pick_count",
                    locale=locale,
                    keno_pick_count=KENO_PICK_COUNT,
                ),
                ephemeral=True,
            )
        self._processing = True
        try:
            await interaction.response.defer()
            db = self.cog.bot.db
            bal = await get_balance(db, self.ctx.author.id)
            self.wallet = int(bal["wallet"])
            if bal["wallet"] < self.bet:
                self.outcome = await tr(
                    "cogs.eco.gambling.keno.not_enough",
                    locale=locale,
                    needed_amount=f"{self.bet:,}",
                )
                self.build()
                return await interaction.edit_original_response(view=self)
            ok = await remove_currency(db, self.ctx.author.id, self.bet)
            if not ok:
                self.outcome = await tr("cogs.eco.gambling.keno.deduct_failed", locale=locale)
                self.build()
                return await interaction.edit_original_response(view=self)

            self.drawn = set(random.sample(range(1, KENO_NUMBERS + 1), KENO_PICK_COUNT))
            self.matches = self.selected_numbers & self.drawn
            multi = KENO_PAYOUTS.get(len(self.matches), 0)
            gamble_multi = await get_gamble_multiplier(db, self.ctx.author.id)
            winnings = int(self.bet * multi * gamble_multi)
            net = winnings - self.bet

            approve = EMOJIS.CONTEXT.APPROVE
            deny = EMOJIS.CONTEXT.DENY
            if winnings > 0:
                await add_currency(db, self.ctx.author.id, winnings)
                self.result = "win" if net > 0 else "lose"
                verb = "won" if net > 0 else "lost"
                result_text = await tr(
                    "cogs.eco.gambling.keno.result",
                    locale=locale,
                    matches_count=len(self.matches),
                    keno_pick_count=KENO_PICK_COUNT,
                    verb=verb,
                    amount=f"{abs(net):,}",
                    multiplier=multi,
                )
                self.outcome = f"{approve if net > 0 else deny} {result_text}"
                tx = net
            else:
                self.result = "lose"
                lost, refund = await gambling_loss_amount(db, self.ctx.author.id, self.bet)
                no_payout_text = await tr(
                    "cogs.eco.gambling.keno.no_payout",
                    locale=locale,
                    matches_count=len(self.matches),
                    keno_pick_count=KENO_PICK_COUNT,
                    lost_amount=f"{lost:,}",
                )
                self.outcome = f"{deny} {no_payout_text}"
                tx = -lost

            self.played = True
            try:
                await db.execute(
                    "INSERT INTO economy.transactions (user_id, type, amount, currency, description) VALUES ($1, 'keno', $2, 'aura', $3)",
                    self.ctx.author.id,
                    tx,
                    f"keno: {len(self.matches)}/{KENO_PICK_COUNT} matches",
                )
            except Exception:
                log.exception("keno tx failed")
            await add_xp(db, self.ctx.author.id, 10)
            await update_quest_progress(db, self.ctx.author.id, "gamble_count")
            await self._refresh_wallet()
            self.build()
            await interaction.edit_original_response(view=self)
        except Exception:
            log.exception("keno play failed")
            try:
                await interaction.followup.send(
                    await tr("cogs.eco.gambling.generic_error", locale=locale), ephemeral=True
                )
            except Exception:
                pass
        finally:
            self._processing = False

    async def _on_quick(self, interaction: discord.Interaction):
        if self.played:
            return
        self.selected_numbers = set(random.sample(range(1, KENO_NUMBERS + 1), KENO_PICK_COUNT))
        for btn in self.number_buttons:
            btn.selected = btn.number in self.selected_numbers
        self.build()
        await interaction.response.edit_message(view=self)

    async def _on_clear(self, interaction: discord.Interaction):
        if self.played:
            return
        self.selected_numbers.clear()
        for btn in self.number_buttons:
            btn.selected = False
        self.build()
        await interaction.response.edit_message(view=self)

    async def _on_again(self, interaction: discord.Interaction):
        self.played = False
        self.selected_numbers.clear()
        self.drawn.clear()
        self.matches.clear()
        self.outcome = None
        self.result = None
        for btn in self.number_buttons:
            btn.selected = False
        await self._refresh_wallet()
        self.build()
        await interaction.response.edit_message(view=self)

    async def on_timeout(self):
        if self.played or self.message is None:
            return
        try:
            self.clear_items()
            self.add_item(await _timeout_container(self.ctx))
            await self.message.edit(view=self)
        except Exception:
            pass
