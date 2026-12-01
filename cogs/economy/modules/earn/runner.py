# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

import random
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Optional

import discord
from cogs.economy.modules.reputation.main import bump_rep
from cogs.economy.modules.police.main import publish_police_alert
from bot.slug.compat import COLORS, EMOJIS
from bot.slug.compat import log
from bot.slug.compat import Context, Embed
from cogs.economy.helpers import (
    fmt_money,
    ensure_account,
    add_currency,
    remove_currency,
    add_xp,
    get_earning_multiplier,
    has_active_boost,
    check_cooldown,
    set_cooldown,
    update_quest_progress,
    grant_lab_energy,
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
)
from cogs.economy.modules.earn.achievements import (
    check_balance_milestones,
    check_counter_milestone,
    grant,
    increment_counter,
)


STREAK_WINDOW_S = 60
STREAK_PER_STEP = 0.05
STREAK_CAP = 0.50
CRIT_RATE = 0.07
BAD_RATE = 0.05
CRIT_MULT = 2.0
BAD_MULT = 0.5

WANTED_MAX = 5
WANTED_DECAY_PER_HOUR = 1
WANTED_SUCCESS_PENALTY = 0.07
WANTED_FINE_BONUS = 0.15
WANTED_JAIL_BONUS = 0.10
WANTED_BAIL_BONUS = 0.15


@dataclass
class EarnSpec:
    name: str
    scenarios: list
    emoji: str
    aliases: list[str] = field(default_factory=list)
    has_fail: bool = False
    fail_can_jail: bool = False
    jail_chance: float = 0.0
    jail_min_minutes: int = 30
    jail_max_minutes: int = 120
    bail_base: int = 5_000


_EC = EMOJIS.ECONOMY
_EARN_EMOJI = {
    "work": _EC.WORK,
    "hunt": _EC.HUNT,
    "fish": _EC.FISH,
    "mine": _EC.MINE,
    "forage": _EC.FORAGE,
    "dig": _EC.DIG,
    "chop": _EC.CHOP,
    "crime": _EC.CRIME,
    "rob": _EC.ROB,
    "beg": _EC.BEG,
    "search": _EC.SEARCH,
    "loot": _EC.LOOT,
    "explore": _EC.EXPLORE,
    "harvest": _EC.HARVEST,
    "craft": _EC.CRAFT,
    "scavenge": _EC.SCAVENGE,
    "patrol": _EC.PATROL,
    "treasure": _EC.TREASURE,
    "pickpocket": _EC.PICKPOCKET,
    "adventure": _EC.ADVENTURE,
}


def emoji_for(name: str, fallback: str) -> str:
    return _EARN_EMOJI.get(name) or fallback


EARN_REGISTRY: dict[str, EarnSpec] = {
    "hunt": EarnSpec("hunt", HUNT_ANIMALS, "🏹"),
    "fish": EarnSpec("fish", FISH_CATCHES, "🎣", aliases=["f"]),
    "mine": EarnSpec("mine", MINE_ORES, "⛏️"),
    "forage": EarnSpec("forage", FORAGE_ITEMS, "🌿"),
    "dig": EarnSpec("dig", DIG_FINDS, "⛏️"),
    "chop": EarnSpec("chop", CHOP_RESULTS, "🪓"),
    "beg": EarnSpec("beg", BEG_RESPONSES, "🤲"),
    "search": EarnSpec("search", SEARCH_LOCATIONS, "🔍"),
    "explore": EarnSpec("explore", EXPLORE_LOCATIONS, "🗺️"),
    "harvest": EarnSpec("harvest", HARVEST_CROPS, "🌾"),
    "craft": EarnSpec("craft", CRAFT_ITEMS, "🔨"),
    "scavenge": EarnSpec("scavenge", SCAVENGE_FINDS, "🔋"),
    "patrol": EarnSpec("patrol", PATROL_EVENTS, "🚓"),
    "treasure": EarnSpec("treasure", TREASURE_HUNT, "🗺️"),
    "adventure": EarnSpec("adventure", ADVENTURE_EVENTS, "⚔️"),
    "loot": EarnSpec("loot", LOOT_BOXES, "📦", has_fail=True),
    "crime": EarnSpec(
        "crime",
        CRIME_SCENARIOS,
        "🔫",
        has_fail=True,
        fail_can_jail=True,
        jail_chance=0.40,
        jail_min_minutes=30,
        jail_max_minutes=90,
        bail_base=5_000,
    ),
    "pickpocket": EarnSpec(
        "pickpocket",
        PICKPOCKET_TARGETS,
        "🤏",
        has_fail=True,
        fail_can_jail=True,
        jail_chance=0.30,
        jail_min_minutes=20,
        jail_max_minutes=60,
        bail_base=2_500,
    ),
}


