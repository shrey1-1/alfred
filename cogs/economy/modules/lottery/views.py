# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from cogs.economy.modules.lottery.helpers import (
    participant_count,
    user_total_paid,
)
import discord
from discord import ui, ButtonStyle, TextStyle

from bot.slug.compat import tr, resolve_locale
from bot.slug.compat import COLORS, EMOJIS
from cogs.economy.helpers import (
    add_currency,
    get_balance,
    remove_currency,
)
from cogs.economy.modules.lottery.helpers import (
    REFUND_WINDOW,
    add_to_jackpot,
    compute_tier_price,
    fetch_lottery,
    fetch_tiers,
    fetch_user_active_tickets,
)


_ANSI_GREEN = "[1;32m"
_ANSI_RESET = "[0m"


def _green_block(text: str) -> str:
    return f"```ansi\n{_ANSI_GREEN}{text}{_ANSI_RESET}\n```"


def _fmt_duration(seconds: int) -> str:
    if seconds <= 0:
        return "Ended"
    days, rem = divmod(seconds, 86400)
    hours, rem = divmod(rem, 3600)
    minutes, secs = divmod(rem, 60)
    parts = []
    if days:
        parts.append(f"{days}d")
    parts.append(f"{hours}h")
    parts.append(f"{minutes}m")
    parts.append(f"{secs}s")
    return " ".join(parts)


def build_lottery_embed(
    lottery: dict,
    *,
    tiers: list,
    my_paid: int,
    total_participants: int,
    color: int = COLORS.NEUTRAL,
) -> discord.Embed:
    jackpot = int(lottery["jackpot_total"])
    remaining = int((lottery["ends_at"] - datetime.now(timezone.utc)).total_seconds())
    chance = (my_paid / jackpot * 100.0) if my_paid > 0 and jackpot > 0 else 0.0

    em = discord.Embed(
        title=f"Lottery #{lottery['id']} — {lottery['name']}",
        description="Buy a ticket to enter. The more you spend, the better your odds. Good Luck!",
        color=COLORS.NEUTRAL,
    )
    em.add_field(name="Your Total Submission", value=_green_block(f"${my_paid:,}"), inline=True)
    em.add_field(name="Winning Chance", value=_green_block(f"{chance:.2f}%"), inline=True)
    em.add_field(
        name="Number of Risk Takers", value=_green_block(f"{total_participants:,}"), inline=True
    )
    em.add_field(name="Current Jackpot", value=_green_block(f"${jackpot:,}"), inline=True)
    em.add_field(name="Ends in", value=_green_block(_fmt_duration(remaining)), inline=True)

    if tiers:
        tier_lines = [
            f"• **{t['name']}** — ${compute_tier_price(int(t['base_price']), jackpot):,}"
            for t in tiers
        ]
        em.add_field(name="Tiers", value="\n".join(tier_lines), inline=False)

    em.set_footer(text=f"Percentage and jackpot may change over time • Lottery ID: {lottery['id']}")
    return em


class TicketBuyModal(ui.Modal):
    def __init__(
        self,
        lottery_id: int,
        tiers: list,
        jackpot: int,
        on_success,
        *,
        locale: str = "en",
        title: str | None = None,
        tier_label: str = "Choose a tier",
        qty_label: str = "Quantity (1–100)",
    ):
        super().__init__(title=title or f"Buy Tickets — Lottery #{lottery_id}")
        self.lottery_id = lottery_id
        self.tiers = tiers
        self.jackpot = jackpot
        self.on_success = on_success
        self.locale = locale

        self.tier_field = ui.RadioGroup(
            custom_id="tier",
            required=True,
            options=[],
        )
        for t in tiers:
            eff = compute_tier_price(int(t["base_price"]), jackpot)
            self.tier_field.add_option(
                label=f"{t['name']} — ${eff:,}",
                value=str(t["tier_id"]),
                description=f"Base ${int(t['base_price']):,}",
            )

        self.qty_field = ui.TextInput(
            placeholder="1",
            default="1",
            min_length=1,
            max_length=4,
            style=TextStyle.short,
            required=True,
        )

        self.add_item(ui.Label(text=tier_label, component=self.tier_field))
        self.add_item(ui.Label(text=qty_label, component=self.qty_field))

    async def on_submit(self, interaction: discord.Interaction):
        locale = self.locale
        try:
            qty = int(self.qty_field.value)
        except (TypeError, ValueError):
            return await interaction.response.send_message(
                await tr("cogs.eco.lottery_modal.qty_not_number", locale=locale),
                ephemeral=True,
            )
        if qty < 1 or qty > 100:
            return await interaction.response.send_message(
                await tr("cogs.eco.lottery_modal.qty_out_of_range", locale=locale),
                ephemeral=True,
            )
        try:
            tier_id = int(self.tier_field.value)
        except (TypeError, ValueError):
            return await interaction.response.send_message(
                await tr("cogs.eco.lottery_modal.no_tier", locale=locale),
                ephemeral=True,
            )
        await self.on_success(interaction, self.lottery_id, tier_id, qty)


