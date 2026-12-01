# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

import random
from datetime import datetime, timedelta, timezone
from typing import Optional

import discord
from discord import ui, ButtonStyle, SelectOption

from bot.slug.compat import COLORS, EMOJIS
from bot.slug.compat import Context, Embed
from bot.slug.compat import tr, resolve_locale

from cogs.economy.helpers import (
    fmt_money,
    fmt_short_money,
    add_currency,
    remove_currency,
    add_to_inventory,
    remove_from_inventory,
    get_inventory,
    reset_all_cooldowns,
    update_quest_progress,
    SHOP_ITEMS,
    ShopCategory,
)


_RARITY_ORDER = {"Legendary": 0, "Epic": 1, "Rare": 2, "Uncommon": 3, "Common": 4}


def _parse_emoji(value: Optional[str]):
    if not value:
        return None
    if value.startswith("<") and value.endswith(">"):
        try:
            return discord.PartialEmoji.from_str(value)
        except Exception:
            return None
    return value


def items_by_category(category: ShopCategory) -> list:
    return [(k, v) for k, v in SHOP_ITEMS.items() if v.get("category") == category]


def format_item_block(
    key: str,
    item: dict,
) -> str:
    rarity = item.get("rarity", "Common")
    stock = item.get("stock", -1)
    stock_str = f"{stock}/{item.get('max_stock', stock)}" if stock != -1 else "∞"
    extras: list = []
    if item.get("multiplier") and item.get("applies_to"):
        bonus_pct = int(round((item["multiplier"] - 1) * 100))
        extras.append(f"+{bonus_pct}% {item['applies_to']}")
    if item.get("boost_type"):
        extras.append(f"{item['boost_type']} ×{item.get('boost_value', 1.0)}")
    if item.get("effect"):
        extras.append(item["effect"].replace("_", " "))
    extra_str = f" · {' · '.join(extras)}" if extras else ""
    return (
        f"{item.get('emoji', '')} **{item['name']}** *[{rarity}]* — `{key}`\n"
        f"-# {fmt_money(item['price'])} · stock {stock_str}{extra_str}\n"
        f"-# {item.get('description', '')}"
    )


async def apply_purchase_effect(
    cog,
    ctx_or_interaction,
    user_id: int,
    item_id: str,
    item: dict,
    quantity: int,
) -> Embed:
    db = cog.bot.db

    boost_e = EMOJIS.ECONOMY.LEVEL_UP or "⚡"
    bank_e = EMOJIS.ECONOMY.BANK or "🏦"
    money_e = EMOJIS.ECONOMY.MONEY or "💰"
    shop_e = EMOJIS.ECONOMY.SHOP or "🛒"

    _guild = getattr(ctx_or_interaction, "guild", None)
    locale = await resolve_locale(
        cog.bot,
        user_id=user_id,
        guild_id=_guild.id if _guild else None,
    )

    if item.get("effect") == "reset_cooldowns":
        await reset_all_cooldowns(db, user_id)
        em = Embed(color=COLORS.APPROVE)
        em.description = await tr(
            "cogs.shop.effect_reset_cooldowns",
            locale=locale,
            boost_e=boost_e,
            name=item["name"],
        )
        await update_quest_progress(db, user_id, "buy")
        return em

    if item.get("effect") == "expand_bank":
        expand = int(item.get("expand_amount", 10000)) * quantity
        await db.execute(
            "UPDATE economy.users SET bank_max = bank_max + $1 WHERE user_id = $2",
            expand,
            user_id,
        )
        em = Embed(color=COLORS.APPROVE)
        em.description = await tr(
            "cogs.shop.effect_expand_bank",
            locale=locale,
            bank_e=bank_e,
            expand=f"{expand:,}",
        )
        await update_quest_progress(db, user_id, "buy")
        return em

    if item.get("effect") == "lottery":
        winnings = 0
        for _ in range(quantity):
            roll = random.random()
            if roll < 0.01:
                winnings += 50_000
            elif roll < 0.05:
                winnings += 10_000
            elif roll < 0.15:
                winnings += 2_000
            elif roll < 0.40:
                winnings += 500
            else:
                winnings += 50
        await add_currency(db, user_id, winnings)
        em = Embed(color=COLORS.APPROVE if winnings > item["price"] * quantity else COLORS.DENY)
        em.description = await tr(
            "cogs.shop.effect_lottery",
            locale=locale,
            quantity=quantity,
            money_e=money_e,
            winnings=fmt_money(winnings),
        )
        await update_quest_progress(db, user_id, "buy")
        return em

    if item.get("boost_type"):
        duration = int(item.get("duration", 3600))
        expires = datetime.now(timezone.utc) + timedelta(seconds=duration * quantity)
        await db.execute(
            "INSERT INTO economy.active_boosts (user_id, boost_type, boost_value, expires_at) VALUES ($1, $2, $3, $4)",
            user_id,
            item["boost_type"],
            float(item.get("boost_value", 1.0)),
            expires,
        )
        em = Embed(color=COLORS.APPROVE)
        em.description = await tr(
            "cogs.shop.effect_boost",
            locale=locale,
            boost_e=boost_e,
            name=item["name"],
            expires=int(expires.timestamp()),
        )
        await update_quest_progress(db, user_id, "buy")
        return em

    await add_to_inventory(db, user_id, item_id, quantity)
    await update_quest_progress(db, user_id, "buy")
    em = Embed(color=COLORS.APPROVE)
    em.description = await tr(
        "cogs.shop.purchase_item",
        locale=locale,
        shop_e=shop_e,
        quantity=quantity,
        emoji=item.get("emoji", ""),
        name=item["name"],
        price=fmt_money(item["price"] * quantity),
    )
    return em