async def jail_status(db, user_id: int) -> Optional[dict]:
    row = await db.fetchrow(
        "SELECT jailed_until, bail_amount, jail_reason FROM economy.users WHERE user_id = $1",
        user_id,
    )
    if not row or not row["jailed_until"]:
        return None
    if row["jailed_until"] <= datetime.now(timezone.utc):
        await clear_jail(db, user_id)
        return None
    return dict(row)


async def apply_jail(db, user_id: int, *, minutes: int, bail: int, reason: str):
    until = datetime.now(timezone.utc) + timedelta(minutes=minutes)
    await db.execute(
        """
        UPDATE economy.users
        SET jailed_until = $1, bail_amount = $2, jail_reason = $3
        WHERE user_id = $4
        """,
        until,
        bail,
        reason,
        user_id,
    )


async def clear_jail(db, user_id: int):
    await db.execute(
        """
        UPDATE economy.users
        SET jailed_until = NULL, bail_amount = 0, jail_reason = NULL
        WHERE user_id = $1
        """,
        user_id,
    )


async def get_wanted(db, user_id: int) -> int:
    row = await db.fetchrow(
        "SELECT wanted_level, last_clean_at FROM economy.users WHERE user_id = $1",
        user_id,
    )
    if not row:
        return 0
    level = int(row["wanted_level"] or 0)
    if level <= 0:
        return 0
    last = row["last_clean_at"]
    if last is None:
        return level
    if last.tzinfo is None:
        last = last.replace(tzinfo=timezone.utc)
    hours_clean = (datetime.now(timezone.utc) - last).total_seconds() / 3600.0
    decay = int(hours_clean) * WANTED_DECAY_PER_HOUR
    if decay <= 0:
        return level
    new_level = max(0, level - decay)
    if new_level != level:
        await db.execute(
            "UPDATE economy.users SET wanted_level = $1, last_clean_at = NOW() WHERE user_id = $2",
            new_level,
            user_id,
        )
    return new_level


async def bump_wanted(db, user_id: int, by: int = 1) -> int:
    row = await db.fetchrow(
        """
        UPDATE economy.users
        SET wanted_level = LEAST($2, wanted_level + $1),
            last_clean_at = NOW()
        WHERE user_id = $3
        RETURNING wanted_level
        """,
        by,
        WANTED_MAX,
        user_id,
    )
    return int(row["wanted_level"]) if row else 0


def wanted_modifiers(level: int) -> dict[str, float]:
    return {
        "success_mult": max(0.20, 1.0 - WANTED_SUCCESS_PENALTY * level),
        "fine_mult": 1.0 + WANTED_FINE_BONUS * level,
        "jail_mult": 1.0 + WANTED_JAIL_BONUS * level,
        "bail_mult": 1.0 + WANTED_BAIL_BONUS * level,
    }


async def update_streak(db, user_id: int) -> tuple[int, float]:
    row = await db.fetchrow(
        "SELECT last_earn_at, streak_count FROM economy.users WHERE user_id = $1",
        user_id,
    )
    now = datetime.now(timezone.utc)
    if (
        row
        and row["last_earn_at"]
        and (now - row["last_earn_at"]).total_seconds() <= STREAK_WINDOW_S
    ):
        new_streak = int(row["streak_count"] or 0) + 1
    else:
        new_streak = 1
    multi = 1 + min(STREAK_CAP, (new_streak - 1) * STREAK_PER_STEP)
    await db.execute(
        "UPDATE economy.users SET last_earn_at = $1, streak_count = $2 WHERE user_id = $3",
        now,
        new_streak,
        user_id,
    )
    return new_streak, multi


_RARITY_FALLBACK = {
    "Common": "⚪",
    "Uncommon": "🟢",
    "Rare": "🔵",
    "Epic": "🟣",
    "Legendary": "🟡",
    "Mythical": "🔴",
}
_RARITY_LABEL = {
    "Common": None,
    "Uncommon": "UNCOMMON FIND",
    "Rare": "RARE FIND!",
    "Epic": "EPIC FIND!!",
    "Legendary": "🌟 LEGENDARY!!! 🌟",
    "Mythical": "💎 MYTHICAL!!! 💎",
}


def _rarity_emoji(rarity: str) -> str:
    custom = getattr(EMOJIS.ECONOMY, f"RARITY_{rarity.upper()}", "") or ""
    return custom or _RARITY_FALLBACK.get(rarity, "⚪")