class JumpToIdModal(ui.Modal):
    def __init__(
        self,
        on_jump,
        *,
        locale: str = "en",
        title: str = "Jump to Lottery",
        id_label: str = "Lottery ID",
    ):
        super().__init__(title=title)
        self.on_jump = on_jump
        self.locale = locale
        self.id_field = ui.TextInput(
            placeholder="123",
            min_length=1,
            max_length=10,
            style=TextStyle.short,
            required=True,
        )
        self.add_item(ui.Label(text=id_label, component=self.id_field))

    async def on_submit(self, interaction: discord.Interaction):
        try:
            lottery_id = int(self.id_field.value)
        except (TypeError, ValueError):
            return await interaction.response.send_message(
                await tr("cogs.eco.lottery_modal.id_not_number", locale=self.locale),
                ephemeral=True,
            )
        await self.on_jump(interaction, lottery_id)


class WithdrawConfirmView(ui.View):
    def __init__(
        self,
        ticket_id: int,
        on_confirm,
        *,
        locale: str = "en",
        labels: dict | None = None,
    ):
        super().__init__(timeout=60)
        self.ticket_id = ticket_id
        self.on_confirm = on_confirm
        self.locale = locale
        if labels:
            if "confirm" in labels:
                self.confirm.label = labels["confirm"]
            if "cancel" in labels:
                self.cancel.label = labels["cancel"]

    @ui.button(label="Confirm refund", style=ButtonStyle.danger)
    async def confirm(self, interaction: discord.Interaction, _: ui.Button):
        await self.on_confirm(interaction, self.ticket_id)
        for child in self.children:
            child.disabled = True
        try:
            await interaction.edit_original_response(view=self)
        except Exception:
            pass
        self.stop()

    @ui.button(label="Cancel", style=ButtonStyle.secondary)
    async def cancel(self, interaction: discord.Interaction, _: ui.Button):
        for child in self.children:
            child.disabled = True
        await interaction.response.edit_message(
            content=await tr("common.cancelled", locale=self.locale),
            view=self,
        )
        self.stop()


class WithdrawDMView(ui.View):
    def __init__(self, ticket_id: int, on_confirm):
        super().__init__(timeout=REFUND_WINDOW.total_seconds())
        self.ticket_id = ticket_id
        self.on_confirm = on_confirm

    @ui.button(label="Withdraw / Refund", style=ButtonStyle.danger)
    async def withdraw(self, interaction: discord.Interaction, _: ui.Button):
        await self.on_confirm(interaction, self.ticket_id)
        for child in self.children:
            child.disabled = True
        try:
            await interaction.message.edit(view=self)
        except Exception:
            pass
        self.stop()


