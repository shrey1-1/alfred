# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

from typing import Optional

import discord

from cogs.economy.modules._header import *
from cogs.economy.modules._base import BaseEcoMixin


class RoleShopMixin(BaseEcoMixin):
    @group(
        name="roleshop",
        aliases=["rshop"],
        description="Server role shop — buy roles with in-game currency.",
        invoke_without_command=True,
    )
    async def roleshop(self, ctx: Context) -> None:
        await self.roleshop_list(ctx)

    @roleshop.command(
        name="list",
        description="Browse roles available for purchase.",
    )
    async def roleshop_list(self, ctx: Context) -> None:
        rows = await self.bot.db.fetch(
            """
            SELECT role_id, price, description, stock, sold
            FROM economy.role_shop WHERE guild_id = $1 ORDER BY price
            """,
            ctx.guild.id,
        )
        if not rows:
            return await ctx.warn(
                await ctx.tr("cogs.eco.roleshop.list.empty", prefix=ctx.clean_prefix)
            )

        entries = []
        for r in rows:
            role = ctx.guild.get_role(r["role_id"])
            mention = role.mention if role else f"~~deleted role `{r['role_id']}`~~"
            stock_str = (
                f" · stock: **{r['stock'] - r['sold']}/{r['stock']}**"
                if r["stock"] is not None
                else ""
            )
            desc = f" — *{r['description']}*" if r["description"] else ""
            entries.append(f"{mention} — **${int(r['price']):,}**{stock_str}{desc}")

        em = Embed(color=COLORS.NEUTRAL)
        em.set_author(
            name=await ctx.tr("cogs.eco.roleshop.list.author", guild_name=ctx.guild.name),
            icon_url=getattr(ctx.guild.icon, "url", None),
        )
        em.description = (
            "\n".join(entries)
            + "\n\n-# "
            + await ctx.tr("cogs.eco.roleshop.list.description", prefix=ctx.clean_prefix)
        )
        await ctx.send(embed=em)

    @roleshop.command(
        name="add",
        description="Add a role to the shop (admin only).",
        brief="@VIP 50000 --description Premium tier --stock 10",
    )
    @FakePerms("manage_guild")
    async def roleshop_add(
        self,
        ctx: Context,
        role: discord.Role,
        price: int,
        *,
        description: Optional[str] = None,
    ) -> None:
        if price <= 0:
            return await ctx.warn(await ctx.tr("cogs.eco.roleshop.add.price_positive"))
        if role >= ctx.guild.me.top_role:
            return await ctx.warn(
                await ctx.tr("cogs.eco.roleshop.add.role_too_high", role=role.mention)
            )
        if role.is_default() or role.is_premium_subscriber() or role.is_bot_managed():
            return await ctx.warn(await ctx.tr("cogs.eco.roleshop.add.cant_sell"))
        if role.permissions.administrator:
            return await ctx.warn(
                f"{role.mention} has the **Administrator** permission, so it can't be sold."
            )
        if ctx.author.id != ctx.guild.owner_id and role >= ctx.author.top_role:
            return await ctx.warn(
                f"{role.mention} is higher than or equal to your top role, so you can't list it."
            )
        await self.bot.db.execute(
            """
            INSERT INTO economy.role_shop (guild_id, role_id, price, description, added_by)
            VALUES ($1, $2, $3, $4, $5)
            ON CONFLICT (guild_id, role_id) DO UPDATE
                SET price = EXCLUDED.price,
                    description = EXCLUDED.description
            """,
            ctx.guild.id,
            role.id,
            price,
            description,
            ctx.author.id,
        )
        await ctx.approve(
            await ctx.tr("cogs.eco.roleshop.add.success", role=role.mention, price=f"{price:,}")
        )

    @roleshop.command(
        name="remove",
        description="Remove a role from the shop (admin only).",
        brief="@VIP",
    )
    @FakePerms("manage_guild")
    async def roleshop_remove(self, ctx: Context, role: discord.Role) -> None:
        result = await self.bot.db.execute(
            "DELETE FROM economy.role_shop WHERE guild_id = $1 AND role_id = $2",
            ctx.guild.id,
            role.id,
        )
        if result == "DELETE 0":
            return await ctx.warn(
                await ctx.tr("cogs.eco.roleshop.remove.not_found", role=role.mention)
            )
        await ctx.approve(await ctx.tr("cogs.eco.roleshop.remove.success", role=role.mention))

    @roleshop.command(
        name="edit",
        description="Edit a listing's price or description (admin only).",
        brief="@VIP 75000",
    )
    @FakePerms("manage_guild")
    async def roleshop_edit(
        self,
        ctx: Context,
        role: discord.Role,
        price: Optional[int] = None,
        *,
        description: Optional[str] = None,
    ) -> None:
        existing = await self.bot.db.fetchrow(
            "SELECT * FROM economy.role_shop WHERE guild_id = $1 AND role_id = $2",
            ctx.guild.id,
            role.id,
        )
        if not existing:
            return await ctx.warn(
                await ctx.tr("cogs.eco.roleshop.edit.not_found", role=role.mention)
            )
        new_price = price if price is not None else int(existing["price"])
        new_desc = description if description is not None else existing["description"]
        await self.bot.db.execute(
            """
            UPDATE economy.role_shop SET price = $1, description = $2
            WHERE guild_id = $3 AND role_id = $4
            """,
            new_price,
            new_desc,
            ctx.guild.id,
            role.id,
        )
        await ctx.approve(
            await ctx.tr(
                "cogs.eco.roleshop.edit.success", role=role.mention, price=f"{new_price:,}"
            )
        )

    @roleshop.command(
        name="stock",
        description="Set the stock for a role listing (admin only). Use `0` for unlimited.",
        brief="@VIP 10",
    )
    @FakePerms("manage_guild")
    async def roleshop_stock(self, ctx: Context, role: discord.Role, stock: int) -> None:
        if stock < 0:
            return await ctx.warn(await ctx.tr("cogs.eco.roleshop.stock.negative"))
        new_stock = None if stock == 0 else stock
        result = await self.bot.db.execute(
            "UPDATE economy.role_shop SET stock = $1 WHERE guild_id = $2 AND role_id = $3",
            new_stock,
            ctx.guild.id,
            role.id,
        )
        if result == "UPDATE 0":
            return await ctx.warn(
                await ctx.tr("cogs.eco.roleshop.stock.not_found", role=role.mention)
            )
        label = "unlimited" if new_stock is None else f"`{new_stock}`"
        await ctx.approve(
            await ctx.tr("cogs.eco.roleshop.stock.success", role=role.mention, label=label)
        )

    @roleshop.command(
        name="buy",
        description="Buy a role from the shop.",
        brief="@VIP",
    )
    async def roleshop_buy(self, ctx: Context, role: discord.Role) -> None:
        listing = await self.bot.db.fetchrow(
            "SELECT * FROM economy.role_shop WHERE guild_id = $1 AND role_id = $2",
            ctx.guild.id,
            role.id,
        )
        if not listing:
            return await ctx.warn(
                await ctx.tr("cogs.eco.roleshop.buy.not_in_shop", role=role.mention)
            )
        if listing["stock"] is not None and int(listing["sold"]) >= int(listing["stock"]):
            return await ctx.warn(await ctx.tr("cogs.eco.roleshop.buy.sold_out", role=role.mention))
        if role in ctx.author.roles:
            return await ctx.warn(
                await ctx.tr("cogs.eco.roleshop.buy.already_have", role=role.mention)
            )
        if role >= ctx.guild.me.top_role:
            return await ctx.warn(await ctx.tr("cogs.eco.roleshop.buy.bot_role_too_low"))

        price = int(listing["price"])
        bal = await get_balance(self.bot.db, ctx.author.id)
        if int(bal["wallet"]) < price:
            return await ctx.warn(
                await ctx.tr("cogs.eco.roleshop.buy.insufficient_funds", price=f"{price:,}")
            )

        if not await remove_currency(self.bot.db, ctx.author.id, price):
            return await ctx.warn(await ctx.tr("cogs.eco.roleshop.buy.deduct_failed"))
        if role.permissions.administrator or not role.is_assignable():
            await add_currency(self.bot.db, ctx.author.id, price)
            return await ctx.warn(
                "That role can no longer be granted, so your purchase was refunded."
            )
        try:
            await ctx.author.add_roles(role, reason=f"Roleshop purchase ({price:,})")
        except discord.Forbidden:
            await add_currency(self.bot.db, ctx.author.id, price)
            return await ctx.error(await ctx.tr("cogs.eco.roleshop.buy.permission_denied"))
        except discord.HTTPException as exc:
            await add_currency(self.bot.db, ctx.author.id, price)
            return await ctx.error(
                await ctx.tr("cogs.eco.roleshop.buy.assign_failed", error=str(exc))
            )

        await self.bot.db.execute(
            "UPDATE economy.role_shop SET sold = sold + 1 WHERE guild_id = $1 AND role_id = $2",
            ctx.guild.id,
            role.id,
        )
        await ctx.approve(
            await ctx.tr("cogs.eco.roleshop.buy.success", role=role.mention, price=f"{price:,}")
        )
