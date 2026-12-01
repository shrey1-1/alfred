# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

from cogs.economy.modules._header import *
from cogs.economy.modules._base import BaseEcoMixin
from cogs.economy.modules.shop.helpers import (
    ShopBrowserView,
    apply_purchase_effect,
    build_inventory_embed,
    format_item_block,
)


class ShopMixin(BaseEcoMixin):
    @hybrid_group(
        name="shop",
        description="Browse the item shop.",
        brief="shop",
        invoke_without_command=True,
    )
    async def shop(
        self,
        ctx: Context,
    ):
        view = ShopBrowserView(self, ctx)
        await view.build()
        view.message = await ctx.send(view=view)

    @shop.command(
        name="buy",
        description="Buy an item from the shop.",
        brief="fishing_rod 1",
        aliases=["purchase"],
    )
    async def shop_buy(
        self,
        ctx: Context,
        item_name: str,
        quantity: int = 1,
    ):
        db = self.bot.db
        item_id, item = find_item(item_name)
        if not item:
            return await ctx.warn(await ctx.tr("cogs.shop.buy.not_found", item_name=item_name))
        if quantity <= 0:
            return await ctx.warn(await ctx.tr("cogs.shop.buy.quantity_positive"))

        stock = item.get("stock", -1)
        if stock != -1 and stock < quantity:
            return await ctx.warn(await ctx.tr("cogs.shop.buy.insufficient_stock", stock=stock))

        total_cost = item["price"] * quantity
        ok = await self._confirm_spend(
            ctx,
            cost=total_cost,
            title=(
                await ctx.tr(
                    "cogs.shop.buy.confirm_title",
                    quantity=quantity,
                    name=item["name"],
                    emoji=item.get("emoji", ""),
                )
            ).strip(),
            details=await ctx.tr("cogs.shop.buy.confirm_details", price=fmt_money(item["price"])),
        )
        if not ok:
            return

        if not await remove_currency(db, ctx.author.id, total_cost):
            return await ctx.warn(
                await ctx.tr(
                    "cogs.shop.buy.insufficient_funds",
                    total_cost=fmt_money(total_cost),
                    quantity=quantity,
                    name=item["name"],
                )
            )

        if stock != -1:
            item["stock"] -= quantity

        em = await apply_purchase_effect(self, ctx, ctx.author.id, item_id, item, quantity)
        em.set_author(name=ctx.author.display_name, icon_url=ctx.author.display_avatar.url)
        await ctx.send(embed=em)

    @shop.command(
        name="sell",
        description="Sell an item back to the shop (50% value).",
        brief="fishing_rod 1",
    )
    async def shop_sell(
        self,
        ctx: Context,
        item_name: str,
        quantity: int = 1,
    ):
        db = self.bot.db
        item_id, item = find_item(item_name)
        if not item:
            return await ctx.warn(await ctx.tr("cogs.shop.sell.not_found", item_name=item_name))
        if quantity <= 0:
            return await ctx.warn(await ctx.tr("cogs.shop.sell.quantity_positive"))
        ok = await remove_from_inventory(db, ctx.author.id, item_id, quantity)
        if not ok:
            return await ctx.warn(
                await ctx.tr(
                    "cogs.shop.sell.insufficient_inventory", quantity=quantity, name=item["name"]
                )
            )
        sell_price = (item["price"] * quantity) // 2
        await add_currency(db, ctx.author.id, sell_price)
        await ctx.approve(
            await ctx.tr(
                "cogs.shop.sell.success",
                money_e=EMOJIS.ECONOMY.MONEY or "💰",
                quantity=quantity,
                emoji=item.get("emoji", ""),
                name=item["name"],
                sell_price=fmt_money(sell_price),
            )
        )

    @shop.command(
        name="info",
        description="View detailed information about an item.",
        brief="fishing_rod",
    )
    async def shop_info(
        self,
        ctx: Context,
        *,
        item_name: str,
    ):
        item_id, item = find_item(item_name)
        if not item:
            return await ctx.warn(await ctx.tr("cogs.shop.info.not_found", item_name=item_name))
        em = Embed(color=COLORS.NEUTRAL)
        em.set_author(name=f"{item.get('emoji', '')} {item['name']}")
        em.title = f"{item.get('emoji', '')} {item['name']} · *{item.get('rarity', 'Common')}*"
        em.description = format_item_block(item_id, item)
        em.add_field(
            name=await ctx.tr("cogs.shop.info.field_price", money_e=EMOJIS.ECONOMY.MONEY or "💰"),
            value=f"```\n{fmt_money(item['price'])}\n```",
            inline=True,
        )
        stock = item.get("stock", -1)
        em.add_field(
            name=await ctx.tr("cogs.shop.info.field_stock", loot_e=EMOJIS.ECONOMY.LOOT or "📦"),
            value=f"```\n{stock if stock != -1 else '∞'}\n```",
            inline=True,
        )
        em.add_field(
            name=await ctx.tr(
                "cogs.shop.info.field_category", filter_e=EMOJIS.PAGINATOR.FILTER or "📂"
            ),
            value=f"```\n{getattr(item.get('category'), 'value', 'Other')}\n```",
            inline=True,
        )
        await ctx.send(embed=em)

    @shop.command(
        name="gift",
        description="Gift an item to another user.",
        brief="@wanderer fishing_rod 1",
    )
    async def shop_gift(
        self,
        ctx: Context,
        member: discord.Member,
        item_name: str,
        quantity: int = 1,
    ):
        if member.id == ctx.author.id:
            return await ctx.warn(await ctx.tr("cogs.shop.gift.cannot_self"))
        if member.bot:
            return await ctx.warn(await ctx.tr("cogs.shop.gift.cannot_bot"))
        if quantity <= 0:
            return await ctx.warn(await ctx.tr("cogs.shop.gift.quantity_positive"))
        db = self.bot.db
        item_id, item = find_item(item_name)
        if not item:
            return await ctx.warn(await ctx.tr("cogs.shop.gift.not_found", item_name=item_name))
        ok = await remove_from_inventory(db, ctx.author.id, item_id, quantity)
        if not ok:
            return await ctx.warn(
                await ctx.tr(
                    "cogs.shop.gift.insufficient_inventory", quantity=quantity, name=item["name"]
                )
            )
        await ensure_account(db, member.id)
        await add_to_inventory(db, member.id, item_id, quantity)
        await ctx.approve(
            await ctx.tr(
                "cogs.shop.gift.success",
                gift_e=EMOJIS.ECONOMY.GIFT or "🎁",
                quantity=quantity,
                emoji=item.get("emoji", ""),
                name=item["name"],
                member=member.mention,
            )
        )

    @command(
        name="inventory",
        description="View your inventory.",
        brief="@wanderer",
        aliases=["items"],
    )
    async def inventory(
        self,
        ctx: Context,
        member: Optional[discord.Member] = None,
    ):
        target = member or ctx.author
        inv = await get_inventory(self.bot.db, target.id)
        em = await build_inventory_embed(
            bot=self.bot,
            target=target,
            inv=inv,
            guild_id=ctx.guild.id if ctx.guild else None,
        )
        em.set_footer(text=await ctx.tr("cogs.shop.inventory.footer", prefix=ctx.clean_prefix))
        await ctx.send(embed=em)

    @command(
        name="useitem",
        description="Use an item from your inventory.",
        brief="energy_drink",
        aliases=["use"],
    )
    async def useitem(
        self,
        ctx: Context,
        *,
        item_name: str,
    ):
        db = self.bot.db
        item_id, item = find_item(item_name)
        if not item:
            return await ctx.warn(await ctx.tr("cogs.shop.useitem.not_found", item_name=item_name))
        ok = await remove_from_inventory(db, ctx.author.id, item_id)
        if not ok:
            return await ctx.warn(
                await ctx.tr("cogs.shop.useitem.not_in_inventory", name=item["name"])
            )

        boost_e = EMOJIS.ECONOMY.LEVEL_UP or "⚡"
        if item.get("effect") == "reset_cooldowns":
            await reset_all_cooldowns(db, ctx.author.id)
            em = Embed(color=COLORS.APPROVE)
            em.description = await ctx.tr(
                "cogs.shop.useitem.effect_reset_cooldowns", boost_e=boost_e, name=item["name"]
            )
        elif item.get("boost_type"):
            duration = item.get("duration", 3600)
            expires = datetime.now(timezone.utc) + timedelta(seconds=duration)
            await db.execute(
                "INSERT INTO economy.active_boosts (user_id, boost_type, boost_value, expires_at) VALUES ($1, $2, $3, $4)",
                ctx.author.id,
                item["boost_type"],
                item.get("boost_value", 1.0),
                expires,
            )
            em = Embed(color=COLORS.APPROVE)
            em.description = await ctx.tr(
                "cogs.shop.useitem.effect_boost",
                boost_e=boost_e,
                name=item["name"],
                expires=int(expires.timestamp()),
            )
        elif item.get("effect") == "expand_bank":
            expand = item.get("expand_amount", 10000)
            await db.execute(
                "UPDATE economy.users SET bank_max = bank_max + $1 WHERE user_id = $2",
                expand,
                ctx.author.id,
            )
            em = Embed(color=COLORS.APPROVE)
            em.description = await ctx.tr(
                "cogs.shop.useitem.effect_expand_bank", bank_e=E.BANK, expand=f"{expand:,}"
            )
        else:
            await add_to_inventory(db, ctx.author.id, item_id)
            if item.get("category") == ShopCategory.TOOLS:
                return await ctx.neutral(
                    f"The **{item['name']}** is a tool! Its effects apply automatically as long as you have it in your inventory."
                )
            return await ctx.neutral(
                await ctx.tr("cogs.shop.useitem.not_usable", name=item["name"])
            )
        em.set_author(name=ctx.author.display_name, icon_url=ctx.author.display_avatar.url)
        await ctx.send(embed=em)

    @command(
        name="boosts",
        description="View your active boosts.",
        brief="boosts",
    )
    async def boosts(
        self,
        ctx: Context,
    ):
        db = self.bot.db
        rows = await db.fetch(
            "SELECT * FROM economy.active_boosts WHERE user_id = $1 AND expires_at > NOW() ORDER BY expires_at",
            ctx.author.id,
        )
        if not rows:
            return await ctx.neutral(await ctx.tr("cogs.shop.boosts.none_active"))
        lines = [
            f"⚡ **{r['boost_type']}** — {r['boost_value']}× · expires <t:{int(r['expires_at'].timestamp())}:R>"
            for r in rows
        ]
        em = Embed(color=COLORS.NEUTRAL)
        em.set_author(
            name=await ctx.tr("cogs.shop.boosts.author", name=ctx.author.display_name),
            icon_url=ctx.author.display_avatar.url,
        )
        em.description = "\n".join(lines)
        await ctx.send(embed=em)