class LotteryPaginator(ui.View):
    def __init__(
        self,
        cog,
        ctx,
        lotteries: list,
        invoker_id: int,
    ):
        super().__init__(timeout=180)
        self.cog = cog
        self.ctx = ctx
        self.lotteries = lotteries
        self.invoker_id = invoker_id
        self.index = 0
        self.message: Optional[discord.Message] = None

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.invoker_id:
            locale = await resolve_locale(
                self.cog.bot,
                user_id=interaction.user.id,
                guild_id=interaction.guild.id if interaction.guild else None,
            )
            await interaction.response.send_message(
                await tr("cogs.eco.view.not_yours", locale=locale),
                ephemeral=True,
            )
            return False
        return True

    async def render(self) -> tuple[discord.Embed, "LotteryPaginator"]:
        lot = self.lotteries[self.index]
        db = self.cog.bot.db
        tiers = await fetch_tiers(db, lot["id"])
        my_paid = await user_total_paid(db, lot["id"], self.invoker_id)
        participants = await participant_count(db, lot["id"])
        em = build_lottery_embed(
            lot,
            tiers=tiers,
            my_paid=my_paid,
            total_participants=participants,
            color=COLORS.NEUTRAL,
        )

        locale = await resolve_locale(
            self.cog.bot,
            user_id=self.invoker_id,
            guild_id=self.ctx.guild.id if getattr(self.ctx, "guild", None) else None,
        )
        self._locale = locale
        buy_label = await tr("cogs.eco.lottery.buy_button", locale=locale)
        withdraw_label = await tr("cogs.eco.lottery.withdraw_button", locale=locale)

        self.clear_items()
        self.add_item(self._prev_button())
        self.add_item(self._jump_button())
        self.add_item(self._next_button())
        self.add_item(self._close_button())

        self.add_item(self._buy_button(lot["id"], label=buy_label))

        active_tickets = await fetch_user_active_tickets(db, lot["id"], self.invoker_id)
        now = datetime.now(timezone.utc)
        refundable = [t for t in active_tickets if t["refund_window_until"] > now]
        if refundable:
            self.add_item(self._withdraw_button(refundable[0]["id"], label=withdraw_label))

        return em, self

    def _prev_button(self) -> ui.Button:
        b = ui.Button(
            style=ButtonStyle.secondary,
            emoji=EMOJIS.PAGINATOR.LEFT or "⬅",
            disabled=len(self.lotteries) <= 1 or self.index == 0,
            row=0,
        )

        async def _cb(interaction: discord.Interaction):
            self.index = max(0, self.index - 1)
            em, _ = await self.render()
            await interaction.response.edit_message(embed=em, view=self)

        b.callback = _cb
        return b

    def _next_button(self) -> ui.Button:
        b = ui.Button(
            style=ButtonStyle.secondary,
            emoji=EMOJIS.PAGINATOR.RIGHT or "➡",
            disabled=len(self.lotteries) <= 1 or self.index >= len(self.lotteries) - 1,
            row=0,
        )

        async def _cb(interaction: discord.Interaction):
            self.index = min(len(self.lotteries) - 1, self.index + 1)
            em, _ = await self.render()
            await interaction.response.edit_message(embed=em, view=self)

        b.callback = _cb
        return b

    def _jump_button(self) -> ui.Button:
        b = ui.Button(
            style=ButtonStyle.secondary,
            emoji=EMOJIS.PAGINATOR.FILTER or "\U0001f522",
            row=0,
        )

        async def _cb(interaction: discord.Interaction):
            locale = await resolve_locale(
                self.cog.bot,
                user_id=interaction.user.id,
                guild_id=interaction.guild.id if interaction.guild else None,
            )
            modal = JumpToIdModal(
                on_jump=self._jump_to,
                locale=locale,
                title=await tr("cogs.eco.lottery_modal.jump_title", locale=locale),
                id_label=await tr("cogs.eco.lottery_modal.id_label", locale=locale),
            )
            await interaction.response.send_modal(modal)

        b.callback = _cb
        return b

    def _close_button(self) -> ui.Button:
        b = ui.Button(
            style=ButtonStyle.secondary,
            emoji=EMOJIS.PAGINATOR.DENY or "⏹",
            row=0,
        )

        async def _cb(interaction: discord.Interaction):
            await interaction.response.defer()
            try:
                if self.message:
                    await self.message.delete()
            except Exception:
                pass
            self.stop()

        b.callback = _cb
        return b

    def _buy_button(self, lottery_id: int, *, label: str = "Buy Ticket") -> ui.Button:
        b = ui.Button(label=label, style=ButtonStyle.success, row=1)

        async def _cb(interaction: discord.Interaction):
            db = self.cog.bot.db
            locale = await resolve_locale(
                self.cog.bot,
                user_id=interaction.user.id,
                guild_id=interaction.guild.id if interaction.guild else None,
            )
            lot = await fetch_lottery(db, lottery_id)
            if not lot or lot["ended"]:
                return await interaction.response.send_message(
                    await tr("cogs.eco.lottery.not_active", locale=locale),
                    ephemeral=True,
                )
            tiers = await fetch_tiers(db, lottery_id)
            modal = TicketBuyModal(
                lottery_id=lottery_id,
                tiers=tiers,
                jackpot=int(lot["jackpot_total"]),
                on_success=self.cog.handle_ticket_purchase,
                locale=locale,
                title=await tr(
                    "cogs.eco.lottery_modal.buy_title",
                    locale=locale,
                    lottery_id=lottery_id,
                ),
                tier_label=await tr("cogs.eco.lottery_modal.tier_label", locale=locale),
                qty_label=await tr("cogs.eco.lottery_modal.qty_label", locale=locale),
            )
            await interaction.response.send_modal(modal)

        b.callback = _cb
        return b

    def _withdraw_button(self, ticket_id: int, *, label: str = "Withdraw") -> ui.Button:
        b = ui.Button(label=label, style=ButtonStyle.danger, row=1)

        async def _cb(interaction: discord.Interaction):
            locale = await resolve_locale(
                self.cog.bot,
                user_id=interaction.user.id,
                guild_id=interaction.guild.id if interaction.guild else None,
            )
            view = WithdrawConfirmView(
                ticket_id,
                self.cog.handle_withdraw,
                locale=locale,
                labels={
                    "confirm": await tr("cogs.eco.lottery.refund_button", locale=locale),
                    "cancel": await tr("common.cancel_button", locale=locale),
                },
            )
            await interaction.response.send_message(
                await tr("cogs.eco.lottery.confirm_refund", locale=locale),
                view=view,
                ephemeral=True,
            )

        b.callback = _cb
        return b

    async def _jump_to(self, interaction: discord.Interaction, lottery_id: int):
        locale = await resolve_locale(
            self.cog.bot,
            user_id=interaction.user.id,
            guild_id=interaction.guild.id if interaction.guild else None,
        )
        for i, lot in enumerate(self.lotteries):
            if int(lot["id"]) == lottery_id:
                self.index = i
                em, _ = await self.render()
                return await interaction.response.edit_message(embed=em, view=self)
        await interaction.response.send_message(
            await tr(
                "cogs.eco.lottery.not_in_list",
                locale=locale,
                lottery_id=lottery_id,
            ),
            ephemeral=True,
        )
