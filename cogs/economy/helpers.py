# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

import random
import time
from datetime import datetime, timedelta, timezone
from enum import Enum
from typing import Optional, TYPE_CHECKING
from discord import Embed
import random
from datetime import datetime, timezone, timedelta
from bot.slug.compat import EMOJIS

if TYPE_CHECKING:
    from bot.slug.compat import Slug
    from bot.slug.compat import Context

from bot.slug.compat import Embed
from bot.slug.compat import COLORS


class Currency(Enum):
    MONEY = "dallars"


_E = EMOJIS.ECONOMY


def fmt_money(amount: int) -> str:
    return f"${amount:,}"


def fmt_short_money(amount: int) -> str:
    if amount >= 1_000_000_000:
        return f"${amount / 1_000_000_000:.1f}B"
    if amount >= 1_000_000:
        return f"${amount / 1_000_000:.1f}M"
    if amount >= 1_000:
        return f"${amount / 1_000:.1f}K"
    return f"${amount}"


COOLDOWNS = {
    "dividend": 86400,  # added in Alfred: slug paid dividends on every claim
    "beg": 300,
    "search": 480,
    "forage": 900,
    "dig": 900,
    "harvest": 900,
    "chop": 1200,
    "fish": 1200,
    "mine": 1200,
    "craft": 1200,
    "scavenge": 1200,
    "loot": 1500,
    "hunt": 1800,
    "explore": 1800,
    "patrol": 1800,
    "pickpocket": 2400,
    "work": 3600,
    "rob": 3600,
    "crime": 2700,
    "adventure": 3600,
    "treasure": 7200,
    "daily": 86400,
    "weekly": 604800,
    "monthly": 2592000,
    "vote": 43200,
    "heist": 7200,
}

COOLDOWN_LABELS = {
    "beg": "5 minutes",
    "search": "8 minutes",
    "forage": "15 minutes",
    "dig": "15 minutes",
    "harvest": "15 minutes",
    "chop": "20 minutes",
    "fish": "20 minutes",
    "mine": "20 minutes",
    "craft": "20 minutes",
    "scavenge": "20 minutes",
    "loot": "25 minutes",
    "hunt": "30 minutes",
    "explore": "30 minutes",
    "patrol": "30 minutes",
    "pickpocket": "40 minutes",
    "work": "1 hour",
    "rob": "1 hour",
    "crime": "45 minutes",
    "adventure": "1 hour",
    "treasure": "2 hours",
    "daily": "24 hours",
    "weekly": "7 days",
    "monthly": "30 days",
    "vote": "12 hours",
}


LAB_CONFIG = {
    "ampoule_price": 25000,
    "upgrade_base_cost": 150000,
    "upgrade_cost_multiplier": 1.5,
    "earnings_base": 1000,
    "earnings_per_ampoule": 30,
    "earnings_per_level_multiplier": 0.1,
    "level_exponent": 1.5,
    "base_boost": 1.35,
    "max_ampoules_per_level": 1000,
    "required_ampoules_base": 2000,
    "required_ampoules_multiplier": 1.4,
    "lab_max_level": 10,
    "max_lab_value": 100_000_000,
}


INVESTMENT_OPPORTUNITIES = {
    "venture_capital": {
        "name": "Venture Capital Fund",
        "cost": 50_000_000,
        "earnings": 200_000_000,
        "duration": 3600 * 24 * 30 * 6,
        "description": "High risk, high reward startup investment.",
    },
    "real_estate": {
        "name": "Real Estate",
        "cost": 100_000_000,
        "earnings": 150_000_000,
        "duration": 3600 * 24 * 30,
        "description": "Safe property investment.",
    },
}

BUSINESSES = {
    "lemonade_stand": {"name": "Lemonade Stand", "emoji": "🍋", "cost": 1500, "earnings": 2},
    "flower_stall": {"name": "Flower Stall", "emoji": "🌺", "cost": 7500, "earnings": 10},
    "food_truck": {"name": "Food Truck", "emoji": "🚚", "cost": 30000, "earnings": 40},
    "coffee_shop": {"name": "Coffee Shop", "emoji": "☕", "cost": 150000, "earnings": 150},
    "bakery": {"name": "Bakery", "emoji": "🥖", "cost": 450000, "earnings": 400},
    "convenience_store": {
        "name": "Convenience Store",
        "emoji": "🏪",
        "cost": 1050000,
        "earnings": 800,
    },
    "restaurant": {"name": "Restaurant", "emoji": "🍽️", "cost": 3000000, "earnings": 2000},
    "supermarket": {"name": "Supermarket", "emoji": "🛒", "cost": 7500000, "earnings": 4500},
    "hotel": {"name": "Hotel", "emoji": "🏨", "cost": 15000000, "earnings": 8000},
    "cinema": {"name": "Cinema", "emoji": "🎬", "cost": 30000000, "earnings": 15000},
    "theme_park": {"name": "Theme Park", "emoji": "🎢", "cost": 75000000, "earnings": 30000},
    "yacht_club": {"name": "Yacht Club", "emoji": "⛵", "cost": 225000000, "earnings": 80000},
    "tech_startup": {"name": "Tech Startup", "emoji": "💻", "cost": 450000000, "earnings": 150000},
    "oil_rig": {"name": "Oil Rig", "emoji": "🛢️", "cost": 600000000, "earnings": 200000},
    "private_jet_dealer": {
        "name": "Private Jet Dealer",
        "emoji": "✈️",
        "cost": 750000000,
        "earnings": 250000,
    },
    "space_station": {
        "name": "Space Station",
        "emoji": "🚀",
        "cost": 3000000000,
        "earnings": 500000,
    },
}


class ShopCategory(Enum):
    TOOLS = "⛏️ Tools"
    COLLECTIBLES = "🎭 Collectibles"
    BOOSTERS = "⚡ Boosters"
    CONSUMABLES = "🧪 Consumables"
    SPECIAL = "🌟 Special"


SHOP_ITEMS = {
    "quest_scroll": {
        "name": "Quest Scroll",
        "emoji": "📜",
        "description": "Re-roll one of your quest slots",
        "price": 150000,
        "category": ShopCategory.CONSUMABLES,
        "rarity": "Rare",
        "stock": 99,
        "max_stock": 99,
        "effect": "quest_reroll",
    },
    "mystery_scroll": {
        "name": "Mystery Quest Scroll",
        "emoji": "🪄",
        "description": "Re-roll one quest slot — guaranteed legendary",
        "price": 600000,
        "category": ShopCategory.CONSUMABLES,
        "rarity": "Epic",
        "stock": 25,
        "max_stock": 25,
        "effect": "quest_reroll_legendary",
    },
    "padlock": {
        "name": "Padlock",
        "emoji": "🔒",
        "description": "Secure your wallet from robbers",
        "price": 45000,
        "category": ShopCategory.TOOLS,
        "rarity": "Common",
        "stock": 4,
        "max_stock": 4,
    },
    "axe": {
        "name": "Axe",
        "emoji": "🪓",
        "description": "Chop trees efficiently",
        "price": 100000,
        "category": ShopCategory.TOOLS,
        "rarity": "Common",
        "stock": 4,
        "max_stock": 4,
        "multiplier": 1.25,
        "applies_to": "chop",
    },
    "computer": {
        "name": "Computer",
        "emoji": "💻",
        "description": "Work as a developer",
        "price": 90000,
        "category": ShopCategory.TOOLS,
        "rarity": "Rare",
        "stock": 1,
        "max_stock": 1,
        "multiplier": 1.5,
        "applies_to": "work",
    },
    "fishing_rod": {
        "name": "Fishing Rod",
        "emoji": "🎣",
        "description": "Increases fish command earnings by 25%",
        "price": 7500,
        "category": ShopCategory.TOOLS,
        "rarity": "Common",
        "stock": 5,
        "max_stock": 5,
        "multiplier": 1.25,
        "applies_to": "fish",
    },
    "pickaxe": {
        "name": "Pickaxe",
        "emoji": "⛏️",
        "description": "Increases mine command earnings by 25%",
        "price": 7500,
        "category": ShopCategory.TOOLS,
        "rarity": "Common",
        "stock": 5,
        "max_stock": 5,
        "multiplier": 1.25,
        "applies_to": "mine",
    },
    "hunting_rifle": {
        "name": "Hunting Rifle",
        "emoji": "🔫",
        "description": "Increases hunt command earnings by 25%",
        "price": 9000,
        "category": ShopCategory.TOOLS,
        "rarity": "Common",
        "stock": 5,
        "max_stock": 5,
        "multiplier": 1.25,
        "applies_to": "hunt",
    },
    "lucky_charm": {
        "name": "Lucky Charm",
        "emoji": "🍀",
        "description": "2x gambling winnings for 1 hour",
        "price": 22500,
        "category": ShopCategory.BOOSTERS,
        "rarity": "Rare",
        "stock": 3,
        "max_stock": 3,
        "duration": 3600,
        "boost_type": "gamble_multi",
        "boost_value": 2.0,
    },
    "rabbits_foot": {
        "name": "Rabbit's Foot",
        "emoji": "🐇",
        "description": "+10% earn-command crit chance for 1 hour",
        "price": 36000,
        "category": ShopCategory.BOOSTERS,
        "rarity": "Rare",
        "stock": 3,
        "max_stock": 3,
        "duration": 3600,
        "boost_type": "earn_crit",
        "boost_value": 0.10,
    },
    "shovel": {
        "name": "Shovel",
        "emoji": "🪏",
        "description": "+25% dig command earnings",
        "price": 7500,
        "category": ShopCategory.TOOLS,
        "rarity": "Common",
        "stock": 5,
        "max_stock": 5,
        "multiplier": 1.25,
        "applies_to": "dig",
    },
    "scythe": {
        "name": "Scythe",
        "emoji": "🌾",
        "description": "+25% harvest command earnings",
        "price": 7500,
        "category": ShopCategory.TOOLS,
        "rarity": "Common",
        "stock": 5,
        "max_stock": 5,
        "multiplier": 1.25,
        "applies_to": "harvest",
    },
    "compass": {
        "name": "Adventurer's Compass",
        "emoji": "🧭",
        "description": "+30% explore/treasure/adventure earnings",
        "price": 24000,
        "category": ShopCategory.TOOLS,
        "rarity": "Rare",
        "stock": 3,
        "max_stock": 3,
        "passive_boost": 0.30,
    },
}

JOBS = {
    "developer": {
        "name": "Software Developer",
        "emoji": "💻",
        "salary_min": 800,
        "salary_max": 1500,
        "description": "Write code, fix bugs, ship features",
        "level_req": 5,
    },
    "chef": {
        "name": "Chef",
        "emoji": "👨‍🍳",
        "salary_min": 400,
        "salary_max": 900,
        "description": "Cook gourmet meals for the elite",
        "level_req": 0,
    },
    "doctor": {
        "name": "Doctor",
        "emoji": "👨‍⚕️",
        "salary_min": 1000,
        "salary_max": 2000,
        "description": "Save lives, earn big",
        "level_req": 10,
    },
    "artist": {
        "name": "Digital Artist",
        "emoji": "🎨",
        "salary_min": 300,
        "salary_max": 800,
        "description": "Create stunning digital art",
        "level_req": 0,
    },
    "streamer": {
        "name": "Content Creator",
        "emoji": "📺",
        "salary_min": 200,
        "salary_max": 2500,
        "description": "Stream, create content, go viral",
        "level_req": 3,
    },
    "pilot": {
        "name": "Pilot",
        "emoji": "✈️",
        "salary_min": 1200,
        "salary_max": 2200,
        "description": "Fly commercial jets across the world",
        "level_req": 15,
    },
    "detective": {
        "name": "Detective",
        "emoji": "🕵️",
        "salary_min": 700,
        "salary_max": 1400,
        "description": "Solve mysteries and crimes",
        "level_req": 7,
    },
    "astronaut": {
        "name": "Astronaut",
        "emoji": "🧑‍🚀",
        "salary_min": 2000,
        "salary_max": 4000,
        "description": "Explore the cosmos",
        "level_req": 25,
    },
}


