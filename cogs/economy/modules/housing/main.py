# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

from typing import Optional

import discord

from cogs.economy.modules._header import *
from cogs.economy.modules._base import BaseEcoMixin


HOUSE_TIERS = {
    1: {"name": "Apartment", "price": 150_000, "storage": 20},
    2: {"name": "House", "price": 750_000, "storage": 60},
    3: {"name": "Mansion", "price": 3_500_000, "storage": 150},
    4: {"name": "Estate", "price": 15_000_000, "storage": 400},
}


def _tier_info(tier: int) -> Optional[dict]:
    return HOUSE_TIERS.get(tier)


async def _get_house(db, user_id: int):
    return await db.fetchrow(
        """
        SELECT * FROM economy.houses
        WHERE owner_id = $1 OR partner_id = $1
        ORDER BY purchased_at LIMIT 1
        """,
        user_id,
    )


class HousingMixin(BaseEcoMixin):
    @group(
        name="house",
        description="Buy, upgrade, and manage your house.",
        invoke_without_command=True,
    )
    async def house(self, ctx: Context) -> None:
        await self.house_view(ctx)

    @house.command(
        name="view",
        description="View your house and storage.",
    )
    async def house_view(self, ctx: Context, member: Optional[discord.Member] = None) -> None:
        target = member or ctx.author
        h = await _get_house(self.bot.db, target.id)
        if not h:
            tiers_lines = "\n".join(
                f"`Tier {t}` **{info['name']}** — ${info['price']:,} (storage: {info['storage']})"
                for t, info in HOUSE_TIERS.items()
            )
            return await ctx.warn(
                await ctx.tr(
                    "cogs.eco.house_view.no_house",
                    target_mention=target.mention,
                    prefix=ctx.clean_prefix,
                    tiers_lines=tiers_lines,
                )
            )
        info = _tier_info(int(h["tier"])) or {"name": "Unknown", "storage": 0}
        partner = f"<@{h['partner_id']}>" if h["partner_id"] else "*solo*"
        em = Embed(color=COLORS.NEUTRAL)
        em.set_author(
            name=f"{target.display_name} — {info['name']}",
            icon_url=getattr(target.display_avatar, "url", None),
        )
        em.add_field(name="Tier", value=f"`{h['tier']}` ({info['name']})", inline=True)
        em.add_field(name="Storage", value=f"`{h['storage_used']}/{info['storage']}`", inline=True)
        em.add_field(name="Co-owner", value=partner, inline=True)
        em.add_field(
            name="Purchased", value=f"<t:{int(h['purchased_at'].timestamp())}:R>", inline=True
        )
        await ctx.send(embed=em)

    @house.command(
        name="buy",
        description="Buy a house at the given tier.",
        brief="1",
    )
    async def house_buy(self, ctx: Context, tier: int) -> None:
        info = _tier_info(tier)
        if not info:
            return await ctx.warn(
                await ctx.tr(
                    "cogs.eco.house_buy.invalid_tier",
                    valid_tiers=list(HOUSE_TIERS.keys()),
                )
            )
        if await _get_house(self.bot.db, ctx.author.id):
            return await ctx.warn(
                await ctx.tr(
                    "cogs.eco.house_buy.already_own",
                    prefix=ctx.clean_prefix,
                )
            )
        bal = await get_balance(self.bot.db, ctx.author.id)
        if int(bal["wallet"]) < info["price"]:
            return await ctx.warn(
                await ctx.tr(
                    "cogs.eco.house_buy.insufficient_funds",
                    cost=f"{info['price']:,}",
                    house_type=info["name"],
                )
            )
        confirmed = await ctx.prompt(
            title=await ctx.tr(
                "cogs.eco.house_buy.prompt_title",
                house_type=info["name"],
            ),
            description=await ctx.tr(
                "cogs.eco.house_buy.prompt_desc",
                cost=f"{info['price']:,}",
                tier=tier,
                house_type=info["name"],
                storage=info["storage"],
            ),
            user=ctx.author,
        )
        if not confirmed:
            return await ctx.neutral(await ctx.tr("common.cancelled"))
        if not await remove_currency(self.bot.db, ctx.author.id, info["price"]):
            return await ctx.warn(await ctx.tr("cogs.eco.house_buy.no_longer_enough"))
        await self.bot.db.execute(
            "INSERT INTO economy.houses (owner_id, tier) VALUES ($1, $2)",
            ctx.author.id,
            tier,
        )
        await ctx.approve(
            await ctx.tr(
                "cogs.eco.house_buy.success",
                house_type=info["name"],
                cost=f"{info['price']:,}",
            )
        )

    @house.command(
        name="upgrade",
        description="Upgrade your house to a higher tier (pays the difference).",
        brief="2",
    )
    async def house_upgrade(self, ctx: Context, tier: int) -> None:
        h = await _get_house(self.bot.db, ctx.author.id)
        if not h:
            return await ctx.warn(await ctx.tr("cogs.eco.house.no_house"))
        if int(h["owner_id"]) != ctx.author.id:
            return await ctx.warn(await ctx.tr("cogs.eco.house_upgrade.not_owner"))
        if tier <= int(h["tier"]):
            return await ctx.warn(await ctx.tr("cogs.eco.house_upgrade.not_higher"))
        info = _tier_info(tier)
        if not info:
            return await ctx.warn(await ctx.tr("cogs.eco.house_upgrade.invalid_tier"))
        current = _tier_info(int(h["tier"])) or {"price": 0}
        cost = info["price"] - int(current.get("price", 0))
        bal = await get_balance(self.bot.db, ctx.author.id)
        if int(bal["wallet"]) < cost:
            return await ctx.warn(
                await ctx.tr(
                    "cogs.eco.house_upgrade.insufficient_funds",
                    cost=f"{cost:,}",
                )
            )
        if not await remove_currency(self.bot.db, ctx.author.id, cost):
            return await ctx.warn(await ctx.tr("cogs.eco.generic.deduct_failed"))
        await self.bot.db.execute(
            "UPDATE economy.houses SET tier = $1 WHERE id = $2",
            tier,
            h["id"],
        )
        await ctx.approve(
            await ctx.tr(
                "cogs.eco.house_upgrade.success",
                house_type=info["name"],
                cost=f"{cost:,}",
            )
        )

    @house.command(
        name="joint",
        description="Add a partner as co-owner of your house.",
        brief="@partner",
    )
    async def house_joint(self, ctx: Context, partner: discord.Member) -> None:
        h = await _get_house(self.bot.db, ctx.author.id)
        if not h:
            return await ctx.warn(await ctx.tr("cogs.eco.house.no_house"))
        if int(h["owner_id"]) != ctx.author.id:
            return await ctx.warn(await ctx.tr("cogs.eco.house_joint.not_owner"))
        if partner.id == ctx.author.id:
            return await ctx.warn(await ctx.tr("cogs.eco.house_joint.not_self"))
        if h["partner_id"]:
            return await ctx.warn(
                await ctx.tr(
                    "cogs.eco.house_joint.already_has_partner",
                    current_partner=f"<@{h['partner_id']}>",
                )
            )
        confirmed = await ctx.prompt(
            title=await ctx.tr("cogs.eco.house_joint.prompt_title"),
            description=await ctx.tr(
                "cogs.eco.house_joint.prompt_desc",
                partner_mention=partner.mention,
            ),
            user=partner,
        )
        if not confirmed:
            return await ctx.neutral(await ctx.tr("cogs.eco.house_joint.declined"))
        await self.bot.db.execute(
            "UPDATE economy.houses SET partner_id = $1 WHERE id = $2",
            partner.id,
            h["id"],
        )
        await ctx.approve(
            await ctx.tr(
                "cogs.eco.house_joint.success",
                partner_mention=partner.mention,
            )
        )

    @house.command(
        name="sell",
        description="Sell your house back for 60% of the tier price.",
    )
    async def house_sell(self, ctx: Context) -> None:
        h = await _get_house(self.bot.db, ctx.author.id)
        if not h:
            return await ctx.warn(await ctx.tr("cogs.eco.house.no_house"))
        if int(h["owner_id"]) != ctx.author.id:
            return await ctx.warn(await ctx.tr("cogs.eco.house_sell.not_owner"))
        info = _tier_info(int(h["tier"]))
        refund = int(info["price"] * 0.6) if info else 0
        confirmed = await ctx.prompt(
            title=await ctx.tr("cogs.eco.house_sell.prompt_title"),
            description=await ctx.tr(
                "cogs.eco.house_sell.prompt_desc",
                house_type=info["name"] if info else "house",
                refund=f"{refund:,}",
            ),
            user=ctx.author,
        )
        if not confirmed:
            return await ctx.neutral(await ctx.tr("common.cancelled"))
        await self.bot.db.execute("DELETE FROM economy.houses WHERE id = $1", h["id"])
        await add_currency(self.bot.db, ctx.author.id, refund)
        await ctx.approve(
            await ctx.tr(
                "cogs.eco.house_sell.success",
                refund=f"{refund:,}",
            )
        )