async def build_inventory_embed(
    *,
    bot,
    target,
    inv: list,
    guild_id: Optional[int] = None,
) -> Embed:
    locale = await resolve_locale(
        bot,
        user_id=target.id,
        guild_id=guild_id,
    )
    em = Embed(color=COLORS.NEUTRAL)
    em.set_author(
        name=await tr(
            "cogs.shop.inventory.embed_author",
            locale=locale,
            target=target.display_name,
        ),
        icon_url=getattr(target.display_avatar, "url", None),
    )
    if not inv:
        em.description = await tr("cogs.shop.inventory.empty", locale=locale)
        return em

    by_category: dict = {}
    total_value = 0
    total_count = 0
    for it in inv:
        data = SHOP_ITEMS.get(it["item_id"])
        if not data:
            continue
        cat = getattr(data.get("category"), "value", "Other")
        by_category.setdefault(cat, []).append((data, int(it["quantity"])))
        total_value += int(data.get("price", 0)) * int(it["quantity"])
        total_count += int(it["quantity"])

    em.add_field(
        name=await tr(
            "cogs.shop.inventory.field_items",
            locale=locale,
            emoji=EMOJIS.ECONOMY.LOOT or "📦",
        ),
        value=f"```\n{total_count}\n```",
        inline=True,
    )
    em.add_field(
        name=await tr(
            "cogs.shop.inventory.field_total_value",
            locale=locale,
            emoji=EMOJIS.ECONOMY.MONEY or "💰",
        ),
        value=f"```\n{fmt_money(total_value)}\n```",
        inline=True,
    )
    em.add_field(
        name=await tr(
            "cogs.shop.inventory.field_categories",
            locale=locale,
            emoji=EMOJIS.PAGINATOR.FILTER or "📂",
        ),
        value=f"```\n{len(by_category)}\n```",
        inline=True,
    )

    for cat, items in sorted(by_category.items()):
        items.sort(key=lambda i: (_RARITY_ORDER.get(i[0].get("rarity", "Common"), 5), -i[1]))
        lines = []
        for data, qty in items:
            emoji = data.get("emoji", "")
            rar = data.get("rarity", "Common")
            applies = data.get("applies_to")
            multi = data.get("multiplier")
            extra = ""
            if applies and multi:
                bonus = int(round((multi - 1) * 100))
                extra = f" — `+{bonus}% {applies}`"
            lines.append(f"{emoji} **{data['name']}** [{rar}] × `{qty}`{extra}")
        em.add_field(name=cat, value="\n".join(lines), inline=False)
    return em