class _RarityStyleMap:
    def get(self, rarity: str, default=None):
        if rarity not in _RARITY_FALLBACK:
            return default
        return (_rarity_emoji(rarity), _RARITY_LABEL.get(rarity))

    def __getitem__(self, rarity: str):
        if rarity not in _RARITY_FALLBACK:
            raise KeyError(rarity)
        return (_rarity_emoji(rarity), _RARITY_LABEL.get(rarity))

    def __contains__(self, rarity: str) -> bool:
        return rarity in _RARITY_FALLBACK


RARITY_STYLE = _RarityStyleMap()
RARITY_COLOR = {
    "Rare": 0x4CB8FF,
    "Epic": 0xB347FF,
    "Legendary": 0xFFD23F,
    "Mythical": 0xFF3B5C,
}


async def roll_crit(
    db=None, user_id: int = 0, ctx: Optional[Context] = None
) -> tuple[float, Optional[str], Optional[int]]:
    crit_rate = CRIT_RATE
    if db is not None and user_id:
        try:
            boost = await has_active_boost(db, user_id, "earn_crit")
            if boost:
                crit_rate += float(boost.get("boost_value") or 0)
        except Exception:
            pass
    r = random.random()
    if r < crit_rate:
        label = (
            await ctx.tr("cogs.eco.earn.crit_label")
            if ctx is not None
            else "⭐ CRITICAL! Earnings doubled."
        )
        return CRIT_MULT, label, COLORS.APPROVE
    if r < crit_rate + BAD_RATE:
        label = (
            await ctx.tr("cogs.eco.earn.bad_label")
            if ctx is not None
            else "💀 Bad luck. Half earnings."
        )
        return BAD_MULT, label, COLORS.WARN
    return 1.0, None, None


def _rarity_index(scenario) -> int:
    """Return index of the rarity element in a scenario tuple, or -1 if absent."""
    if not isinstance(scenario, tuple):
        return -1
    for i, el in enumerate(scenario):
        if isinstance(el, str) and el in _RARITY_FALLBACK:
            return i
    return -1


def _is_weighted(scenarios: list) -> bool:
    return bool(scenarios) and _rarity_index(scenarios[0]) >= 0


def weighted_pick(scenarios: list):
    if not _is_weighted(scenarios):
        return random.choice(scenarios)
    weights = []
    for s in scenarios:
        idx = _rarity_index(s)
        w = float(s[idx - 1]) if idx >= 1 and isinstance(s[idx - 1], (int, float)) else 1.0
        weights.append(w)
    return random.choices(scenarios, weights=weights, k=1)[0]


def scenario_rarity(scenario) -> str:
    idx = _rarity_index(scenario)
    return scenario[idx] if idx >= 0 else "Common"


def scenario_icon(scenario) -> Optional[str]:
    """Element after the rarity, if present (custom emoji attr key or unicode)."""
    idx = _rarity_index(scenario)
    if idx >= 0 and idx + 1 < len(scenario):
        val = scenario[idx + 1]
        if val:
            return str(val)
    return None


def resolve_icon(icon: Optional[str], fallback: str) -> str:
    """Resolve an icon string to a renderable emoji.
    - None / empty → fallback
    - Already a Discord emoji string '<:..:..>' → as-is
    - Short non-ascii string (unicode emoji) → as-is
    - Otherwise treat as EMOJIS.ECONOMY attr key (uppercase lookup)
    """
    if not icon:
        return fallback
    if icon.startswith("<") and icon.endswith(">"):
        return icon
    if not icon.replace("_", "").isalnum() or not icon.isascii():
        return icon
    custom = getattr(EMOJIS.ECONOMY, icon.upper(), "") or ""
    return custom or fallback


