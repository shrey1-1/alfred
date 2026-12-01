# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.

from __future__ import annotations

import random
import asyncio
from datetime import datetime, timedelta, timezone
import time
import aiohttp
from typing import TYPE_CHECKING, Optional

import discord
from discord import ui, ButtonStyle, SelectOption
from discord.ext import commands
from discord.ext.commands import hybrid_command, hybrid_group, command, Cog

from bot.slug.compat import COLORS, EMOJIS
from bot.slug.compat import MixinMeta, CompositeMetaClass, check_voted_or_donor
from bot.slug.compat import has_perks
from bot.slug.compat import tr, resolve_locale
from bot.slug.compat import Context, Embed
from .helpers import (
    fmt_money,
    fmt_short_money,
    ensure_account,
    account_exists,
    get_balance,
    add_currency,
    remove_currency,
    add_xp,
    add_to_inventory,
    remove_from_inventory,
    get_inventory,
    has_active_boost,
    reset_all_cooldowns,
    update_quest_progress,
    check_cooldown,
    set_cooldown,
    get_cooldown,
    get_earning_multiplier,
    get_gamble_multiplier,
    level_from_xp,
    xp_for_level,
    find_item,
    calculate_share_price,
    share_dividend,
    COOLDOWNS,
    SHOP_ITEMS,
    ShopCategory,
    JOBS,
    QUEST_POOL,
    WORK_SCENARIOS,
    HUNT_ANIMALS,
    FISH_CATCHES,
    MINE_ORES,
    FORAGE_ITEMS,
    DIG_FINDS,
    CHOP_RESULTS,
    CRIME_SCENARIOS,
    SEARCH_LOCATIONS,
    BEG_RESPONSES,
    LOOT_BOXES,
    EXPLORE_LOCATIONS,
    HARVEST_CROPS,
    CRAFT_ITEMS,
    SCAVENGE_FINDS,
    PATROL_EVENTS,
    TREASURE_HUNT,
    PICKPOCKET_TARGETS,
    ADVENTURE_EVENTS,
    earn_command,
    LAB_CONFIG,
    INVESTMENT_OPPORTUNITIES,
    BUSINESSES,
    calculate_level_progress,
    make_progress_bar,
)
from bot.slug.paginator import PageNavigationModal, Paginator
from cogs.economy.modules.core import CoreMixin
from cogs.economy.modules.earn import EarnMixin
from cogs.economy.modules.gambling import GamblingMixin
from cogs.economy.modules.gambling.games import PersistentPlayAgain
from cogs.economy.modules.shares import SharesMixin
from cogs.economy.modules.shop import ShopMixin
from cogs.economy.modules.quests import QuestsMixin
from cogs.economy.modules.profile import ProfileMixin
from cogs.economy.modules.daily import DailyMixin
from cogs.economy.modules.lottery import LotteryMixin
from cogs.economy.modules.companies import CompaniesMixin
from cogs.economy.modules.reputation import ReputationMixin
from cogs.economy.modules.police import PoliceMixin
from cogs.economy.modules.serverbank import ServerBankMixin
from cogs.economy.modules.housing import HousingMixin
from cogs.economy.modules.roleshop import RoleShopMixin
from cogs.economy.modules.giveaway import GiveawayMixin
from cogs.economy.listeners import reminder_loop


E = EMOJIS.ECONOMY

if TYPE_CHECKING:
    from bot.slug.compat import Slug


def simple_embed(ctx: Context, title: str, description: str, color: int = COLORS.NEUTRAL) -> Embed:
    em = Embed(color=color)
    em.set_author(name=title, icon_url=getattr(ctx.author.display_avatar, "url", None))
    em.description = description
    return em


VOTE_REWARD = 50_000
VOTE_XP = 100
VOTE_COOLDOWN = 43_200