class ShopBrowserView(ui.LayoutView):
    PER_PAGE = 4

    def __init__(
        self,
        cog,
        ctx: Context,
    ):
        super().__init__(timeout=180)
        self.cog = cog
        self.ctx = ctx
        self.bot = ctx.bot
        self.message: Optional[discord.Message] = None
        self.category: ShopCategory = list(ShopCategory)[0]
        self.page: int = 0
        self.flash: Optional[str] = None
        self.pending: Optional[tuple[str, dict]] = None
        self.pending_qty: int = 1
        self.pending_wallet: int = 0

    async def interaction_check(
        self,
        interaction: discord.Interaction,
    ) -> bool:
        return interaction.user.id == self.ctx.author.id

    @property
    def category_items(self) -> list:
        return items_by_category(self.category)

    @property
    def total_pages(self) -> int:
        return max(1, (len(self.category_items) + self.PER_PAGE - 1) // self.PER_PAGE)

    async def build(self):
        self.clear_items()
        locale = await resolve_locale(
            self.bot,
            user_id=self.ctx.author.id,
            guild_id=self.ctx.guild.id if self.ctx.guild else None,
        )
        if self.pending is not None:
            await self._build_confirm(locale)
        else:
            await self._build_catalog(locale)

    async def _build_catalog(self, locale: str):
        shop_e = EMOJIS.ECONOMY.SHOP or "🛍️"
        items: list = []
        items.append(
            ui.TextDisplay(
                await tr(
                    "cogs.shop.browser.header",
                    locale=locale,
                    shop_e=shop_e,
                )
            )
        )
        items.append(ui.Separator())

        cat_select = ui.Select(
            placeholder=await tr(
                "cogs.shop.browser.category_placeholder",
                locale=locale,
                category=self.category.value,
            ),
            options=[
                SelectOption(
                    label=cat.value,
                    value=cat.name,
                    default=cat == self.category,
                )
                for cat in ShopCategory
            ],
            min_values=1,
            max_values=1,
        )

        async def _cat_picked(interaction: discord.Interaction):
            picked = ShopCategory[cat_select.values[0]]
            self.category = picked
            self.page = 0
            self.flash = None
            await self.build()
            await interaction.response.edit_message(view=self)

        cat_select.callback = _cat_picked
        items.append(ui.ActionRow(cat_select))
        items.append(ui.Separator())

        if not self.category_items:
            items.append(ui.TextDisplay(await tr("cogs.shop.browser.no_items", locale=locale)))
        else:
            start = self.page * self.PER_PAGE
            chunk = self.category_items[start : start + self.PER_PAGE]
            text_blocks = [format_item_block(k, v) for k, v in chunk]
            items.append(ui.TextDisplay("\n\n".join(text_blocks)))

            buy_select = ui.Select(
                placeholder=await tr(
                    "cogs.shop.browser.item_placeholder",
                    locale=locale,
                ),
                options=[
                    SelectOption(
                        label=f"{v['name']} — {fmt_short_money(v['price'])}"[:100],
                        value=k,
                        description=v.get("description", "")[:100],
                        emoji=_parse_emoji(v.get("emoji")),
                    )
                    for k, v in chunk
                ],
                min_values=1,
                max_values=1,
            )

            async def _buy_picked(interaction: discord.Interaction):
                picked_key = buy_select.values[0]
                await self._enter_confirm(interaction, picked_key)

            buy_select.callback = _buy_picked
            items.append(ui.ActionRow(buy_select))

            if self.total_pages > 1:

                async def _prev(interaction: discord.Interaction):
                    self.page = max(0, self.page - 1)
                    self.flash = None
                    await self.build()
                    await interaction.response.edit_message(view=self)

                async def _next(interaction: discord.Interaction):
                    self.page = min(self.total_pages - 1, self.page + 1)
                    self.flash = None
                    await self.build()
                    await interaction.response.edit_message(view=self)

                prev_btn = ui.Button(
                    style=ButtonStyle.secondary,
                    emoji=_parse_emoji(EMOJIS.PAGINATOR.LEFT) or "⬅",
                    disabled=self.page == 0,
                )
                prev_btn.callback = _prev
                page_btn = ui.Button(
                    label=f"{self.page + 1}/{self.total_pages}",
                    style=ButtonStyle.secondary,
                    disabled=True,
                )
                next_btn = ui.Button(
                    style=ButtonStyle.secondary,
                    emoji=_parse_emoji(EMOJIS.PAGINATOR.RIGHT) or "➡",
                    disabled=self.page >= self.total_pages - 1,
                )
                next_btn.callback = _next
                items.append(ui.ActionRow(prev_btn, page_btn, next_btn))

        if self.flash:
            items.append(ui.Separator())
            items.append(ui.TextDisplay(f"-# {self.flash}"))

        self.add_item(ui.Container(*items, accent_colour=COLORS.NEUTRAL))

    async def _build_confirm(self, locale: str):
        key, item = self.pending
        cost = item["price"] * self.pending_qty
        after = self.pending_wallet - cost

        items: list = []
        items.append(
            ui.TextDisplay(
                await tr(
                    "cogs.shop.browser.confirm_header",
                    locale=locale,
                    author=self.ctx.author.display_name,
                )
            )
        )
        items.append(
            ui.TextDisplay(
                f"### {item.get('emoji', '')} {item['name']} x {self.pending_qty}\n"
                f"-# {item.get('description', '')}"
            )
        )
        items.append(ui.Separator())
        items.append(ui.TextDisplay(f"**Cost:** ```ansi\n\x1b[1;31m-{fmt_money(cost)}\x1b[0m\n```"))
        items.append(ui.TextDisplay(f"**Wallet now:** ```\n{fmt_money(self.pending_wallet)}\n```"))
        items.append(
            ui.TextDisplay(f"**Wallet after:** ```ansi\n\x1b[1;32m{fmt_money(after)}\x1b[0m\n```")
        )
        items.append(ui.Separator())

        confirm_btn = ui.Button(
            label="Confirm",
            style=ButtonStyle.secondary,
            emoji=EMOJIS.CONTEXT.APPROVE or "✅",
        )

        async def _confirm(interaction: discord.Interaction):
            await self._do_purchase(interaction)

        confirm_btn.callback = _confirm

        cancel_btn = ui.Button(
            label="Cancel",
            style=ButtonStyle.secondary,
            emoji=EMOJIS.CONTEXT.DENY or "❌",
        )

        async def _cancel(interaction: discord.Interaction):
            self.pending = None
            _cancel_locale = await resolve_locale(
                self.bot,
                user_id=interaction.user.id,
                guild_id=interaction.guild.id if interaction.guild else None,
            )
            self.flash = await tr(
                "cogs.shop.browser.cancelled",
                locale=_cancel_locale,
            )
            await self.build()
            await interaction.response.edit_message(view=self)

        cancel_btn.callback = _cancel

        items.append(ui.ActionRow(confirm_btn, cancel_btn))
        self.add_item(ui.Container(*items, accent_colour=COLORS.WARN))

    async def _enter_confirm(
        self,
        interaction: discord.Interaction,
        key: str,
    ):
        item = SHOP_ITEMS.get(key)
        locale = await resolve_locale(
            self.bot,
            user_id=interaction.user.id,
            guild_id=interaction.guild.id if interaction.guild else None,
        )
        if not item:
            return await interaction.response.send_message(
                await tr("cogs.shop.browser.unknown_item", locale=locale),
                ephemeral=True,
            )
        from cogs.economy.helpers import get_balance

        bal = await get_balance(self.bot.db, self.ctx.author.id)
        if bal["wallet"] < item["price"]:
            return await interaction.response.send_message(
                await tr(
                    "cogs.shop.browser.insufficient_funds",
                    locale=locale,
                    wallet=f"{bal['wallet']:,}",
                    price=f"{item['price']:,}",
                ),
                ephemeral=True,
            )
        self.pending = (key, item)
        self.pending_qty = 1
        self.pending_wallet = int(bal["wallet"])
        self.flash = None
        await self.build()
        await interaction.response.edit_message(view=self)

    async def _do_purchase(
        self,
        interaction: discord.Interaction,
    ):
        if self.pending is None:
            return
        key, item = self.pending
        cost = item["price"] * self.pending_qty

        db = self.bot.db
        locale = await resolve_locale(
            self.bot,
            user_id=interaction.user.id,
            guild_id=interaction.guild.id if interaction.guild else None,
        )
        if not await remove_currency(db, interaction.user.id, cost):
            self.pending = None
            self.flash = await tr(
                "cogs.shop.browser.deduction_failed",
                locale=locale,
                cost=fmt_money(cost),
            )
            await self.build()
            if not interaction.response.is_done():
                return await interaction.response.edit_message(view=self)
            return await interaction.edit_original_response(view=self)

        stock = item.get("stock", -1)
        if stock != -1:
            item["stock"] -= self.pending_qty

        em = await apply_purchase_effect(
            self.cog,
            interaction,
            interaction.user.id,
            key,
            item,
            self.pending_qty,
        )

        self.pending = None
        self.flash = await tr(
            "cogs.shop.browser.purchase_success",
            locale=locale,
            emoji=item.get("emoji", ""),
            name=item["name"],
            cost=fmt_money(cost),
        )
        await self.build()
        if not interaction.response.is_done():
            await interaction.response.edit_message(view=self)
        else:
            await interaction.edit_original_response(view=self)
        try:
            await interaction.followup.send(embed=em, ephemeral=True)
        except Exception:
            pass