async def build_earn_embed(
    ctx: Context,
    *,
    spec: EarnSpec,
    title_text: str,
    earned: int,
    streak: int,
    multi_total: float,
    crit_label: Optional[str],
    crit_color: Optional[int],
    rarity: str = "Common",
    icon_override: Optional[str] = None,
    is_fail: bool = False,
    fail_text: Optional[str] = None,
    cooldown_seconds: Optional[int] = None,
    extra_lines: Optional[list[str]] = None,
) -> Embed:
    if not is_fail and rarity in RARITY_COLOR:
        color = RARITY_COLOR[rarity]
    elif crit_color is not None:
        color = crit_color
    elif is_fail:
        color = COLORS.WARN
    else:
        color = COLORS.NEUTRAL

    em = Embed(color=color)
    em.set_author(
        name=ctx.author.display_name,
        icon_url=getattr(ctx.author.display_avatar, "url", None),
    )
    spec_icon = emoji_for(spec.name, spec.emoji)
    line_icon = resolve_icon(icon_override, spec_icon)
    rarity_dot, rarity_label = RARITY_STYLE.get(rarity, RARITY_STYLE["Common"])

    if is_fail:
        fail_icon = (
            getattr(EMOJIS.ECONOMY, "CRIME", None) or getattr(EMOJIS.CONTEXT, "DENY", None) or "🚨"
        )
        em.description = f"{fail_icon} {fail_text or await ctx.tr('cogs.eco.earn.generic_fail')}"
    else:
        em.description = f"{line_icon} {title_text}"
        flame = " 🔥" if streak >= 3 else ""
        em.add_field(
            name=await ctx.tr("cogs.eco.earn.field_earned"),
            value=f"```diff\n+ ${earned:,}\n```",
            inline=True,
        )
        em.add_field(
            name=await ctx.tr("cogs.eco.earn.field_streak"),
            value=f"```\n{streak}{flame}\n```",
            inline=True,
        )
        em.add_field(
            name=await ctx.tr("cogs.eco.earn.field_multiplier"),
            value=f"```\n{multi_total:.2f}x\n```",
            inline=True,
        )
        if rarity_label:
            em.description += f"\n\n{rarity_dot} **{rarity_label}**"

    if crit_label and not is_fail:
        em.description += f"\n\n**{crit_label}**"

    if extra_lines:
        em.description += "\n\n" + "\n".join(extra_lines)

    if cooldown_seconds and cooldown_seconds > 0:
        next_dt = datetime.now(timezone.utc) + timedelta(seconds=cooldown_seconds)
        em.description = (
            (em.description or "")
            + "\n\n-# "
            + await ctx.tr("cogs.eco.earn.next_label", next_unix=int(next_dt.timestamp()))
        )
        em.timestamp = next_dt
    return em