class BankConnectView(ui.View):
    def __init__(self, cog, requester: discord.Member, target: discord.Member):
        super().__init__(timeout=120)
        self.cog = cog
        self.requester = requester
        self.target = target

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return interaction.user.id == self.target.id

    @ui.button(label="Accept", style=ButtonStyle.green, emoji=EMOJIS.CONTEXT.APPROVE)
    async def accept(self, interaction: discord.Interaction, button: ui.Button):
        db = self.cog.bot.db
        await db.execute(
            "UPDATE economy.bank_connections SET status = 'accepted' WHERE user_id = $1 AND friend_id = $2",
            self.requester.id,
            self.target.id,
        )
        for child in self.children:
            child.disabled = True
        em = Embed(color=COLORS.APPROVE)
        locale = await resolve_locale(
            self.cog.bot,
            user_id=interaction.user.id,
            guild_id=interaction.guild.id if interaction.guild else None,
        )
        em.description = f"{EMOJIS.CONTEXT.APPROVE} " + await tr(
            "cogs.eco.bank_connect_view.accepted",
            locale=locale,
            target=self.target.mention,
            requester=self.requester.mention,
        )
        await interaction.response.edit_message(embed=em, view=self)
        self.stop()

    @ui.button(label="Deny", style=ButtonStyle.danger, emoji=EMOJIS.CONTEXT.DENY)
    async def deny(self, interaction: discord.Interaction, button: ui.Button):
        db = self.cog.bot.db
        await db.execute(
            "DELETE FROM economy.bank_connections WHERE user_id = $1 AND friend_id = $2",
            self.requester.id,
            self.target.id,
        )
        for child in self.children:
            child.disabled = True
        em = Embed(color=COLORS.DENY)
        locale = await resolve_locale(
            self.cog.bot,
            user_id=interaction.user.id,
            guild_id=interaction.guild.id if interaction.guild else None,
        )
        em.description = f"{EMOJIS.CONTEXT.DENY} " + await tr(
            "cogs.eco.bank_connect_view.denied", locale=locale, target=self.target.mention
        )
        await interaction.response.edit_message(embed=em, view=self)
        self.stop()


class ShopCategorySelect(ui.Select):
    def __init__(self, cog):
        self.cog = cog
        options = [SelectOption(label=cat.value, value=cat.name) for cat in ShopCategory]
        super().__init__(placeholder="Select a category", options=options)

    async def callback(self, interaction: discord.Interaction):
        cat = ShopCategory[self.values[0]]
        items = {k: v for k, v in SHOP_ITEMS.items() if v["category"] == cat}
        locale = await resolve_locale(
            self.cog.bot,
            user_id=interaction.user.id,
            guild_id=interaction.guild.id if interaction.guild else None,
        )
        if not items:
            return await interaction.response.send_message(
                await tr("cogs.eco.shop_category_select.empty", locale=locale), ephemeral=True
            )
        em = Embed(color=COLORS.NEUTRAL)
        em.set_author(
            name=await tr("cogs.eco.shop_category_select.title", locale=locale, category=cat.value)
        )
        for item_id, item in items.items():
            stock_info = (
                f"({item.get('stock', 0)}/{item.get('max_stock', 0)})"
                if "max_stock" in item
                else "(∞/∞)"
            )
            rarity = item.get("rarity", "Common")
            price_str = fmt_short_money(item["price"]).replace(".0K", "K")

            field_name = f"{item['emoji']} {item['name']} {stock_info}"
            field_value = f"[{rarity}]\n**{price_str}**"
            em.add_field(name=field_name, value=field_value, inline=True)

        await interaction.response.edit_message(embed=em)


class ShopView(ui.View):
    def __init__(self, cog):
        super().__init__(timeout=120)
        self.add_item(ShopCategorySelect(cog))


class Economy(
    CoreMixin,
    EarnMixin,
    GamblingMixin,
    SharesMixin,
    ShopMixin,
    QuestsMixin,
    ProfileMixin,
    DailyMixin,
    LotteryMixin,
    CompaniesMixin,
    ReputationMixin,
    PoliceMixin,
    ServerBankMixin,
    HousingMixin,
    RoleShopMixin,
    GiveawayMixin,
    Cog,
    metaclass=CompositeMetaClass,
):
    """Earn, spend and gamble with the server economy."""

    def __init__(self, bot: "Slug"):
        self.bot = bot
        self._reminder_task: Optional[asyncio.Task] = None
        self._lottery_task: Optional[asyncio.Task] = None

    async def cog_load(self):
        # One run at a time per person per economy command. slug checked a cooldown and
        # set it later, so two quick `daily` (or `work`, `rob`, `sell`...) both paid out.
        # A second run while the first is going gets a short "already running" reply.
        for cmd in self.walk_commands():
            commands.max_concurrency(1, per=commands.BucketType.user, wait=False)(cmd)
        self._reminder_task = asyncio.create_task(reminder_loop(self.bot))
        self._lottery_task = asyncio.create_task(self._lottery_loop())
        self.bot.add_dynamic_items(PersistentPlayAgain)
        self._giveaway_start()

    async def cog_unload(self):
        for task in (self._reminder_task, self._lottery_task):
            if task is not None:
                task.cancel()
        self._giveaway_stop()