QUEST_POOL = [
    {
        "id": "earn_500",
        "name": "Earn 500 Aura",
        "description": "Earn a total of 500 Aura from any commands",
        "type": "earn",
        "target": 500,
        "reward_money": 200,
        "reward_xp": 50,
    },
    {
        "id": "gamble_5",
        "name": "Gambler's Run",
        "description": "Play 5 gambling games",
        "type": "gamble_count",
        "target": 5,
        "reward_money": 300,
        "reward_xp": 75,
    },
    {
        "id": "earn_3_commands",
        "name": "Triple Threat",
        "description": "Use 3 different earning commands",
        "type": "unique_earn",
        "target": 3,
        "reward_money": 150,
        "reward_xp": 40,
    },
    {
        "id": "win_gamble_3",
        "name": "Lucky Streak",
        "description": "Win 3 gambling games in a row",
        "type": "win_streak",
        "target": 3,
        "reward_money": 500,
        "reward_xp": 100,
    },
    {
        "id": "daily_login",
        "name": "Daily Devotion",
        "description": "Claim your daily reward",
        "type": "daily",
        "target": 1,
        "reward_money": 100,
        "reward_xp": 25,
    },
    {
        "id": "buy_item",
        "name": "Shopper",
        "description": "Buy any item from the shop",
        "type": "buy",
        "target": 1,
        "reward_money": 200,
        "reward_xp": 30,
    },
    {
        "id": "earn_2000",
        "name": "Grindmaster",
        "description": "Earn a total of 2,000 Aura",
        "type": "earn",
        "target": 2000,
        "reward_money": 800,
        "reward_xp": 150,
    },
    {
        "id": "trade_share",
        "name": "Wall Street",
        "description": "Buy or sell a guild share",
        "type": "trade_share",
        "target": 1,
        "reward_money": 300,
        "reward_xp": 60,
    },
    {
        "id": "rob_someone",
        "name": "Heist Master",
        "description": "Successfully rob someone",
        "type": "rob_success",
        "target": 1,
        "reward_money": 400,
        "reward_xp": 80,
    },
    {
        "id": "gamble_10",
        "name": "High Roller",
        "description": "Play 10 gambling games",
        "type": "gamble_count",
        "target": 10,
        "reward_money": 600,
        "reward_xp": 120,
    },
]


QUEST_RARITIES = {
    "common": {
        "name": "Common",
        "color": 0x9AA1AD,
        "weight": 60,
        "money_mult": 1.0,
        "xp_mult": 1.0,
        "scroll_chance": 0.0,
    },
    "rare": {
        "name": "Rare",
        "color": 0x7EB8FF,
        "weight": 25,
        "money_mult": 2.0,
        "xp_mult": 1.6,
        "scroll_chance": 0.05,
    },
    "epic": {
        "name": "Epic",
        "color": 0xA855F7,
        "weight": 12,
        "money_mult": 4.0,
        "xp_mult": 2.5,
        "scroll_chance": 0.15,
    },
    "legendary": {
        "name": "Legendary",
        "color": 0xF59E0B,
        "weight": 3,
        "money_mult": 8.0,
        "xp_mult": 4.0,
        "scroll_chance": 0.45,
    },
}

QUEST_OBJECTIVES = {
    "earn": "Earn dallars from any earn command",
    "unique_earn": "Use distinct earn commands",
    "gamble_count": "Play gambling games",
    "gamble_win": "Win gambling games",
    "win_streak": "Win gambling games in a row",
    "rob_success": "Successfully rob someone",
    "crime_success": "Pull off crime jobs",
    "daily": "Claim daily rewards",
    "vote": "Vote on top.gg",
    "buy": "Buy items from the shop",
    "trade_share": "Buy or sell guild shares",
    "lottery_buy": "Buy lottery tickets",
    "pray_count": "Pray for someone",
    "rep_given": "Give reputation",
    "business_collect": "Collect from businesses",
    "manager_hired": "Hire managers",
    "lab_upgrade": "Upgrade your lab",
    "invest_claim": "Claim matured investments",
    "blessing_recv": "Receive blessings",
}

QUEST_TEMPLATES = [
    {
        "id": "earn_500",
        "rarity": "common",
        "type": "earn",
        "target": 500,
        "name": "Pocket Change",
        "description": "Earn **{target}** dallars from any earn command",
    },
    {
        "id": "earn_5000",
        "rarity": "common",
        "type": "earn",
        "target": 5_000,
        "name": "Side Hustle",
        "description": "Earn **{target}** dallars",
    },
    {
        "id": "earn_50k",
        "rarity": "rare",
        "type": "earn",
        "target": 50_000,
        "name": "Day Trader",
        "description": "Earn **{target}** dallars",
    },
    {
        "id": "earn_500k",
        "rarity": "epic",
        "type": "earn",
        "target": 500_000,
        "name": "Grindset",
        "description": "Earn **{target}** dallars",
    },
    {
        "id": "earn_5m",
        "rarity": "legendary",
        "type": "earn",
        "target": 5_000_000,
        "name": "Money Printer",
        "description": "Earn **{target}** dallars",
    },
    {
        "id": "unique_3",
        "rarity": "common",
        "type": "unique_earn",
        "target": 3,
        "name": "Triple Threat",
        "description": "Use **{target}** different earn commands",
    },
    {
        "id": "unique_6",
        "rarity": "rare",
        "type": "unique_earn",
        "target": 6,
        "name": "Jack of All Trades",
        "description": "Use **{target}** different earn commands",
    },
    {
        "id": "gamble_5",
        "rarity": "common",
        "type": "gamble_count",
        "target": 5,
        "name": "Casino Visit",
        "description": "Play **{target}** gambling games",
    },
    {
        "id": "gamble_25",
        "rarity": "rare",
        "type": "gamble_count",
        "target": 25,
        "name": "High Roller",
        "description": "Play **{target}** gambling games",
    },
    {
        "id": "gamble_win_5",
        "rarity": "rare",
        "type": "gamble_win",
        "target": 5,
        "name": "Hot Hand",
        "description": "Win **{target}** gambling games",
    },
    {
        "id": "win_streak_3",
        "rarity": "epic",
        "type": "win_streak",
        "target": 3,
        "name": "Lucky Streak",
        "description": "Win **{target}** gambling games in a row",
    },
    {
        "id": "win_streak_5",
        "rarity": "legendary",
        "type": "win_streak",
        "target": 5,
        "name": "Untouchable",
        "description": "Win **{target}** gambling games in a row",
    },
    {
        "id": "rob_1",
        "rarity": "rare",
        "type": "rob_success",
        "target": 1,
        "name": "Heist Master",
        "description": "Successfully rob **{target}** time",
    },
    {
        "id": "crime_3",
        "rarity": "common",
        "type": "crime_success",
        "target": 3,
        "name": "Petty Crook",
        "description": "Pull off **{target}** crime jobs",
    },
    {
        "id": "crime_10",
        "rarity": "rare",
        "type": "crime_success",
        "target": 10,
        "name": "Career Criminal",
        "description": "Pull off **{target}** crime jobs",
    },
    {
        "id": "daily_1",
        "rarity": "common",
        "type": "daily",
        "target": 1,
        "name": "Show Up",
        "description": "Claim your daily reward",
    },
    {
        "id": "vote_1",
        "rarity": "common",
        "type": "vote",
        "target": 1,
        "name": "Civic Duty",
        "description": "Vote on top.gg",
    },
    {
        "id": "buy_1",
        "rarity": "common",
        "type": "buy",
        "target": 1,
        "name": "Window Shopper",
        "description": "Buy any item from the shop",
    },
    {
        "id": "buy_5",
        "rarity": "rare",
        "type": "buy",
        "target": 5,
        "name": "Big Spender",
        "description": "Buy **{target}** items from the shop",
    },
    {
        "id": "share_1",
        "rarity": "common",
        "type": "trade_share",
        "target": 1,
        "name": "Wall Street",
        "description": "Buy or sell a guild share",
    },
    {
        "id": "lotto_1",
        "rarity": "common",
        "type": "lottery_buy",
        "target": 1,
        "name": "Tempted Fate",
        "description": "Buy a lottery ticket",
    },
    {
        "id": "lotto_10",
        "rarity": "rare",
        "type": "lottery_buy",
        "target": 10,
        "name": "Loaded Lottery",
        "description": "Buy **{target}** lottery tickets",
    },
    {
        "id": "pray_1",
        "rarity": "common",
        "type": "pray_count",
        "target": 1,
        "name": "Faithful",
        "description": "Pray for yourself or a friend",
    },
    {
        "id": "rep_1",
        "rarity": "common",
        "type": "rep_given",
        "target": 1,
        "name": "Reputation",
        "description": "Give a rep to a friend",
    },
    {
        "id": "blessing_recv_1",
        "rarity": "rare",
        "type": "blessing_recv",
        "target": 1,
        "name": "Bestowed",
        "description": "Receive a blessing from someone (or yourself)",
    },
    {
        "id": "biz_collect_3",
        "rarity": "common",
        "type": "business_collect",
        "target": 3,
        "name": "Capitalist",
        "description": "Collect from your businesses **{target}** times",
    },
    {
        "id": "manager_1",
        "rarity": "epic",
        "type": "manager_hired",
        "target": 1,
        "name": "CEO Energy",
        "description": "Hire a manager for one of your businesses",
    },
    {
        "id": "lab_up_1",
        "rarity": "rare",
        "type": "lab_upgrade",
        "target": 1,
        "name": "Mad Scientist",
        "description": "Upgrade your lab",
    },
    {
        "id": "invest_claim_1",
        "rarity": "rare",
        "type": "invest_claim",
        "target": 1,
        "name": "Cashed Out",
        "description": "Claim a matured investment",
    },
    {
        "id": "invest_claim_5",
        "rarity": "legendary",
        "type": "invest_claim",
        "target": 5,
        "name": "Portfolio Pro",
        "description": "Claim **{target}** matured investments",
    },
]

QUEST_DAILY_SLOT = "daily"
QUEST_WEEKLY_SLOT = "weekly"
QUEST_SPECIAL_SLOT = "special"
QUEST_BLESSED_SLOT = "blessed"

QUEST_SLOT_DURATIONS = {
    "daily": 24 * 3600,
    "weekly": 7 * 24 * 3600,
    "special": 24 * 3600,
    "blessed": 60 * 60,
}

QUEST_SLOT_COUNTS = {
    "daily": 10,
    "weekly": 10,
    "special": 1,
    "blessed": 1,
}


def quest_template(quest_id: str) -> Optional[dict]:
    return next((q for q in QUEST_TEMPLATES if q["id"] == quest_id), None)