async def run_earn(ctx: Context, bot, name: str, *, spec: EarnSpec):
    db = bot.db
    await ensure_account(db, ctx.author.id)

    jail = await jail_status(db, ctx.author.id)
    if jail:
        until_unix = int(jail["jailed_until"].timestamp())
        return await ctx.warn(
            await ctx.tr(
                "cogs.eco.earn.in_jail",
                until_unix=until_unix,
                bail_amount=int(jail["bail_amount"]),
                prefix=ctx.prefix,
                author_name=ctx.author.name,
            )
        )

    cd = await check_cooldown(db, ctx.author.id, name)
    if cd is not None:
        next_unix = int(datetime.now(timezone.utc).timestamp()) + cd
        return await ctx.warn(
            await ctx.tr("cogs.eco.earn.cooldown", command_name=name, next_unix=next_unix)
        )

    scenario = weighted_pick(spec.scenarios)
    title_text = scenario[0]
    lo, hi = int(scenario[1]), int(scenario[2])
    rarity = scenario_rarity(scenario)
    icon_override = scenario_icon(scenario)

    if (
        spec.has_fail
        and len(scenario) >= 4
        and isinstance(scenario[3], (int, float))
        and 0 <= float(scenario[3]) <= 1
    ):
        success_rate = float(scenario[3])
        wanted = await get_wanted(db, ctx.author.id) if spec.fail_can_jail else 0
        mods = wanted_modifiers(wanted) if wanted else None
        if mods:
            success_rate *= mods["success_mult"]
        if random.random() > success_rate:
            await set_cooldown(db, ctx.author.id, name)
            fine = random.randint(max(1, lo // 2), max(2, hi // 2))
            if mods:
                fine = int(fine * mods["fine_mult"])
            await remove_currency(db, ctx.author.id, fine)
            try:
                await db.execute(
                    "INSERT INTO economy.transactions (user_id, type, amount, currency, description) VALUES ($1, 'fine', $2, 'aura', $3)",
                    ctx.author.id,
                    -fine,
                    f"{name}: penalty - {title_text}",
                )
            except Exception:
                log.exception("transaction insert failed for %s fine", name)

            extra: list[str] = []
            if spec.fail_can_jail:
                new_wanted = await bump_wanted(db, ctx.author.id, by=1)
                if new_wanted >= 1:
                    stars = "⭐" * new_wanted + "☆" * (WANTED_MAX - new_wanted)
                    extra.append(
                        await ctx.tr(
                            "cogs.eco.earn.wanted_level_line",
                            stars=stars,
                            new_wanted=new_wanted,
                            wanted_max=WANTED_MAX,
                        )
                    )
                try:
                    await bump_rep(db, ctx.author.id, -2)
                    if ctx.guild:
                        await publish_police_alert(
                            bot,
                            ctx.guild,
                            ctx.author,
                            name,
                            extra=await ctx.tr(
                                "cogs.eco.earn.police_alert_extra",
                                new_wanted=new_wanted,
                                wanted_max=WANTED_MAX,
                            ),
                        )
                except Exception:
                    log.exception("rep/police hook failed")
                if random.random() < spec.jail_chance:
                    minutes = random.randint(spec.jail_min_minutes, spec.jail_max_minutes)
                    if mods:
                        minutes = int(minutes * mods["jail_mult"])
                    bail = spec.bail_base + minutes * 100
                    if mods:
                        bail = int(bail * mods["bail_mult"])
                    await apply_jail(
                        db,
                        ctx.author.id,
                        minutes=minutes,
                        bail=bail,
                        reason=f"{name}: {title_text}",
                    )
                    extra.append(
                        await ctx.tr(
                            "cogs.eco.earn.jailed_line",
                            minutes=minutes,
                            bail=bail,
                            prefix=ctx.prefix,
                        )
                    )
                    try:
                        await increment_counter(db, ctx.author.id, "jailings")
                        await grant(db, ctx.author.id, "first_jail", notify_channel=ctx.channel)
                        await check_counter_milestone(
                            db, ctx.author.id, "jailings", notify_channel=ctx.channel
                        )
                    except Exception:
                        log.exception("achievement hook failed")

            cd_left = await check_cooldown(db, ctx.author.id, name)
            em = await build_earn_embed(
                ctx,
                spec=spec,
                title_text="",
                earned=0,
                streak=0,
                multi_total=1.0,
                crit_label=None,
                crit_color=None,
                is_fail=True,
                fail_text=await ctx.tr("cogs.eco.earn.caught", fine=fine),
                cooldown_seconds=cd_left,
                extra_lines=extra,
            )
            return await ctx.send(embed=em)

    base = random.randint(lo, hi)
    boost_multi = await get_earning_multiplier(db, ctx.author.id, name)
    streak, streak_multi = await update_streak(db, ctx.author.id)
    crit_multi, crit_label, crit_color = await roll_crit(db, ctx.author.id, ctx=ctx)
    total_multi = boost_multi * streak_multi * crit_multi
    earned = max(0, int(base * total_multi))

    if earned > 0:
        await add_currency(db, ctx.author.id, earned)
        try:
            await db.execute(
                "INSERT INTO economy.transactions (user_id, type, amount, currency, description) VALUES ($1, 'earn', $2, 'aura', $3)",
                ctx.author.id,
                earned,
                f"{name}: {title_text} ({rarity})",
            )
        except Exception:
            log.exception("transaction insert failed for %s earn", name)
    await set_cooldown(db, ctx.author.id, name)
    await add_xp(db, ctx.author.id, random.randint(5, 15))
    await update_quest_progress(db, ctx.author.id, "earn", earned)
    await update_quest_progress(db, ctx.author.id, "unique_earn")

    if name == "crime":
        await update_quest_progress(db, ctx.author.id, "crime_success")
    elif name == "rob":
        await update_quest_progress(db, ctx.author.id, "rob_success")

    try:
        counter_key = f"{name}s_done" if not name.endswith("s") else f"{name}_done"
        if name == "fish":
            counter_key = "fish_caught"
        await increment_counter(db, ctx.author.id, counter_key)
        await check_counter_milestone(db, ctx.author.id, counter_key, notify_channel=ctx.channel)
        if rarity == "Legendary":
            await grant(db, ctx.author.id, "first_legendary", notify_channel=ctx.channel)
        if rarity == "Mythical":
            await grant(db, ctx.author.id, "first_mythical", notify_channel=ctx.channel)
        await check_balance_milestones(db, ctx.author.id, notify_channel=ctx.channel)
    except Exception:
        log.exception("achievement hook failed")

    energy_gained = random.randint(15, 20)
    parts_chance = 0.15 if name in ("scavenge", "explore", "mine") else 0.05
    energy_lines = await grant_lab_energy(db, ctx.author.id, energy_gained, parts_chance)

    cd_left = await check_cooldown(db, ctx.author.id, name)
    em = await build_earn_embed(
        ctx,
        spec=spec,
        title_text=title_text,
        earned=earned,
        streak=streak,
        multi_total=total_multi,
        crit_label=crit_label,
        crit_color=crit_color,
        rarity=rarity,
        icon_override=icon_override,
        cooldown_seconds=cd_left,
        extra_lines=energy_lines,
    )
    await ctx.send(embed=em)
