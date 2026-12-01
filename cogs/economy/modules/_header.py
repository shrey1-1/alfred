# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
"""Shared import surface for Economy cog mixin modules."""

from __future__ import annotations

import asyncio
from contextlib import suppress
import random
import time
import aiohttp
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING, Optional

import discord
from discord import ui, ButtonStyle, SelectOption
from discord.ext import commands
from discord.ext.commands import (
    BucketType,
    Cog,
    command,
    cooldown,
    group,
    hybrid_command,
    hybrid_group,
    is_owner,
)

from bot.slug.compat import COLORS, EMOJIS
from bot.slug.compat import log
from bot.slug.compat import (
    MixinMeta,
    CompositeMetaClass,
    check_voted_or_donor,
    has_perks,
)
from bot.slug.compat import FakePerms
from bot.slug.compat import Context, Embed
from bot.slug.paginator import PageNavigationModal, Paginator

from cogs.economy.helpers import (
    transfer,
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
    buy_share_price,
    sell_share_price,
    share_dividend,
    SHARE_PER_USER_CAP,
    SHARE_PER_USER_GLOBAL_CAP,
    SHARE_PER_TRADE_CAP,
    SHARE_SELL_TAX,
    SHARE_BUY_COOLDOWN_S,
    COOLDOWNS,
    COOLDOWN_LABELS,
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
    get_guild_settings,
    upsert_guild_settings,
    GUILD_SETTINGS_DEFAULTS,
    get_active_blessing,
    grant_blessing,
    get_pray_streak,
    bump_pray_streak,
    last_rep_given_at,
    record_rep,
    get_rep_count,
    PRAY_COOLDOWN,
    PRAY_DEFAULT_DURATION,
    REP_COOLDOWN,
    BUSINESS_MAX_TIER,
    BUSINESS_TIER_COST_FACTOR,
    BUSINESS_TIER_EARN_FACTOR,
    BUSINESS_SYNERGIES,
    BUSINESS_EVENT_POOL,
    BUSINESS_EVENT_CHANCE,
    compute_synergy_bonus,
    matched_synergies,
    business_tier_cost,
    business_tier_earnings,
    get_business_tier,
    get_all_business_tiers,
    upgrade_business_tier,
    get_business_managers,
    get_managed_businesses,
    hire_business_manager,
    fire_business_manager,
    maybe_roll_business_event,
    consume_business_event,
    INVESTMENT_RISK_TIERS,
    EARLY_WITHDRAW_PENALTY,
    COMPOUND_BONUS_WINDOW,
    COMPOUND_BONUS_PCT,
    HOT_PICK_BONUS,
    get_hot_pick,
    force_rotate_hot_pick,
    TITLE_DEFINITIONS,
    evaluate_titles,
    QUEST_RARITIES,
    QUEST_TEMPLATES,
    QUEST_SLOT_DURATIONS,
    QUEST_SLOT_COUNTS,
    QUEST_DAILY_SLOT,
    QUEST_WEEKLY_SLOT,
    QUEST_SPECIAL_SLOT,
    QUEST_BLESSED_SLOT,
    quest_template,
    quest_reward,
    quest_streak_multiplier,
    list_quest_slots,
    ensure_quest_slot,
    progress_quest_slot,
    claim_quest_slot,
    abandon_quest_slot,
    bump_quest_streak,
    get_quest_streak,
    ACHIEVEMENTS,
    achievement_template,
    get_user_achievements,
    unlock_achievement,
    evaluate_achievements,
    SERVER_QUEST_POOL,
    server_quest_template,
    get_active_server_quest,
    end_expired_server_quests,
    start_server_quest,
    update_server_quest_progress,
    get_server_quest_contributions,
    start_coop_quest,
    accept_coop_quest,
    update_coop_quest_progress,
    claim_coop_quest,
    get_quest_leaderboard,
)

if TYPE_CHECKING:
    from bot.slug.compat import Slug


E = EMOJIS.ECONOMY
VOTE_REWARD = 50_000
VOTE_XP = 100
VOTE_COOLDOWN = 43_200


def simple_embed(ctx: Context, title: str, description: str, color: int = COLORS.NEUTRAL) -> Embed:
    em = Embed(color=color)
    em.set_author(name=title, icon_url=getattr(ctx.author.display_avatar, "url", None))
    em.description = description
    return em