def quest_reward(template: dict) -> tuple[int, int]:
    rarity = QUEST_RARITIES.get(template["rarity"], QUEST_RARITIES["common"])
    base_money = max(50, template["target"] // 4) if template["type"] == "earn" else 250
    money = int(base_money * rarity["money_mult"])
    xp = int(50 * rarity["xp_mult"])
    return money, xp


DICE_FACES = ["⚀", "⚁", "⚂", "⚃", "⚄", "⚅"]


CARD_SUITS = {"hearts": "♥️", "diamonds": "♦️", "clubs": "♣️", "spades": "♠️"}
CARD_VALUES = ["A", "2", "3", "4", "5", "6", "7", "8", "9", "10", "J", "Q", "K"]


def card_value(card: str) -> list[int]:
    val = card.split(" ")[0]
    if val in ("J", "Q", "K"):
        return [10]
    if val == "A":
        return [1, 11]
    return [int(val)]


def hand_total(hand: list[str]) -> int:
    total = 0
    aces = 0
    for c in hand:
        vals = card_value(c)
        if len(vals) == 2:
            aces += 1
            total += 11
        else:
            total += vals[0]
    while total > 21 and aces > 0:
        total -= 10
        aces -= 1
    return total


def draw_card(deck: list[str]) -> str:
    return deck.pop(random.randint(0, len(deck) - 1))


def new_deck() -> list[str]:
    return [f"{v} {s}" for v in CARD_VALUES for s in CARD_SUITS.values()]


ROULETTE_REDS = {1, 3, 5, 7, 9, 12, 14, 16, 18, 19, 21, 23, 25, 27, 30, 32, 34, 36}
ROULETTE_BLACKS = {2, 4, 6, 8, 10, 11, 13, 15, 17, 20, 22, 24, 26, 28, 29, 31, 33, 35}


def roulette_color(n: int) -> str:
    if n == 0:
        return "green"
    return "red" if n in ROULETTE_REDS else "black"


def roulette_color_emoji(n: int) -> str:
    from bot.slug.compat import EMOJIS

    c = roulette_color(n)
    return {
        "red": EMOJIS.ECONOMY.GAMBLING_ROULETTERED,
        "black": EMOJIS.ECONOMY.GAMBLING_ROULETTEBLACK,
        "green": EMOJIS.ECONOMY.GAMBLING_ROULETTEGREEN,
    }[c]


SLOT_SYMBOLS = ["🍒", "🍋", "🍊", "🍇", "💎", "7️⃣", "🍀"]
SLOT_PAYOUTS = {
    ("7️⃣", "7️⃣", "7️⃣"): 12.0,
    ("💎", "💎", "💎"): 7.0,
    ("🍀", "🍀", "🍀"): 5.0,
    ("🍇", "🍇", "🍇"): 3.5,
    ("🍊", "🍊", "🍊"): 2.5,
    ("🍋", "🍋", "🍋"): 2.0,
    ("🍒", "🍒", "🍒"): 1.5,
}


def slot_result() -> tuple[list[str], float]:
    reels = [random.choice(SLOT_SYMBOLS) for _ in range(3)]
    combo = tuple(reels)
    multi = SLOT_PAYOUTS.get(combo, 0.0)
    if multi == 0.0:
        if reels[0] == reels[1] or reels[1] == reels[2] or reels[0] == reels[2]:
            multi = 1.5
    return reels, multi


SCRATCH_SYMBOLS = [
    ("🔴", 0),
    ("🛡️", 1),
    ("💎", 2),
    ("🟢", 3),
    ("🏆", 5),
    ("👑", 10),
]


def generate_scratch_grid() -> list[list[tuple[str, int]]]:
    grid = []
    for _ in range(3):
        row = []
        for _ in range(4):
            symbol = random.choices(SCRATCH_SYMBOLS, weights=[40, 25, 15, 10, 7, 3], k=1)[0]
            row.append(symbol)
        grid.append(row)
    return grid


def xp_for_level(level: int) -> int:
    return int(100 * (level**1.5))


def level_from_xp(xp: int) -> int:
    level = 0
    while xp >= xp_for_level(level + 1):
        level += 1
    return level


def calculate_level_progress(xp: int) -> tuple[int, int, int]:
    level = level_from_xp(xp)
    prev_threshold = xp_for_level(level)
    next_threshold = xp_for_level(level + 1)
    needed = next_threshold - prev_threshold
    current_progress = xp - prev_threshold
    return level, current_progress, needed


def make_progress_bar(percent: float, length: int = 10) -> str:
    from bot.slug.compat import EMOJIS

    p = EMOJIS.PROGRESS
    percent = float(max(0.0, min(1.0, percent)))
    filled_count = int(percent * length)
    empty_count = length - filled_count
    try:
        bar = p.one
        bar += p.two * filled_count
        bar += p.three * empty_count
        bar += p.four
    except (AttributeError, TypeError):
        bar = "[" + "=" * filled_count + "-" * empty_count + "]"
    return bar


SHARE_DEMAND_CAP = 0.75
SHARE_DEMAND_DOWN_CAP = 0.40
SHARE_DEMAND_SCALE = 3000.0
SHARE_SIZE_CAP = 0.50
SHARE_SIZE_SCALE = 2000.0
SHARE_BUY_PREMIUM = 1.02
SHARE_SELL_DISCOUNT = 0.95
SHARE_PER_USER_CAP = 200
SHARE_PER_USER_GLOBAL_CAP = 25_000
SHARE_PER_TRADE_CAP = 1_000
SHARE_BUY_COOLDOWN_S = 300
SHARE_SELL_TAX = 0.20


def calculate_share_price(
    base_price: float,
    total_bought: int,
    total_sold: int,
    member_count: int,
) -> float:
    import math

    net = total_bought - total_sold
    if net >= 0:
        demand_factor = 1.0 + SHARE_DEMAND_CAP * math.tanh(net / SHARE_DEMAND_SCALE)
    else:
        demand_factor = 1.0 - SHARE_DEMAND_DOWN_CAP * math.tanh(-net / SHARE_DEMAND_SCALE)
    size_bonus = 1.0 + min(member_count / SHARE_SIZE_SCALE, SHARE_SIZE_CAP)
    return max(base_price * demand_factor * size_bonus, 1.0)


def buy_share_price(
    base_price: float,
    total_bought: int,
    total_sold: int,
    member_count: int,
) -> float:
    return (
        calculate_share_price(base_price, total_bought, total_sold, member_count)
        * SHARE_BUY_PREMIUM
    )


def sell_share_price(
    base_price: float,
    total_bought: int,
    total_sold: int,
    member_count: int,
) -> float:
    return (
        calculate_share_price(base_price, total_bought, total_sold, member_count)
        * SHARE_SELL_DISCOUNT
    )


def share_dividend(shares_owned: int, share_price: float) -> int:
    return int(shares_owned * share_price * 0.001)


LUCK_DEAD_ZONE = 4.0
LUCK_MAX = 30.0
LUCK_DAMPEN_MAX = 0.55
LUCK_BOOST_MAX = 0.25
LUCK_DECAY_HALFLIFE_S = 6 * 3600


async def get_luck(redis, user_id: int) -> float:
    raw = await redis.get(f"eco:luck:{user_id}")
    ts_raw = await redis.get(f"eco:luck_ts:{user_id}")
    if not raw:
        return 0.0
    luck = float(raw)
    if ts_raw:
        elapsed = max(0.0, time.time() - float(ts_raw))
        decay = 0.5 ** (elapsed / LUCK_DECAY_HALFLIFE_S)
        luck *= decay
    return luck


async def adjust_luck(redis, user_id: int, delta: float) -> float:
    luck = await get_luck(redis, user_id)
    new_luck = max(-LUCK_MAX, min(LUCK_MAX, luck + delta))
    await redis.set(f"eco:luck:{user_id}", new_luck, ex=86400 * 7)
    await redis.set(f"eco:luck_ts:{user_id}", time.time(), ex=86400 * 7)
    return new_luck


def luck_payout_multiplier(luck: float) -> float:
    return 1.0


GAMBLING_LOSS_MIN = 0.67
GAMBLING_LOSS_MAX = 0.84


async def gambling_loss_amount(
    db,
    user_id: int,
    bet: int,
) -> tuple[int, int]:
    loss_pct = random.uniform(GAMBLING_LOSS_MIN, GAMBLING_LOSS_MAX)
    lost = int(bet * loss_pct)
    refund = bet - lost
    if refund > 0:
        await add_currency(db, user_id, refund)
    await reset_quest_progress(db, user_id, "win_streak")
    return lost, refund


async def gambling_payout(
    db,
    redis,
    user_id: int,
    bet: int,
    gross_payout: int,
) -> tuple[int, float]:
    """Awards a gambling payout adjusted by the user's recent luck.

    `gross_payout` is the win amount before adjustment (0 if loss).
    Returns (actual_payout_credited, multiplier_applied).
    Updates the user's luck balance: profitable resolutions push luck +,
    losses push luck -.
    """
    luck = await get_luck(redis, user_id)
    if gross_payout > bet:
        mult = luck_payout_multiplier(luck)
        actual = max(0, int(gross_payout * mult))
        await add_currency(db, user_id, actual)
        net = actual - bet
        if net > 0:
            await adjust_luck(redis, user_id, +1.0 + min(net / max(bet, 1), 3.0))
            await update_quest_progress(db, user_id, "earn", net)
        await update_quest_progress(db, user_id, "gamble_win")
        await update_quest_progress(db, user_id, "win_streak")
        return actual, mult
    if gross_payout > 0:
        await add_currency(db, user_id, gross_payout)
        await reset_quest_progress(db, user_id, "win_streak")
        return gross_payout, 1.0
    await adjust_luck(redis, user_id, -0.6)
    await reset_quest_progress(db, user_id, "win_streak")
    return 0, 1.0


async def ensure_account(db, user_id: int) -> dict:
    row = await db.fetchrow(
        "SELECT * FROM economy.users WHERE user_id = $1",
        user_id,
    )
    if not row:
        await db.execute(
            "INSERT INTO economy.users (user_id) VALUES ($1) ON CONFLICT DO NOTHING",
            user_id,
        )
        row = await db.fetchrow(
            "SELECT * FROM economy.users WHERE user_id = $1",
            user_id,
        )
    return dict(row)


async def account_exists(db, user_id: int) -> bool:
    row = await db.fetchrow(
        "SELECT user_id FROM economy.users WHERE user_id = $1",
        user_id,
    )
    return row is not None


async def get_balance(db, user_id: int) -> dict:
    acc = await ensure_account(db, user_id)
    return {
        "wallet": acc["wallet"],
        "bank": acc["bank"],
        "bank_max": acc["bank_max"],
        "xp": acc["xp"],
        "level": level_from_xp(acc["xp"]),
    }


async def add_currency(db, user_id: int, amount: int, to_wallet: bool = True):
    if amount <= 0:
        return
    await ensure_account(db, user_id)
    col = "wallet" if to_wallet else "bank"
    await db.execute(
        f"UPDATE economy.users SET {col} = {col} + $1 WHERE user_id = $2",
        amount,
        user_id,
    )


async def remove_currency(db, user_id: int, amount: int, from_wallet: bool = True) -> bool:
    if amount <= 0:
        return False
    source = "wallet" if from_wallet else "bank"
    res = await db.execute(
        f"UPDATE economy.users SET {source} = {source} - $1 WHERE user_id = $2 AND {source} >= $1",
        amount,
        user_id,
    )
    return res != "UPDATE 0"


async def transfer(conn, src: int, dst: int, amount: int, received: int | None = None) -> bool:
    """Move `amount` from src's wallet to dst's (dst gets `received` if given, e.g. after a
    fee), inside the caller's transaction.
    Both rows are locked lowest id first, so A paying B while B pays A can't deadlock
    (Postgres would cancel one of them). False, with nothing changed, if src is short."""
    await ensure_account(conn, dst)
    await conn.execute(
        "SELECT 1 FROM economy.users WHERE user_id = ANY($1::bigint[]) ORDER BY user_id FOR UPDATE",
        [src, dst],
    )
    if not await remove_currency(conn, src, amount):
        return False
    await add_currency(conn, dst, amount if received is None else received)
    return True


async def add_xp(db, user_id: int, amount: int) -> tuple[int, int, bool]:
    # One relative update (slug read xp, then wrote xp = old + n, losing XP when two
    # rewards landed at once).
    await ensure_account(db, user_id)
    new_xp = await db.fetchval(
        "UPDATE economy.users SET xp = xp + $1 WHERE user_id = $2 RETURNING xp",
        amount,
        user_id,
    )
    new_level = level_from_xp(new_xp)
    return new_level, new_xp, new_level > level_from_xp(new_xp - amount)


async def check_cooldown(db, user_id: int, command: str) -> Optional[int]:
    row = await db.fetchrow(
        "SELECT used_at FROM economy.cooldowns WHERE user_id = $1 AND command = $2",
        user_id,
        command,
    )
    if not row:
        return None
    cd = COOLDOWNS.get(command, 0)
    elapsed = time.time() - row["used_at"]
    if elapsed < cd:
        return int(cd - elapsed)
    return None


async def get_cooldown(db, user_id: int, command: str) -> float:
    val = await db.fetchval(
        "SELECT used_at FROM economy.cooldowns WHERE user_id = $1 AND command = $2",
        user_id,
        command,
    )
    return val if val else 0.0


async def claim_cooldown(db, user_id: int, command: str) -> Optional[int]:
    """Start `command`'s cooldown if it has run out, in one statement. Returns None when
    claimed (go ahead), or the seconds left. Two claims at once can't both succeed."""
    now = time.time()
    claimed = await db.fetchval(
        """INSERT INTO economy.cooldowns (user_id, command, used_at) VALUES ($1, $2, $3)
           ON CONFLICT (user_id, command) DO UPDATE SET used_at = EXCLUDED.used_at
           WHERE economy.cooldowns.used_at <= EXCLUDED.used_at - $4
           RETURNING used_at""",
        user_id,
        command,
        now,
        float(COOLDOWNS.get(command, 0)),
    )
    if claimed is not None:
        return None
    used = await db.fetchval(
        "SELECT used_at FROM economy.cooldowns WHERE user_id = $1 AND command = $2",
        user_id,
        command,
    )
    return max(1, int(COOLDOWNS.get(command, 0) - (now - used)))


async def set_cooldown(db, user_id: int, command: str):
    await db.execute(
        """INSERT INTO economy.cooldowns (user_id, command, used_at)
        VALUES ($1, $2, $3)
        ON CONFLICT (user_id, command) DO UPDATE SET used_at = EXCLUDED.used_at""",
        user_id,
        command,
        time.time(),
    )


async def reset_all_cooldowns(db, user_id: int):
    await db.execute(
        "DELETE FROM economy.cooldowns WHERE user_id = $1",
        user_id,
    )


async def get_inventory(db, user_id: int) -> list[dict]:
    rows = await db.fetch(
        "SELECT * FROM economy.inventory WHERE user_id = $1",
        user_id,
    )
    return [dict(r) for r in rows]


async def add_to_inventory(db, user_id: int, item_id: str, quantity: int = 1):
    await db.execute(
        """INSERT INTO economy.inventory (user_id, item_id, quantity)
        VALUES ($1, $2, $3)
        ON CONFLICT (user_id, item_id) DO UPDATE
        SET quantity = economy.inventory.quantity + EXCLUDED.quantity""",
        user_id,
        item_id,
        quantity,
    )


async def remove_from_inventory(db, user_id: int, item_id: str, quantity: int = 1) -> bool:
    # One conditional update, so an item can't be sold or used twice by two commands at
    # once (slug read the quantity, then wrote quantity = old - n).
    left = await db.fetchval(
        """UPDATE economy.inventory SET quantity = quantity - $3
           WHERE user_id = $1 AND item_id = $2 AND quantity >= $3
           RETURNING quantity""",
        user_id,
        item_id,
        quantity,
    )
    if left is None:
        return False
    if left <= 0:
        await db.execute(
            "DELETE FROM economy.inventory WHERE user_id = $1 AND item_id = $2 AND quantity <= 0",
            user_id,
            item_id,
        )
    return True


async def has_active_boost(db, user_id: int, boost_type: str) -> Optional[dict]:
    row = await db.fetchrow(
        """SELECT * FROM economy.active_boosts
        WHERE user_id = $1 AND boost_type = $2 AND expires_at > NOW()
        ORDER BY expires_at DESC LIMIT 1""",
        user_id,
        boost_type,
    )
    return dict(row) if row else None


async def get_earning_multiplier(
    db,
    user_id: int,
    command: str = None,
    *,
    member=None,
    guild_id: int = None,
) -> float:
    multi = 1.0

    boost = await has_active_boost(db, user_id, "earn_multi")
    if boost:
        multi *= boost["boost_value"]

    inv = await get_inventory(db, user_id)
    for item in inv:
        item_data = SHOP_ITEMS.get(item["item_id"])
        if not item_data:
            continue
        if command and item_data.get("applies_to") == command:
            multi *= item_data.get("multiplier", 1.0)
        if "passive_boost" in item_data:
            multi += item_data["passive_boost"]

    blessing = await get_active_blessing(db, user_id)
    if blessing:
        multi *= 1.0 + float(blessing["multiplier"])

    if member is not None and guild_id is not None:
        gs = await get_guild_settings(db, guild_id)
        if gs and gs.get("booster_role"):
            role_ids = {r.id for r in getattr(member, "roles", [])}
            if gs["booster_role"] in role_ids:
                multi *= min(1.5, float(gs.get("booster_multi", 1.25)))

    try:
        company_row = await db.fetchrow(
            """
            SELECT c.stage
            FROM economy.companies c
            JOIN economy.company_members m ON m.company_id = c.id
            WHERE m.user_id = $1
            """,
            user_id,
        )
        if company_row:
            stage = int(company_row["stage"])
            stage_table = {1: 0.01, 2: 0.02, 3: 0.04, 4: 0.08, 5: 0.12}
            bonus = stage_table.get(stage, 0.0)
            if bonus > 0:
                multi *= 1.0 + bonus
    except Exception:
        pass

    return multi


async def get_gamble_multiplier(db, user_id: int) -> float:
    multi = 1.0
    boost = await has_active_boost(db, user_id, "gamble_multi")
    if boost:
        multi *= boost["boost_value"]
    blessing = await get_active_blessing(db, user_id)
    if blessing:
        multi *= 1.0 + float(blessing["multiplier"])
    return multi


async def update_quest_progress(db, user_id: int, quest_type: str, amount: int = 1):
    active_quests = await db.fetch(
        """SELECT * FROM economy.user_quests
        WHERE user_id = $1 AND completed = FALSE""",
        user_id,
    )
    for quest_row in active_quests:
        quest_data = next(
            (q for q in QUEST_POOL if q["id"] == quest_row["quest_id"]),
            None,
        )
        if quest_data and quest_data["type"] == quest_type:
            new_progress = quest_row["progress"] + amount
            completed = new_progress >= quest_data["target"]
            await db.execute(
                """UPDATE economy.user_quests
                SET progress = $3, completed = $4
                WHERE user_id = $1 AND quest_id = $2""",
                user_id,
                quest_row["quest_id"],
                new_progress,
                completed,
            )

    try:
        await progress_quest_slot(db, user_id, quest_type, amount)
    except Exception:
        pass

    try:
        await update_server_quest_progress(db, user_id, quest_type, amount)
    except Exception:
        pass

    try:
        await update_coop_quest_progress(db, user_id, quest_type, amount)
    except Exception:
        pass


async def reset_quest_progress(db, user_id: int, quest_type: str):
    active_quests = await db.fetch(
        """SELECT * FROM economy.user_quests WHERE user_id = $1 AND completed = FALSE""",
        user_id,
    )
    for quest_row in active_quests:
        quest_data = next((q for q in QUEST_POOL if q["id"] == quest_row["quest_id"]), None)
        if quest_data and quest_data["type"] == quest_type:
            await db.execute(
                """UPDATE economy.user_quests SET progress = 0 WHERE user_id = $1 AND quest_id = $2""",
                user_id,
                quest_row["quest_id"],
            )

    try:
        candidates = await db.fetch(
            """
            SELECT s.*
            FROM economy.user_quest_slots s
            WHERE s.user_id = $1 AND NOT s.completed AND s.expires_at > NOW()
            """,
            user_id,
        )
        for row in candidates:
            tpl = quest_template(row["quest_id"])
            if tpl and tpl["type"] == quest_type:
                await db.execute(
                    """
                    UPDATE economy.user_quest_slots
                    SET progress = 0
                    WHERE user_id = $1 AND slot = $2 AND quest_id = $3
                    """,
                    user_id,
                    row["slot"],
                    row["quest_id"],
                )
    except Exception:
        pass


PRAY_COOLDOWN = 24 * 3600
PRAY_DEFAULT_DURATION = 3600
REP_COOLDOWN = 24 * 3600

GUILD_SETTINGS_DEFAULTS = {
    "economy_channel": None,
    "booster_role": None,
    "booster_multi": 1.25,
    "pray_buff_pct": 0.05,
    "pray_buff_cap": 0.35,
    "pray_self_factor": 0.5,
    "pray_duration": 3600,
    "rep_xp": 50,
    "rep_cash": 250,
    "enabled": True,
}


async def get_guild_settings(db, guild_id: int) -> dict:
    if guild_id is None:
        return dict(GUILD_SETTINGS_DEFAULTS)
    row = await db.fetchrow(
        "SELECT * FROM economy.guild_settings WHERE guild_id = $1",
        guild_id,
    )
    if not row:
        return dict(GUILD_SETTINGS_DEFAULTS)
    out = dict(GUILD_SETTINGS_DEFAULTS)
    for k, v in dict(row).items():
        if k in out:
            out[k] = v
    return out


async def upsert_guild_settings(db, guild_id: int, **fields) -> dict:
    if not fields:
        return await get_guild_settings(db, guild_id)
    cols = list(fields.keys())
    placeholders = [f"${i + 2}" for i in range(len(cols))]
    set_clause = ", ".join(f"{c} = EXCLUDED.{c}" for c in cols)
    values = [guild_id] + [fields[c] for c in cols]
    sql = (
        f"INSERT INTO economy.guild_settings (guild_id, {', '.join(cols)}, updated_at) "
        f"VALUES ($1, {', '.join(placeholders)}, NOW()) "
        f"ON CONFLICT (guild_id) DO UPDATE SET {set_clause}, updated_at = NOW()"
    )
    await db.execute(sql, *values)
    return await get_guild_settings(db, guild_id)


async def get_active_blessing(db, user_id: int) -> Optional[dict]:
    row = await db.fetchrow(
        "SELECT * FROM economy.blessings WHERE user_id = $1 AND expires_at > NOW()",
        user_id,
    )
    return dict(row) if row else None


async def get_pray_streak(db, user_id: int) -> dict:
    row = await db.fetchrow(
        "SELECT streak, last_pray FROM economy.pray_streaks WHERE user_id = $1",
        user_id,
    )
    if not row:
        return {"streak": 0, "last_pray": None}
    return dict(row)


async def bump_pray_streak(db, giver_id: int) -> int:
    cur = await get_pray_streak(db, giver_id)
    last = cur.get("last_pray")
    streak = cur.get("streak", 0) or 0
    now = datetime.now(timezone.utc)
    if last is None:
        streak = 1
    else:
        if last.tzinfo is None:
            last = last.replace(tzinfo=timezone.utc)
        delta = (now - last).total_seconds()
        if delta < PRAY_COOLDOWN:
            return streak
        if delta < PRAY_COOLDOWN * 2:
            streak += 1
        else:
            streak = 1
    await db.execute(
        """
        INSERT INTO economy.pray_streaks (user_id, streak, last_pray)
        VALUES ($1, $2, NOW())
        ON CONFLICT (user_id) DO UPDATE
            SET streak = EXCLUDED.streak, last_pray = NOW()
        """,
        giver_id,
        streak,
    )
    return streak


async def grant_blessing(
    db,
    *,
    user_id: int,
    granted_by: int,
    multiplier: float,
    duration_seconds: int,
) -> None:
    await db.execute(
        """
        INSERT INTO economy.blessings (user_id, expires_at, multiplier, granted_by)
        VALUES ($1, NOW() + ($2 || ' seconds')::INTERVAL, $3, $4)
        ON CONFLICT (user_id) DO UPDATE
            SET expires_at = EXCLUDED.expires_at,
                multiplier = EXCLUDED.multiplier,
                granted_by = EXCLUDED.granted_by
        """,
        user_id,
        str(duration_seconds),
        multiplier,
        granted_by,
    )


async def last_rep_given_at(db, giver_id: int) -> Optional[datetime]:
    return await db.fetchval(
        "SELECT given_at FROM economy.reps WHERE giver_id = $1 ORDER BY given_at DESC LIMIT 1",
        giver_id,
    )


async def record_rep(db, giver_id: int, receiver_id: int) -> None:
    await db.execute(
        "INSERT INTO economy.reps (giver_id, receiver_id) VALUES ($1, $2)",
        giver_id,
        receiver_id,
    )


async def get_rep_count(db, user_id: int) -> int:
    return int(
        await db.fetchval(
            "SELECT COUNT(*) FROM economy.reps WHERE receiver_id = $1",
            user_id,
        )
        or 0
    )


BUSINESS_MAX_TIER = 5
BUSINESS_TIER_COST_FACTOR = 1.5
BUSINESS_TIER_EARN_FACTOR = 1.0

BUSINESS_SYNERGIES = [
    {
        "name": "Sweet Combo",
        "businesses": {"bakery", "coffee_shop"},
        "bonus": 0.10,
    },
    {
        "name": "Hospitality Empire",
        "businesses": {"hotel", "restaurant"},
        "bonus": 0.12,
    },
    {
        "name": "Entertainment Hub",
        "businesses": {"cinema", "theme_park"},
        "bonus": 0.15,
    },
    {
        "name": "Tech Stack",
        "businesses": {"tech_startup", "space_station"},
        "bonus": 0.20,
    },
    {
        "name": "Luxury Life",
        "businesses": {"yacht_club", "private_jet_dealer", "hotel"},
        "bonus": 0.25,
    },
]


def compute_synergy_bonus(owned: set) -> float:
    bonus = 0.0
    for syn in BUSINESS_SYNERGIES:
        if syn["businesses"].issubset(owned):
            bonus += syn["bonus"]
    return bonus


def matched_synergies(owned: set) -> list:
    return [syn for syn in BUSINESS_SYNERGIES if syn["businesses"].issubset(owned)]


BUSINESS_EVENT_POOL = [
    {
        "type": "boom",
        "multi": 2.0,
        "duration": 0,
        "message": "🎉 Boom! Doubled this collect.",
    },
    {
        "type": "viral",
        "multi": 1.5,
        "duration": 6 * 3600,
        "message": "⚡ Going viral — +50% earnings for 6h.",
    },
    {
        "type": "inspection",
        "multi": 0.75,
        "duration": 0,
        "message": "🚨 Health inspection — only 75% earnings.",
    },
    {
        "type": "audit",
        "multi": 0.5,
        "duration": 0,
        "message": "📋 Surprise audit — half earnings.",
    },
    {
        "type": "tax_break",
        "multi": 1.25,
        "duration": 12 * 3600,
        "message": "💸 Tax break — +25% for 12h.",
    },
]
BUSINESS_EVENT_CHANCE = 0.06


async def maybe_roll_business_event(db, user_id: int, business_id: str) -> Optional[dict]:
    if random.random() >= BUSINESS_EVENT_CHANCE:
        return None
    evt = random.choice(BUSINESS_EVENT_POOL)
    duration = max(1, int(evt["duration"]))
    await db.execute(
        """
        INSERT INTO economy.business_events
            (user_id, business_id, event_type, multiplier, message, expires_at)
        VALUES ($1, $2, $3, $4, $5, NOW() + ($6 || ' seconds')::INTERVAL)
        """,
        user_id,
        business_id,
        evt["type"],
        evt["multi"],
        evt["message"],
        str(duration),
    )
    return evt


async def consume_business_event(db, user_id: int, business_id: str) -> tuple[float, list]:
    rows = await db.fetch(
        """
        SELECT id, multiplier, message,
               EXTRACT(EPOCH FROM (expires_at - created_at)) AS duration_s
        FROM economy.business_events
        WHERE user_id = $1
          AND business_id = $2
          AND NOT consumed
          AND expires_at > NOW()
        """,
        user_id,
        business_id,
    )
    if not rows:
        return 1.0, []
    multi = 1.0
    messages = []
    for r in rows:
        multi *= float(r["multiplier"])
        if float(r["duration_s"]) <= 60:
            await db.execute(
                "UPDATE economy.business_events SET consumed = TRUE WHERE id = $1",
                r["id"],
            )
            if r["message"]:
                messages.append(r["message"])
    return multi, messages


async def get_business_tier(db, user_id: int, business_id: str) -> int:
    val = await db.fetchval(
        "SELECT tier FROM economy.business_tiers WHERE user_id = $1 AND business_id = $2",
        user_id,
        business_id,
    )
    return int(val) if val is not None else 1


async def get_all_business_tiers(db, user_id: int) -> dict:
    rows = await db.fetch(
        "SELECT business_id, tier FROM economy.business_tiers WHERE user_id = $1",
        user_id,
    )
    return {r["business_id"]: int(r["tier"]) for r in rows}


def business_tier_cost(business_id: str, current_tier: int) -> int:
    base = BUSINESSES[business_id]["cost"]
    return int(base * (BUSINESS_TIER_COST_FACTOR**current_tier))


def business_tier_earnings(business_id: str, tier: int) -> int:
    base = BUSINESSES[business_id]["earnings"]
    return int(base * (1.0 + BUSINESS_TIER_EARN_FACTOR * (tier - 1)))


async def upgrade_business_tier(db, user_id: int, business_id: str) -> int:
    cur = await get_business_tier(db, user_id, business_id)
    if cur >= BUSINESS_MAX_TIER:
        return cur
    new = cur + 1
    await db.execute(
        """
        INSERT INTO economy.business_tiers (user_id, business_id, tier)
        VALUES ($1, $2, $3)
        ON CONFLICT (user_id, business_id) DO UPDATE SET tier = EXCLUDED.tier
        """,
        user_id,
        business_id,
        new,
    )
    return new


async def get_business_managers(db, owner_id: int, business_id: str) -> list:
    rows = await db.fetch(
        """
        SELECT manager_id, commission_pct, hired_at
        FROM economy.business_managers
        WHERE owner_id = $1 AND business_id = $2
        """,
        owner_id,
        business_id,
    )
    return [dict(r) for r in rows]


async def get_managed_businesses(db, manager_id: int) -> list:
    rows = await db.fetch(
        """
        SELECT owner_id, business_id, commission_pct, hired_at
        FROM economy.business_managers
        WHERE manager_id = $1
        """,
        manager_id,
    )
    return [dict(r) for r in rows]


async def hire_business_manager(
    db,
    *,
    owner_id: int,
    business_id: str,
    manager_id: int,
    commission: int,
) -> None:
    await db.execute(
        """
        INSERT INTO economy.business_managers
            (owner_id, business_id, manager_id, commission_pct)
        VALUES ($1, $2, $3, $4)
        ON CONFLICT (owner_id, business_id, manager_id) DO UPDATE
            SET commission_pct = EXCLUDED.commission_pct
        """,
        owner_id,
        business_id,
        manager_id,
        commission,
    )


async def fire_business_manager(
    db,
    owner_id: int,
    business_id: str,
    manager_id: int,
) -> bool:
    result = await db.execute(
        """
        DELETE FROM economy.business_managers
        WHERE owner_id = $1 AND business_id = $2 AND manager_id = $3
        """,
        owner_id,
        business_id,
        manager_id,
    )
    return result.endswith(" 0") is False


INVESTMENT_RISK_TIERS = {
    "low": {
        "name": "Low Risk",
        "fail_chance": 0.0,
        "fail_payout": 1.0,
        "earnings_mod": 0.85,
    },
    "medium": {
        "name": "Medium Risk",
        "fail_chance": 0.10,
        "fail_payout": 0.50,
        "earnings_mod": 1.0,
    },
    "high": {
        "name": "High Risk",
        "fail_chance": 0.30,
        "fail_payout": 0.20,
        "earnings_mod": 1.4,
    },
}

EARLY_WITHDRAW_PENALTY = 0.20
COMPOUND_BONUS_WINDOW = 5 * 60
COMPOUND_BONUS_PCT = 0.10
HOT_PICK_BONUS = 0.25


async def get_hot_pick(db) -> Optional[str]:
    row = await db.fetchrow(
        "SELECT investment_key, rotated_at FROM economy.hot_pick WHERE id = 1",
    )
    if not row:
        return None
    rotated = row["rotated_at"]
    if rotated is None:
        return None
    if rotated.tzinfo is None:
        rotated = rotated.replace(tzinfo=timezone.utc)
    age = (datetime.now(timezone.utc) - rotated).total_seconds()
    if age >= 86400 or row["investment_key"] is None:
        keys = list(INVESTMENT_OPPORTUNITIES.keys())
        new_key = random.choice(keys) if keys else None
        await db.execute(
            "UPDATE economy.hot_pick SET investment_key = $1, rotated_at = NOW() WHERE id = 1",
            new_key,
        )
        return new_key
    return row["investment_key"]


async def force_rotate_hot_pick(db) -> Optional[str]:
    keys = list(INVESTMENT_OPPORTUNITIES.keys())
    new_key = random.choice(keys) if keys else None
    await db.execute(
        "UPDATE economy.hot_pick SET investment_key = $1, rotated_at = NOW() WHERE id = 1",
        new_key,
    )
    return new_key


TITLE_DEFINITIONS = [
    {"key": "tycoon", "name": "Tycoon", "emoji": "💰", "rule": "net_worth_1b"},
    {"key": "mogul", "name": "Business Mogul", "emoji": "🏢", "rule": "all_businesses"},
    {"key": "scientist", "name": "Mad Scientist", "emoji": "🔬", "rule": "lab_max"},
    {"key": "climber", "name": "Climber", "emoji": "🏔️", "rule": "level_50"},
    {"key": "veteran", "name": "Veteran", "emoji": "🎖️", "rule": "level_100"},
    {"key": "philanthropist", "name": "Philanthropist", "emoji": "💝", "rule": "rep_count_50"},
    {"key": "blessed", "name": "Blessed", "emoji": "✨", "rule": "pray_streak_7"},
]


def evaluate_titles(
    *,
    level: int,
    net_worth: int,
    owned_business_count: int,
    lab_level: int,
    rep_count: int,
    pray_streak: int,
) -> list:
    earned = []
    if net_worth >= 1_000_000_000:
        earned.append("tycoon")
    if owned_business_count >= len(BUSINESSES):
        earned.append("mogul")
    if lab_level >= 20:
        earned.append("scientist")
    if level >= 50:
        earned.append("climber")
    if level >= 100:
        earned.append("veteran")
    if rep_count >= 50:
        earned.append("philanthropist")
    if pray_streak >= 7:
        earned.append("blessed")
    return earned


async def list_quest_slots(
    db,
    user_id: int,
    slot: Optional[str] = None,
) -> list:
    if slot:
        rows = await db.fetch(
            """
            SELECT * FROM economy.user_quest_slots
            WHERE user_id = $1 AND slot = $2
            ORDER BY rolled_at
            """,
            user_id,
            slot,
        )
    else:
        rows = await db.fetch(
            """
            SELECT * FROM economy.user_quest_slots
            WHERE user_id = $1
            ORDER BY slot, rolled_at
            """,
            user_id,
        )
    return [dict(r) for r in rows]


def _weighted_pick(
    candidates: list,
) -> Optional[dict]:
    if not candidates:
        return None
    weights = [
        QUEST_RARITIES.get(c["rarity"], QUEST_RARITIES["common"])["weight"] for c in candidates
    ]
    if sum(weights) <= 0:
        return random.choice(candidates)
    return random.choices(candidates, weights=weights, k=1)[0]


async def ensure_quest_slot(
    db,
    user_id: int,
    slot: str,
    *,
    pool: Optional[list] = None,
    desired_count: Optional[int] = None,
) -> list:
    duration = QUEST_SLOT_DURATIONS.get(slot, 24 * 3600)
    count = desired_count if desired_count is not None else QUEST_SLOT_COUNTS.get(slot, 1)

    await db.execute(
        """
        DELETE FROM economy.user_quest_slots
        WHERE user_id = $1 AND slot = $2
          AND expires_at <= NOW()
          AND (claimed_at IS NOT NULL OR completed = FALSE)
        """,
        user_id,
        slot,
    )

    existing = await db.fetch(
        "SELECT quest_id FROM economy.user_quest_slots WHERE user_id = $1 AND slot = $2",
        user_id,
        slot,
    )
    existing_ids = {r["quest_id"] for r in existing}

    needed = max(0, count - len(existing_ids))
    if needed == 0:
        return await list_quest_slots(db, user_id, slot)

    candidates = [
        q
        for q in (pool or QUEST_TEMPLATES)
        if q["id"] not in existing_ids
        and (
            pool is not None
            or (
                (slot == QUEST_SPECIAL_SLOT and q.get("rarity") == "legendary")
                or (slot == QUEST_WEEKLY_SLOT and q.get("rarity") == "epic")
                or (
                    slot == QUEST_DAILY_SLOT
                    and q.get("rarity", "common") not in ("legendary", "epic")
                )
            )
        )
    ]
    rolled: set = set()
    for _ in range(needed):
        pick = _weighted_pick([c for c in candidates if c["id"] not in rolled])
        if pick is None:
            break
        rolled.add(pick["id"])
        await db.execute(
            """
            INSERT INTO economy.user_quest_slots
                (user_id, slot, quest_id, rolled_at, expires_at)
            VALUES ($1, $2, $3, NOW(), NOW() + ($4 || ' seconds')::INTERVAL)
            ON CONFLICT (user_id, slot, quest_id) DO NOTHING
            """,
            user_id,
            slot,
            pick["id"],
            str(duration),
        )

    return await list_quest_slots(db, user_id, slot)


async def progress_quest_slot(
    db,
    user_id: int,
    objective_type: str,
    amount: int = 1,
) -> list:
    candidates = await db.fetch(
        """
        SELECT s.*
        FROM economy.user_quest_slots s
        WHERE s.user_id = $1
          AND NOT s.completed
          AND s.expires_at > NOW()
        """,
        user_id,
    )
    completed_ids: list = []
    for row in candidates:
        tpl = quest_template(row["quest_id"])
        if not tpl or tpl["type"] != objective_type:
            continue
        new_progress = int(row["progress"]) + amount
        target = int(tpl["target"])
        is_done = new_progress >= target
        await db.execute(
            """
            UPDATE economy.user_quest_slots
            SET progress = $4, completed = $5
            WHERE user_id = $1 AND slot = $2 AND quest_id = $3
            """,
            user_id,
            row["slot"],
            row["quest_id"],
            min(new_progress, target),
            is_done,
        )
        if is_done:
            completed_ids.append((row["slot"], row["quest_id"]))
    return completed_ids


async def claim_quest_slot(
    db,
    user_id: int,
    slot: str,
    quest_id: str,
) -> Optional[dict]:
    row = await db.fetchrow(
        """
        SELECT * FROM economy.user_quest_slots
        WHERE user_id = $1 AND slot = $2 AND quest_id = $3
        """,
        user_id,
        slot,
        quest_id,
    )
    if not row or not row["completed"] or row["claimed_at"] is not None:
        return None
    tpl = quest_template(quest_id)
    if not tpl:
        return None
    money, xp = quest_reward(tpl)
    rarity = QUEST_RARITIES.get(tpl["rarity"], QUEST_RARITIES["common"])
    scroll_drop = random.random() < float(rarity["scroll_chance"])
    await db.execute(
        """
        DELETE FROM economy.user_quest_slots
        WHERE user_id = $1 AND slot = $2 AND quest_id = $3
        """,
        user_id,
        slot,
        quest_id,
    )
    await add_currency(db, user_id, money)
    if xp > 0:
        await add_xp(db, user_id, xp)
    await db.execute(
        """
        INSERT INTO economy.transactions (user_id, type, amount, currency, description)
        VALUES ($1, 'quest', $2, 'aura', $3)
        """,
        user_id,
        money,
        f"quest claim: {tpl['name']} ({slot})",
    )
    if scroll_drop:
        await add_to_inventory(db, user_id, "quest_scroll", 1)
    return {
        "money": money,
        "xp": xp,
        "rarity": tpl["rarity"],
        "scroll_drop": scroll_drop,
        "template": tpl,
    }


async def abandon_quest_slot(
    db,
    user_id: int,
    slot: str,
    quest_id: str,
) -> bool:
    result = await db.execute(
        """
        DELETE FROM economy.user_quest_slots
        WHERE user_id = $1 AND slot = $2 AND quest_id = $3 AND claimed_at IS NULL
        """,
        user_id,
        slot,
        quest_id,
    )
    return not result.endswith(" 0")


async def bump_quest_streak(
    db,
    user_id: int,
) -> dict:
    row = await db.fetchrow(
        "SELECT * FROM economy.quest_streaks WHERE user_id = $1",
        user_id,
    )
    today = datetime.now(timezone.utc).date()
    if not row:
        await db.execute(
            """
            INSERT INTO economy.quest_streaks (user_id, current_streak, longest_streak, last_claim_date, total_claimed)
            VALUES ($1, 1, 1, $2, 1)
            """,
            user_id,
            today,
        )
        return {"current": 1, "longest": 1, "total": 1, "today_first": True}

    last_date = row["last_claim_date"]
    current = int(row["current_streak"])
    longest = int(row["longest_streak"])
    total = int(row["total_claimed"]) + 1
    today_first = False

    if last_date == today:
        pass
    elif last_date is not None and (today - last_date).days == 1:
        current += 1
        today_first = True
    else:
        current = 1
        today_first = True

    if current > longest:
        longest = current

    await db.execute(
        """
        UPDATE economy.quest_streaks
        SET current_streak = $2, longest_streak = $3, last_claim_date = $4, total_claimed = $5
        WHERE user_id = $1
        """,
        user_id,
        current,
        longest,
        today,
        total,
    )
    return {"current": current, "longest": longest, "total": total, "today_first": today_first}


async def get_quest_streak(
    db,
    user_id: int,
) -> dict:
    row = await db.fetchrow(
        "SELECT * FROM economy.quest_streaks WHERE user_id = $1",
        user_id,
    )
    if not row:
        return {"current": 0, "longest": 0, "total": 0, "last_claim_date": None}
    return {
        "current": int(row["current_streak"]),
        "longest": int(row["longest_streak"]),
        "total": int(row["total_claimed"]),
        "last_claim_date": row["last_claim_date"],
    }


def quest_streak_multiplier(current_streak: int) -> float:
    if current_streak >= 30:
        return 1.50
    if current_streak >= 14:
        return 1.35
    if current_streak >= 7:
        return 1.25
    if current_streak >= 3:
        return 1.10
    return 1.0


ACHIEVEMENTS = [
    {
        "id": "first_claim",
        "name": "Beginner",
        "emoji": "🥉",
        "title": "Beginner",
        "desc": "Claim your first quest",
    },
    {
        "id": "claim_10",
        "name": "Apprentice",
        "emoji": "🎯",
        "title": "Apprentice",
        "desc": "Claim 10 quests",
    },
    {
        "id": "claim_50",
        "name": "Adventurer",
        "emoji": "🛡️",
        "title": "Adventurer",
        "desc": "Claim 50 quests",
    },
    {
        "id": "claim_250",
        "name": "Quest Master",
        "emoji": "🏆",
        "title": "Quest Master",
        "desc": "Claim 250 quests",
    },
    {
        "id": "streak_7",
        "name": "Weekly Warrior",
        "emoji": "🔥",
        "title": "Weekly Warrior",
        "desc": "Hold a 7-day quest streak",
    },
    {
        "id": "streak_30",
        "name": "Iron Will",
        "emoji": "⚙️",
        "title": "Iron Will",
        "desc": "Hold a 30-day quest streak",
    },
    {
        "id": "legendary_1",
        "name": "Legend Seeker",
        "emoji": "👑",
        "title": "Legend Seeker",
        "desc": "Claim a legendary quest",
    },
    {
        "id": "legendary_10",
        "name": "Mythhunter",
        "emoji": "🌟",
        "title": "Mythhunter",
        "desc": "Claim 10 legendary quests",
    },
    {
        "id": "all_dailies",
        "name": "Daily Devotee",
        "emoji": "📅",
        "title": "Daily Devotee",
        "desc": "Clear all 3 daily slots in one day",
    },
    {
        "id": "scrolls_5",
        "name": "Scroll Hoarder",
        "emoji": "📜",
        "title": "Scroll Hoarder",
        "desc": "Earn 5 quest scrolls",
    },
    {
        "id": "blessed_1",
        "name": "Blessed Hero",
        "emoji": "✨",
        "title": "Blessed Hero",
        "desc": "Claim a blessed-tier quest",
    },
    {
        "id": "coop_1",
        "name": "Team Player",
        "emoji": "🤝",
        "title": "Team Player",
        "desc": "Complete a co-op quest with a friend",
    },
    {
        "id": "server_1",
        "name": "Citizen",
        "emoji": "🏘️",
        "title": "Citizen",
        "desc": "Contribute to a server quest",
    },
]


def achievement_template(achievement_id: str) -> Optional[dict]:
    return next((a for a in ACHIEVEMENTS if a["id"] == achievement_id), None)


async def get_user_achievements(
    db,
    user_id: int,
) -> list:
    rows = await db.fetch(
        "SELECT achievement_id, unlocked_at FROM economy.achievements WHERE user_id = $1 ORDER BY unlocked_at",
        user_id,
    )
    return [dict(r) for r in rows]


async def unlock_achievement(
    db,
    user_id: int,
    achievement_id: str,
) -> Optional[dict]:
    tpl = achievement_template(achievement_id)
    if not tpl:
        return None
    result = await db.execute(
        """
        INSERT INTO economy.achievements (user_id, achievement_id)
        VALUES ($1, $2)
        ON CONFLICT (user_id, achievement_id) DO NOTHING
        """,
        user_id,
        achievement_id,
    )
    if result.endswith(" 0"):
        return None
    return tpl


async def evaluate_achievements(
    db,
    user_id: int,
    *,
    last_claim: Optional[dict] = None,
) -> list:
    streak = await get_quest_streak(db, user_id)
    unlocked: list = []

    if streak["total"] >= 1:
        a = await unlock_achievement(db, user_id, "first_claim")
        if a:
            unlocked.append(a)
    if streak["total"] >= 10:
        a = await unlock_achievement(db, user_id, "claim_10")
        if a:
            unlocked.append(a)
    if streak["total"] >= 50:
        a = await unlock_achievement(db, user_id, "claim_50")
        if a:
            unlocked.append(a)
    if streak["total"] >= 250:
        a = await unlock_achievement(db, user_id, "claim_250")
        if a:
            unlocked.append(a)
    if streak["current"] >= 7 or streak["longest"] >= 7:
        a = await unlock_achievement(db, user_id, "streak_7")
        if a:
            unlocked.append(a)
    if streak["current"] >= 30 or streak["longest"] >= 30:
        a = await unlock_achievement(db, user_id, "streak_30")
        if a:
            unlocked.append(a)

    if last_claim:
        if last_claim.get("rarity") == "legendary":
            a = await unlock_achievement(db, user_id, "legendary_1")
            if a:
                unlocked.append(a)
        if last_claim.get("slot") == QUEST_BLESSED_SLOT:
            a = await unlock_achievement(db, user_id, "blessed_1")
            if a:
                unlocked.append(a)

    legendary_count = await db.fetchval(
        """
        SELECT COUNT(*) FROM economy.transactions
        WHERE user_id = $1 AND type = 'quest' AND description LIKE '%legendary%'
        """,
        user_id,
    )
    if (legendary_count or 0) >= 10:
        a = await unlock_achievement(db, user_id, "legendary_10")
        if a:
            unlocked.append(a)

    inv = await get_inventory(db, user_id)
    scrolls = sum(i["quantity"] for i in inv if i["item_id"] == "quest_scroll")
    if scrolls >= 5:
        a = await unlock_achievement(db, user_id, "scrolls_5")
        if a:
            unlocked.append(a)

    daily_complete = await db.fetchval(
        """
        SELECT COUNT(*) FROM economy.user_quest_slots
        WHERE user_id = $1 AND slot = $2 AND completed = TRUE
        """,
        user_id,
        QUEST_DAILY_SLOT,
    )
    if (daily_complete or 0) >= 3:
        a = await unlock_achievement(db, user_id, "all_dailies")
        if a:
            unlocked.append(a)

    return unlocked


SERVER_QUEST_POOL = [
    {
        "id": "server_earn_500k",
        "type": "earn",
        "target": 500_000,
        "name": "Coordinated Hustle",
        "description": "Earn **{target}** dallars combined as a server",
        "duration": 24 * 3600,
        "rewards": {"top": 50_000, "participate": 5_000},
    },
    {
        "id": "server_lotto_50",
        "type": "lottery_buy",
        "target": 50,
        "name": "Lottery Frenzy",
        "description": "Buy **{target}** lottery tickets together",
        "duration": 24 * 3600,
        "rewards": {"top": 75_000, "participate": 7_500},
    },
    {
        "id": "server_gamble_100",
        "type": "gamble_count",
        "target": 100,
        "name": "Casino Night",
        "description": "Play **{target}** gambling games as a server",
        "duration": 24 * 3600,
        "rewards": {"top": 60_000, "participate": 6_000},
    },
    {
        "id": "server_pray_25",
        "type": "pray_count",
        "target": 25,
        "name": "Day of Prayer",
        "description": "Pray for each other **{target}** times",
        "duration": 24 * 3600,
        "rewards": {"top": 40_000, "participate": 4_000},
    },
]


def server_quest_template(quest_id: str) -> Optional[dict]:
    return next((q for q in SERVER_QUEST_POOL if q["id"] == quest_id), None)


async def get_active_server_quest(
    db,
    guild_id: int,
) -> Optional[dict]:
    row = await db.fetchrow(
        """
        SELECT * FROM economy.server_quests
        WHERE guild_id = $1 AND NOT ended AND expires_at > NOW()
        ORDER BY started_at DESC
        LIMIT 1
        """,
        guild_id,
    )
    return dict(row) if row else None


async def end_expired_server_quests(
    db,
    guild_id: int,
) -> None:
    await db.execute(
        """
        UPDATE economy.server_quests
        SET ended = TRUE
        WHERE guild_id = $1 AND NOT ended AND expires_at <= NOW()
        """,
        guild_id,
    )


async def start_server_quest(
    db,
    guild_id: int,
    quest_id: str,
    *,
    channel_id: Optional[int] = None,
) -> Optional[dict]:
    tpl = server_quest_template(quest_id)
    if not tpl:
        return None
    await end_expired_server_quests(db, guild_id)
    existing = await get_active_server_quest(db, guild_id)
    if existing:
        return None
    duration = int(tpl.get("duration", 86400))
    row = await db.fetchrow(
        """
        INSERT INTO economy.server_quests
            (guild_id, quest_id, target, expires_at, channel_id)
        VALUES ($1, $2, $3, NOW() + ($4 || ' seconds')::INTERVAL, $5)
        RETURNING *
        """,
        guild_id,
        quest_id,
        int(tpl["target"]),
        str(duration),
        channel_id,
    )
    return dict(row)


async def update_server_quest_progress(
    db,
    user_id: int,
    objective_type: str,
    amount: int = 1,
) -> None:
    rows = await db.fetch(
        """
        SELECT sq.id, sq.quest_id, sq.guild_id
        FROM economy.server_quests sq
        WHERE NOT sq.ended AND sq.expires_at > NOW()
        """,
    )
    for row in rows:
        tpl = server_quest_template(row["quest_id"])
        if not tpl or tpl["type"] != objective_type:
            continue
        await db.execute(
            """
            UPDATE economy.server_quests SET progress = progress + $2
            WHERE id = $1
            """,
            row["id"],
            amount,
        )
        await db.execute(
            """
            INSERT INTO economy.server_quest_contributions (server_quest_id, user_id, contribution)
            VALUES ($1, $2, $3)
            ON CONFLICT (server_quest_id, user_id) DO UPDATE
                SET contribution = economy.server_quest_contributions.contribution + EXCLUDED.contribution
            """,
            row["id"],
            user_id,
            amount,
        )


async def get_server_quest_contributions(
    db,
    server_quest_id: int,
    *,
    limit: int = 25,
) -> list:
    rows = await db.fetch(
        """
        SELECT user_id, contribution
        FROM economy.server_quest_contributions
        WHERE server_quest_id = $1
        ORDER BY contribution DESC
        LIMIT $2
        """,
        server_quest_id,
        limit,
    )
    return [dict(r) for r in rows]


async def start_coop_quest(
    db,
    *,
    host_id: int,
    partner_id: int,
    quest_id: str,
    duration_seconds: int = 86400,
) -> Optional[dict]:
    tpl = quest_template(quest_id)
    if not tpl:
        return None
    row = await db.fetchrow(
        """
        INSERT INTO economy.coop_quests
            (host_id, partner_id, quest_id, expires_at)
        VALUES ($1, $2, $3, NOW() + ($4 || ' seconds')::INTERVAL)
        RETURNING *
        """,
        host_id,
        partner_id,
        quest_id,
        str(duration_seconds),
    )
    return dict(row)


async def accept_coop_quest(
    db,
    coop_id: int,
    partner_id: int,
) -> bool:
    result = await db.execute(
        """
        UPDATE economy.coop_quests
        SET accepted = TRUE, accepted_at = NOW()
        WHERE id = $1 AND partner_id = $2 AND NOT accepted AND expires_at > NOW()
        """,
        coop_id,
        partner_id,
    )
    return not result.endswith(" 0")


async def update_coop_quest_progress(
    db,
    user_id: int,
    objective_type: str,
    amount: int = 1,
) -> None:
    rows = await db.fetch(
        """
        SELECT * FROM economy.coop_quests
        WHERE accepted AND NOT completed
          AND expires_at > NOW()
          AND (host_id = $1 OR partner_id = $1)
        """,
        user_id,
    )
    for row in rows:
        tpl = quest_template(row["quest_id"])
        if not tpl or tpl["type"] != objective_type:
            continue
        new_progress = int(row["progress"]) + amount
        target = int(tpl["target"])
        is_done = new_progress >= target
        await db.execute(
            """
            UPDATE economy.coop_quests
            SET progress = $2, completed = $3
            WHERE id = $1
            """,
            row["id"],
            min(new_progress, target),
            is_done,
        )


async def claim_coop_quest(
    db,
    coop_id: int,
    user_id: int,
) -> Optional[dict]:
    row = await db.fetchrow(
        "SELECT * FROM economy.coop_quests WHERE id = $1",
        coop_id,
    )
    if not row or not row["completed"]:
        return None
    if user_id == row["host_id"] and row["claimed_host"]:
        return None
    if user_id == row["partner_id"] and row["claimed_partner"]:
        return None
    if user_id != row["host_id"] and user_id != row["partner_id"]:
        return None
    tpl = quest_template(row["quest_id"])
    if not tpl:
        return None
    money, xp = quest_reward(tpl)
    money = int(money * 1.5)
    xp = int(xp * 1.5)
    col = "claimed_host" if user_id == row["host_id"] else "claimed_partner"
    await db.execute(
        f"UPDATE economy.coop_quests SET {col} = TRUE WHERE id = $1",
        coop_id,
    )
    await add_currency(db, user_id, money)
    if xp > 0:
        await add_xp(db, user_id, xp)
    await db.execute(
        """
        INSERT INTO economy.transactions (user_id, type, amount, currency, description)
        VALUES ($1, 'quest_coop', $2, 'aura', $3)
        """,
        user_id,
        money,
        f"co-op claim: {tpl['name']}",
    )
    return {"money": money, "xp": xp, "template": tpl}


async def get_quest_leaderboard(
    db,
    *,
    limit: int = 10,
    period_days: Optional[int] = None,
) -> list:
    if period_days:
        rows = await db.fetch(
            """
            SELECT user_id, COUNT(*) AS claims
            FROM economy.transactions
            WHERE type = 'quest' AND created_at >= NOW() - ($1 || ' days')::INTERVAL
            GROUP BY user_id
            ORDER BY claims DESC
            LIMIT $2
            """,
            str(period_days),
            limit,
        )
    else:
        rows = await db.fetch(
            """
            SELECT user_id, total_claimed AS claims
            FROM economy.quest_streaks
            ORDER BY total_claimed DESC
            LIMIT $1
            """,
            limit,
        )
    return [dict(r) for r in rows]


def find_item(item_name: str) -> tuple[Optional[str], Optional[dict]]:
    item_id = item_name.lower().replace(" ", "_")
    item = SHOP_ITEMS.get(item_id)
    if item:
        return item_id, item
    for k, v in SHOP_ITEMS.items():
        if item_name.lower() in k or item_name.lower() in v["name"].lower():
            return k, v
    return None, None


WORK_SCENARIOS = [
    ("You delivered pizzas and got tipped", 600, 1800, 35, "Common", None),
    ("You drove an Uber and earned", 900, 2500, 30, "Common", None),
    ("You cleaned up someone's garden for", 600, 1800, 20, "Common", None),
    ("You tutored a student and earned", 1100, 2800, 10, "Uncommon", None),
    ("You shipped a feature and got a bonus", 4000, 9000, 4, "Rare", None),
    ("You closed a 6-figure deal — commission", 15000, 30000, 1, "Legendary", None),
]

HUNT_ANIMALS = [
    ("Boar", 500, 1300, 35, "Common", "scenario_board"),
    ("Fox", 400, 1000, 25, "Common", "scenario_fox"),
    ("Deer", 600, 1500, 20, "Common", "scenario_deer"),
    ("Wolf", 800, 2000, 10, "Uncommon", "scenario_wolf"),
    ("Bear", 1000, 2500, 6, "Rare", "🐻"),
    ("Eagle", 1500, 3500, 3, "Epic", "scenario_eagle"),
    ("Dragon", 8000, 20000, 1, "Legendary", "scenario_dragon"),
]

FISH_CATCHES = [
    ("Carp", 300, 800, 35, "Common", "fish_carp"),
    ("Pufferfish", 600, 1500, 25, "Common", "fish_pufferfish"),
    ("Clownfish", 500, 1200, 20, "Common", "fish_clownfish"),
    ("Lobster", 800, 2000, 10, "Uncommon", "fish_lobster"),
    ("Octopus", 1200, 2800, 6, "Rare", "fish_octopus"),
    ("Shark", 2500, 6000, 3, "Epic", "fish_shark"),
    ("Kraken", 10000, 25000, 1, "Legendary", "fish_kraken"),
]

MINE_ORES = [
    ("Coal", 20, 60, 40, "Common", "ore_coal"),
    ("Stone", 15, 45, 25, "Common", "ore_stone"),
    ("Iron", 40, 100, 18, "Common", "ore_iron"),
    ("Gold", 90, 220, 9, "Uncommon", "ore_gold"),
    ("Emerald", 140, 320, 5, "Rare", "ore_emerald"),
    ("Diamond", 250, 550, 2, "Epic", "ore_diamond"),
    ("Mythril", 1200, 2800, 1, "Legendary", "🌟"),
]

FORAGE_ITEMS = [
    ("Herbs", 15, 50, 40, "Common", "forage_herbs"),
    ("Mushrooms", 25, 70, 25, "Common", "forage_mushroom"),
    ("Berries", 30, 80, 20, "Common", "forage_berries"),
    ("Honey", 50, 120, 10, "Uncommon", "forage_honey"),
    ("Rare Flower", 100, 250, 4, "Rare", "forage_flower"),
    ("Whisperleaf", 600, 1400, 1, "Legendary", "forage_whisperleaf"),
]

DIG_FINDS = [
    ("Old Coins", 20, 60, 35, "Common", "dig_coin"),
    ("Fossil", 40, 100, 25, "Common", "💀"),
    ("Rusted Sword", 60, 150, 20, "Common", "dig_sword"),
    ("Ancient Amulet", 100, 250, 10, "Uncommon", "dig_amulet"),
    ("Rare Vase", 150, 320, 6, "Rare", "🏺"),
    ("Lost Crown", 800, 1800, 1, "Legendary", "dig_crown"),
]

CHOP_RESULTS = [
    ("Oak", 20, 50, 40, "Common", "🪵"),
    ("Birch", 30, 70, 25, "Common", "🪵"),
    ("Mahogany", 50, 120, 20, "Common", "🪵"),
    ("Ebony", 80, 200, 9, "Uncommon", "🪵"),
    ("Ancient Tree", 200, 450, 4, "Rare", "🌳"),
    ("World Tree", 1000, 2200, 1, "Legendary", "🌲"),
]

CRIME_SCENARIOS = [
    ("You snatched a purse and got", 100, 300, 0.65, 30, "Common", None),
    ("You ran a scam and got", 250, 700, 0.40, 25, "Common", None),
    ("You robbed a convenience store and got", 400, 900, 0.50, 20, "Common", None),
    ("You pickpocketed a rich person for", 300, 800, 0.45, 12, "Uncommon", None),
    ("You hacked a corporate database and found", 600, 1500, 0.30, 8, "Rare", None),
    ("You pulled off a bank heist and stole", 2000, 5000, 0.18, 4, "Epic", None),
    ("You cracked a federal vault — the haul:", 8000, 18000, 0.08, 1, "Legendary", None),
]

SEARCH_LOCATIONS = [
    ("You searched the couch cushions and found", 10, 50, 35, "Common", None),
    ("You looked in the dumpster and found", 20, 70, 25, "Common", None),
    ("You found some coins in a fountain:", 15, 60, 20, "Common", None),
    ("You checked under the bridge and found", 30, 100, 15, "Common", None),
    ("A homeless guy gave you their lottery win:", 200, 500, 4, "Rare", None),
    ("You found a wallet stuffed with cash:", 800, 2000, 1, "Legendary", None),
]

BEG_RESPONSES = [
    ("You got nothing. Sad.", 0, 0, 35, "Common", None),
    ("A kind stranger gave you", 5, 30, 30, "Common", None),
    ("Someone felt bad and gave you", 10, 50, 25, "Common", None),
    ("Bill Gates walked by and dropped", 80, 200, 8, "Rare", None),
    ("Elon tossed you crypto worth", 500, 1500, 2, "Legendary", None),
]

LOOT_BOXES = [
    ("Common Box", 50, 150, 0.55, 50, "Common", "📦"),
    ("Uncommon Box", 100, 300, 0.40, 30, "Uncommon", "📦"),
    ("Rare Box", 200, 600, 0.25, 14, "Rare", "📦"),
    ("Epic Box", 500, 1200, 0.15, 4, "Epic", "📦"),
    ("Legendary Box", 1500, 3500, 0.08, 2, "Legendary", "📦"),
]

EXPLORE_LOCATIONS = [
    ("Abandoned House", 40, 120, 35, "Common", "🏚️"),
    ("Dark Forest", 60, 180, 25, "Common", "🌲"),
    ("Old Castle", 80, 250, 20, "Common", "🏰"),
    ("Desert Ruins", 120, 320, 12, "Uncommon", "🏜️"),
    ("Forgotten Temple", 250, 600, 6, "Rare", "🗿"),
    ("Astral Rift", 1500, 3500, 2, "Legendary", "🌌"),
]

HARVEST_CROPS = [
    ("Wheat", 15, 40, 40, "Common", "🌾"),
    ("Corn", 20, 60, 25, "Common", "🌽"),
    ("Tomatoes", 25, 70, 20, "Common", "🍅"),
    ("Rare Beans", 60, 150, 10, "Uncommon", "🫘"),
    ("Mythic Grapes", 200, 450, 4, "Rare", "🍇"),
    ("Sunpetal Bloom", 1000, 2500, 1, "Legendary", "🌻"),
]

CRAFT_ITEMS = [
    ("Sword", 60, 150, 35, "Common", "⚔️"),
    ("Shield", 50, 120, 25, "Common", "🛡️"),
    ("Bow", 40, 100, 20, "Common", "🏹"),
    ("Ring", 80, 200, 12, "Uncommon", "💍"),
    ("Crystal Ball", 200, 500, 6, "Rare", "🔮"),
    ("Storm Caller", 1200, 2800, 2, "Legendary", "⚡"),
]

SCAVENGE_FINDS = [
    ("Battery", 10, 30, 40, "Common", "🔋"),
    ("Broken Phone", 20, 60, 25, "Common", "📞"),
    ("Old Laptop", 40, 100, 20, "Common", "💻"),
    ("Retro Console", 80, 180, 10, "Uncommon", "🎮"),
    ("Rogue Drone", 250, 550, 4, "Rare", "🤖"),
    ("UFO Fragment", 1500, 3500, 1, "Legendary", "🛸"),
]

PATROL_EVENTS = [
    ("You directed traffic and earned", 40, 100, 35, "Common", None),
    ("You rescued a cat from a tree —", 60, 150, 25, "Common", None),
    ("You helped catch a thief and got a reward of", 80, 200, 20, "Common", None),
    ("You stopped a getaway vehicle:", 150, 350, 12, "Uncommon", None),
    ("You busted a major drug ring — bonus:", 500, 1200, 6, "Rare", None),
    ("You took down a wanted criminal:", 1500, 3500, 2, "Legendary", None),
]

TREASURE_HUNT = [
    ("Just some old junk worth:", 30, 80, 30, "Common", None),
    ("You followed the map and found a small chest:", 100, 300, 25, "Common", None),
    ("The X marks the spot! You found:", 200, 600, 20, "Uncommon", None),
    ("A hidden cave reveals treasure worth:", 400, 900, 12, "Rare", None),
    ("A pirate's lost stash, untouched:", 1000, 2500, 5, "Epic", None),
    ("The legendary buried treasure of El Dorado:", 5000, 12000, 1, "Legendary", None),
]

PICKPOCKET_TARGETS = [
    ("a distracted tourist", 30, 100, 0.70, 30, "Common", None),
    ("a sleeping businessman", 50, 150, 0.60, 25, "Common", None),
    ("a street merchant", 40, 120, 0.55, 20, "Common", None),
    ("a wealthy noble", 100, 300, 0.40, 12, "Uncommon", None),
    ("a celebrity bodyguard", 250, 600, 0.25, 6, "Rare", None),
    ("a king on his throne", 2000, 5000, 0.10, 1, "Legendary", None),
]

ADVENTURE_EVENTS = [
    ("You saved a village and were rewarded", 100, 300, 35, "Common", None),
    ("You cleared a dungeon for", 200, 500, 25, "Common", None),
    ("You slayed a dragon and earned", 400, 900, 15, "Uncommon", None),
    ("You found ancient artifacts worth", 600, 1400, 8, "Rare", None),
    ("You bested a god in single combat — reward:", 2500, 6000, 2, "Legendary", None),
]


async def earn_command(
    ctx,
    bot,
    command_name: str,
    scenarios: list,
    emoji: str,
    has_fail: bool = False,
):
    _ec = EMOJIS.ECONOMY
    _EARN_EMOJI = {
        "work": _ec.WORK,
        "hunt": _ec.HUNT,
        "fish": _ec.FISH,
        "mine": _ec.MINE,
        "forage": _ec.FORAGE,
        "dig": _ec.DIG,
        "chop": _ec.CHOP,
        "crime": _ec.CRIME,
        "rob": _ec.ROB,
        "beg": _ec.BEG,
        "search": _ec.SEARCH,
        "loot": _ec.LOOT,
        "explore": _ec.EXPLORE,
        "harvest": _ec.HARVEST,
        "craft": _ec.CRAFT,
        "scavenge": _ec.SCAVENGE,
        "patrol": _ec.PATROL,
        "treasure": _ec.TREASURE,
        "pickpocket": _ec.PICKPOCKET,
        "adventure": _ec.ADVENTURE,
    }
    emoji = _EARN_EMOJI.get(command_name) or emoji
    db = bot.db
    cd = await check_cooldown(db, ctx.author.id, command_name)
    if cd is not None:
        import discord as _d

        return await ctx.warn(
            f"You can use `{command_name}` again <t:{int(_d.utils.utcnow().timestamp()) + cd}:R>"
        )

    scenario = random.choice(scenarios)
    multi = await get_earning_multiplier(
        db,
        ctx.author.id,
        command_name,
        member=ctx.author if ctx.guild else None,
        guild_id=ctx.guild.id if ctx.guild else None,
    )

    if has_fail:
        name, lo, hi, success_rate = scenario[0], scenario[1], scenario[2], scenario[3]
        if random.random() > success_rate:
            fine = random.randint(lo // 2, hi // 2)
            await add_currency(db, ctx.author.id, -fine)
            try:
                await db.execute(
                    "INSERT INTO economy.transactions (user_id, type, amount, currency, description) VALUES ($1, 'fine', $2, 'money', $3)",
                    ctx.author.id,
                    -fine,
                    f"{command_name}: penalty - {name}",
                )
            except Exception:
                pass
            await set_cooldown(db, ctx.author.id, command_name)
            em = Embed(color=COLORS.NEUTRAL)
            em.set_author(
                name=ctx.author.display_name,
                icon_url=getattr(ctx.author.display_avatar, "url", None),
            )
            em.description = f"{emoji} **You got caught!**\n-# **{EMOJIS.CONTEXT.ARROW} You were fined {fmt_money(fine)}**"
            return await ctx.send(embed=em)
    else:
        if len(scenario) == 3:
            name, lo, hi = scenario
        else:
            name, lo, hi = scenario[0], scenario[1], scenario[2]

    base = random.randint(lo, hi)
    earned = int(base * multi)
    await add_currency(db, ctx.author.id, earned)
    try:
        await db.execute(
            "INSERT INTO economy.transactions (user_id, type, amount, currency, description) VALUES ($1, 'earn', $2, 'money', $3)",
            ctx.author.id,
            earned,
            f"{command_name}: {name}",
        )
    except Exception:
        pass
    await set_cooldown(db, ctx.author.id, command_name)
    await add_xp(db, ctx.author.id, random.randint(5, 15))
    await update_quest_progress(db, ctx.author.id, "earn", earned)
    await update_quest_progress(db, ctx.author.id, "unique_earn")
    if command_name == "crime":
        await update_quest_progress(db, ctx.author.id, "crime_success")

    em = Embed(color=COLORS.NEUTRAL)

    if command_name == "beg":
        em.description = f"{emoji} {ctx.author.mention}: You became a **beggar** and got **{fmt_money(earned)}** dollars"
    else:
        em.set_author(
            name=ctx.author.display_name, icon_url=getattr(ctx.author.display_avatar, "url", None)
        )
        em.description = f"{emoji} {ctx.author.mention}: {name} **{fmt_money(earned)}**"

    if multi > 1.0:
        em.set_footer(text=f"Multiplier: {multi:.2f}x")
    await ctx.send(embed=em)


async def grant_lab_energy(
    db, user_id: int, energy_gained: int, parts_chance: float = 0.0
) -> list[str]:

    extra_lines = [f"+ ⚡ **{energy_gained} Synthesis Energy**"]

    parts_gained = 1 if random.random() < parts_chance else 0
    if parts_gained > 0:
        extra_lines.append(f"+ 🔧 **{parts_gained} Lab Part**")

    lab = await db.fetchrow(
        "SELECT energy, overclock_energy, overdrive_until FROM economy.labs WHERE user_id = $1",
        user_id,
    )

    current_energy = int(lab["energy"]) if lab else 0
    current_overclock = int(lab["overclock_energy"]) if lab else 0
    overdrive_until = lab["overdrive_until"] if lab else None

    new_energy = current_energy + energy_gained
    new_overclock = current_overclock

    if new_energy > 2400:
        excess = new_energy - 2400
        new_energy = 2400
        new_overclock += excess

    activated_overdrive = False
    if new_overclock >= 500:
        new_overclock = 0
        now = datetime.now(timezone.utc)
        if overdrive_until and overdrive_until > now:
            overdrive_until = overdrive_until + timedelta(hours=1)
        else:
            overdrive_until = now + timedelta(hours=1)
        activated_overdrive = True
        extra_lines.append("🚀 **OVERCLOCK METER FULL! Lab is in Overdrive for 1 hour!**")

    await db.execute(
        """
        INSERT INTO economy.labs (user_id, energy, lab_parts, overclock_energy, overdrive_until)
        VALUES ($1, $2, $3, $4, $5)
        ON CONFLICT (user_id) DO UPDATE
            SET energy = EXCLUDED.energy,
                lab_parts = economy.labs.lab_parts + EXCLUDED.lab_parts,
                overclock_energy = EXCLUDED.overclock_energy,
                overdrive_until = EXCLUDED.overdrive_until
        """,
        user_id,
        new_energy,
        parts_gained,
        new_overclock,
        overdrive_until,
    )
    return extra_lines
