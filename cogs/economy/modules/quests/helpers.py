# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

import random
from datetime import datetime, timezone
from typing import Optional

import discord
from discord import ui, ButtonStyle

from bot.slug.compat import COLORS, EMOJIS
from bot.slug.compat import Context, Embed

from cogs.economy.helpers import (
    fmt_money,
    add_currency,
    add_to_inventory,
    remove_from_inventory,
    get_inventory,
    make_progress_bar,
    get_active_blessing,
    QUEST_TEMPLATES,
    QUEST_RARITIES,
    QUEST_DAILY_SLOT,
    QUEST_WEEKLY_SLOT,
    QUEST_SPECIAL_SLOT,
    QUEST_BLESSED_SLOT,
    QUEST_SLOT_DURATIONS,
    QUEST_SLOT_COUNTS,
    quest_template,
    quest_reward,
    quest_streak_multiplier,
    list_quest_slots,
    ensure_quest_slot,
    claim_quest_slot,
    abandon_quest_slot,
    bump_quest_streak,
    get_quest_streak,
    evaluate_achievements,
    server_quest_template,
    SERVER_QUEST_POOL,
    get_active_server_quest,
    end_expired_server_quests,
    get_server_quest_contributions,
)


def rarity_emoji(rarity: str) -> str:
    return {
        "common": "⚪",
        "rare": "🔵",
        "epic": "🟣",
        "legendary": "🟠",
    }.get(rarity, "⚪")


def slot_label(slot: str) -> str:
    return {
        QUEST_DAILY_SLOT: "Daily",
        QUEST_WEEKLY_SLOT: "Weekly",
        QUEST_SPECIAL_SLOT: "Special",
        QUEST_BLESSED_SLOT: "Blessed",
    }.get(slot, slot.title())


def slot_emoji(slot: str) -> str:
    return {
        QUEST_DAILY_SLOT: "📅",
        QUEST_WEEKLY_SLOT: "🗓️",
        QUEST_SPECIAL_SLOT: "🎯",
        QUEST_BLESSED_SLOT: "✨",
    }.get(slot, "•")


def format_progress_bar(
    current: int,
    target: int,
    length: int = 10,
) -> str:
    if target <= 0:
        return make_progress_bar(1.0, length=length)
    pct = max(0.0, min(1.0, current / target))
    return make_progress_bar(pct, length=length)


def slot_for_template(tpl: dict) -> str:
    rarity = tpl.get("rarity", "common")
    if rarity == "legendary":
        return QUEST_SPECIAL_SLOT
    if rarity == "epic":
        return QUEST_WEEKLY_SLOT
    return QUEST_DAILY_SLOT


async def resolve_username(
    bot,
    user_id: int,
) -> str:
    cached = await bot.user_cache.get(user_id)
    if cached:
        return cached.get("global_name") or cached.get("name") or f"User {user_id}"
    return f"User {user_id}"


def medal(i: int) -> str:
    return ["🥇", "🥈", "🥉"][i] if i < 3 else f"`#{i + 1}`"


class QuestPanelView(ui.LayoutView):
    SLOTS_BASE = (QUEST_DAILY_SLOT, QUEST_WEEKLY_SLOT, QUEST_SPECIAL_SLOT)
    PER_PAGE = 5

    def __init__(
        self,
        cog,
        ctx: Context,
        slot_data: dict,
        streak: dict,
        has_blessing: bool,
    ):
        super().__init__(timeout=180)
        self.cog = cog
        self.ctx = ctx
        self.bot = ctx.bot
        self.slot_data = slot_data
        self.streak = streak
        self.has_blessing = has_blessing
        self.message: Optional[discord.Message] = None
        self.active_slot = QUEST_DAILY_SLOT
        self.page_index: dict = {}

    @property
    def slots(self) -> tuple:
        if self.has_blessing:
            return self.SLOTS_BASE + (QUEST_BLESSED_SLOT,)
        return self.SLOTS_BASE

    async def interaction_check(
        self,
        interaction: discord.Interaction,
    ) -> bool:
        return interaction.user.id == self.ctx.author.id

    async def refresh(self):
        new_data: dict = {}
        for slot in self.slots:
            new_data[slot] = await list_quest_slots(self.bot.db, self.ctx.author.id, slot)
        self.slot_data = new_data
        self.streak = await get_quest_streak(self.bot.db, self.ctx.author.id)

    async def build(self):
        self.clear_items()
        items: list = []

        streak_bonus = quest_streak_multiplier(self.streak["current"])
        bonus_text = ""
        if streak_bonus > 1.0:
            bonus_text = f" · **+{int((streak_bonus - 1) * 100)}%** rewards"
        items.append(
            ui.TextDisplay(
                f"## {self.ctx.author.display_name}'s quests\n"
                f"-# 🔥 streak **{self.streak['current']}** · "
                f"longest **{self.streak['longest']}** · "
                f"total claimed **{self.streak['total']}**{bonus_text}"
            )
        )
        items.append(ui.Separator())

        tab_buttons: list = []
        for slot in self.slots:
            count = len(self.slot_data.get(slot, []))
            ready = sum(
                1
                for q in self.slot_data.get(slot, [])
                if q["completed"] and q["claimed_at"] is None
            )
            label = f"{slot_label(slot)}"
            if ready > 0:
                label += f" ({ready}!)"
            elif count > 0:
                label += f" ({count})"
            btn = ui.Button(
                label=label,
                emoji=slot_emoji(slot),
                style=ButtonStyle.primary if slot == self.active_slot else ButtonStyle.secondary,
                disabled=slot == self.active_slot,
            )

            async def _switch(interaction: discord.Interaction, s=slot):
                self.active_slot = s
                await self.build()
                await interaction.response.edit_message(view=self)

            btn.callback = _switch
            tab_buttons.append(btn)
        items.append(ui.ActionRow(*tab_buttons))
        items.append(ui.Separator())

        active_quests = self.slot_data.get(self.active_slot, [])
        page_idx = self.page_index.get(self.active_slot, 0)
        total_pages = max(1, (len(active_quests) + self.PER_PAGE - 1) // self.PER_PAGE)
        if page_idx >= total_pages:
            page_idx = max(0, total_pages - 1)
            self.page_index[self.active_slot] = page_idx

        if not active_quests:
            items.append(
                ui.TextDisplay(
                    "-# *"
                    + await self.ctx.tr(
                        "cogs.eco.quests.panel.slot_empty",
                        slot_label=slot_label(self.active_slot),
                        self_active_slot=self.active_slot,
                    )
                    + "*"
                )
            )
        else:
            start = page_idx * self.PER_PAGE
            chunk = active_quests[start : start + self.PER_PAGE]
            for row in chunk:
                tpl = quest_template(row["quest_id"])
                if not tpl:
                    continue
                rarity = QUEST_RARITIES.get(tpl["rarity"], QUEST_RARITIES["common"])
                progress = int(row["progress"])
                target = int(tpl["target"])
                bar = format_progress_bar(progress, target)
                ts = row["expires_at"]
                if ts.tzinfo is None:
                    ts = ts.replace(tzinfo=timezone.utc)
                expires_unix = int(ts.timestamp())

                money, xp = quest_reward(tpl)
                money = int(money * streak_bonus)
                xp = int(xp * streak_bonus)

                claimed_tag = ""
                if row["claimed_at"] is not None:
                    claimed_tag = await self.ctx.tr("cogs.eco.quests.panel.quest_claimed")
                elif row["completed"]:
                    claimed_tag = await self.ctx.tr("cogs.eco.quests.panel.quest_ready")

                desc = tpl["description"].replace("{target}", f"{target:,}")
                quest_text = (
                    f"{rarity_emoji(tpl['rarity'])} **{tpl['name']}** · *{rarity['name']}*{claimed_tag}\n"
                    f"-# {desc}\n"
                    f"{bar} **{progress:,}/{target:,}** · expires <t:{expires_unix}:R>\n"
                    f"-# Reward **{fmt_money(money)}** + **{xp} XP**"
                )
                items.append(ui.TextDisplay(quest_text))

                claim_btn = ui.Button(
                    label=await self.ctx.tr("cogs.eco.quests.panel.claim_button"),
                    style=ButtonStyle.secondary,
                    emoji=EMOJIS.CONTEXT.APPROVE or "✅",
                    disabled=not (row["completed"] and row["claimed_at"] is None),
                )

                async def _claim(
                    interaction: discord.Interaction,
                    s=row["slot"],
                    qid=row["quest_id"],
                ):
                    await handle_claim(self.cog, interaction, self, s, qid)

                claim_btn.callback = _claim

                abandon_btn = ui.Button(
                    label=await self.ctx.tr("cogs.eco.quests.panel.abandon_button"),
                    style=ButtonStyle.secondary,
                    emoji=EMOJIS.CONTEXT.DENY or "❌",
                    disabled=row["completed"] and row["claimed_at"] is None,
                )

                async def _abandon(
                    interaction: discord.Interaction,
                    s=row["slot"],
                    qid=row["quest_id"],
                ):
                    await handle_abandon(self.cog, interaction, self, s, qid)

                abandon_btn.callback = _abandon

                items.append(ui.ActionRow(claim_btn, abandon_btn))

            if total_pages > 1:

                async def _prev(interaction: discord.Interaction):
                    cur = self.page_index.get(self.active_slot, 0)
                    self.page_index[self.active_slot] = max(0, cur - 1)
                    await self.build()
                    await interaction.response.edit_message(view=self)

                async def _next(interaction: discord.Interaction):
                    cur = self.page_index.get(self.active_slot, 0)
                    self.page_index[self.active_slot] = min(total_pages - 1, cur + 1)
                    await self.build()
                    await interaction.response.edit_message(view=self)

                prev_btn = ui.Button(
                    style=ButtonStyle.secondary,
                    emoji=EMOJIS.PAGINATOR.LEFT or "⬅",
                    disabled=page_idx == 0,
                )
                prev_btn.callback = _prev
                page_btn = ui.Button(
                    label=f"{page_idx + 1}/{total_pages}",
                    style=ButtonStyle.secondary,
                    disabled=True,
                )
                next_btn = ui.Button(
                    style=ButtonStyle.secondary,
                    emoji=EMOJIS.PAGINATOR.RIGHT or "➡",
                    disabled=page_idx >= total_pages - 1,
                )
                next_btn.callback = _next
                items.append(ui.ActionRow(prev_btn, page_btn, next_btn))

        accent = QUEST_RARITIES.get("common", {}).get("color", COLORS.NEUTRAL)
        for row in active_quests:
            if row["completed"] and row["claimed_at"] is None:
                tpl = quest_template(row["quest_id"])
                if tpl:
                    accent = QUEST_RARITIES.get(tpl["rarity"], {}).get("color", accent)
                    break

        self.add_item(ui.Container(*items, accent_colour=accent))


async def handle_claim(
    cog,
    interaction: discord.Interaction,
    view: QuestPanelView,
    slot: str,
    quest_id: str,
):
    db = cog.bot.db
    streak_before = await get_quest_streak(db, interaction.user.id)
    result = await claim_quest_slot(db, interaction.user.id, slot, quest_id)
    if result is None:
        return await interaction.response.send_message(
            await view.ctx.tr("cogs.eco.quests.claim.failed"),
            ephemeral=True,
        )

    bonus_mult = quest_streak_multiplier(streak_before["current"])
    if bonus_mult > 1.0:
        bonus_money = int(result["money"] * (bonus_mult - 1.0))
        if bonus_money > 0:
            await add_currency(db, interaction.user.id, bonus_money)
            result["money"] += bonus_money

    bumped = await bump_quest_streak(db, interaction.user.id)
    result["slot"] = slot
    unlocked = await evaluate_achievements(db, interaction.user.id, last_claim=result)

    await view.refresh()
    await view.build()
    await interaction.response.edit_message(view=view)

    rarity = QUEST_RARITIES.get(result["rarity"], QUEST_RARITIES["common"])
    em = Embed(color=rarity["color"])
    em.set_author(
        name=await view.ctx.tr(
            "cogs.eco.quests.claim.author",
            user_name=interaction.user.display_name,
        ),
        icon_url=interaction.user.display_avatar.url,
    )
    em.title = f"{rarity_emoji(result['rarity'])} {result['template']['name']}"
    em.description = await view.ctx.tr(
        "cogs.eco.quests.claim.description",
        rarity_name=rarity["name"],
        slot_label=slot_label(slot),
    )

    em.add_field(
        name=await view.ctx.tr("cogs.eco.quests.claim.reward_field"),
        value=f"```ansi\n\x1b[1;32m+{fmt_money(result['money'])}\x1b[0m\n```",
        inline=True,
    )
    em.add_field(
        name=await view.ctx.tr("cogs.eco.quests.claim.xp_field"),
        value=f"```\n+{result['xp']}\n```",
        inline=True,
    )
    em.add_field(
        name=await view.ctx.tr("cogs.eco.quests.claim.streak_field"),
        value="```\n"
        + await view.ctx.tr(
            "cogs.eco.quests.claim.streak_value",
            count=bumped["current"],
        )
        + "\n```",
        inline=True,
    )
    if result.get("scroll_drop"):
        em.add_field(
            name=await view.ctx.tr("cogs.eco.quests.claim.bonus_drop_field"),
            value=await view.ctx.tr("cogs.eco.quests.claim.bonus_drop_value"),
            inline=False,
        )
    if unlocked:
        ach_lines = "\n".join(f"{a['emoji']} **{a['name']}** — {a['desc']}" for a in unlocked)
        em.add_field(
            name=await view.ctx.tr("cogs.eco.quests.claim.achievement_field"),
            value=ach_lines,
            inline=False,
        )
    try:
        await interaction.followup.send(embed=em, ephemeral=True)
    except Exception:
        pass


async def handle_abandon(
    cog,
    interaction: discord.Interaction,
    view: QuestPanelView,
    slot: str,
    quest_id: str,
):
    ok = await abandon_quest_slot(cog.bot.db, interaction.user.id, slot, quest_id)
    if not ok:
        return await interaction.response.send_message(
            await view.ctx.tr("cogs.eco.quests.abandon.failed"),
            ephemeral=True,
        )
    await view.refresh()
    await view.build()
    await interaction.response.edit_message(view=view)


async def reroll_slot(
    db,
    user_id: int,
    slot: str,
    *,
    use_mystery: bool = False,
) -> bool:
    rows = await list_quest_slots(db, user_id, slot)
    unclaimed = [r for r in rows if r["claimed_at"] is None and not r["completed"]]
    if not unclaimed:
        return False

    target = unclaimed[0]
    await abandon_quest_slot(db, user_id, slot, target["quest_id"])
    pool = QUEST_TEMPLATES
    if use_mystery:
        pool = [q for q in QUEST_TEMPLATES if q["rarity"] == "legendary"] or QUEST_TEMPLATES
    await ensure_quest_slot(db, user_id, slot, pool=pool)
    return True


async def render_quest_panel(
    cog,
    ctx: Context,
):
    db = cog.bot.db
    blessing = await get_active_blessing(db, ctx.author.id)
    has_blessing = blessing is not None

    slot_data: dict = {}
    slot_data[QUEST_DAILY_SLOT] = await ensure_quest_slot(db, ctx.author.id, QUEST_DAILY_SLOT)
    slot_data[QUEST_WEEKLY_SLOT] = await ensure_quest_slot(db, ctx.author.id, QUEST_WEEKLY_SLOT)
    slot_data[QUEST_SPECIAL_SLOT] = await ensure_quest_slot(db, ctx.author.id, QUEST_SPECIAL_SLOT)
    if has_blessing:
        blessed_pool = [q for q in QUEST_TEMPLATES if q["rarity"] in ("epic", "legendary")]
        slot_data[QUEST_BLESSED_SLOT] = await ensure_quest_slot(
            db,
            ctx.author.id,
            QUEST_BLESSED_SLOT,
            pool=blessed_pool,
        )
    streak = await get_quest_streak(db, ctx.author.id)

    view = QuestPanelView(cog, ctx, slot_data, streak, has_blessing)
    await view.build()
    view.message = await ctx.send(view=view)


async def _format_quest_view(
    ctx: Context,
    tpl: dict,
    *,
    progress: Optional[int] = None,
    expires_at=None,
    completed: bool = False,
    claimed: bool = False,
    streak_bonus: float = 1.0,
) -> Embed:
    rarity = QUEST_RARITIES.get(tpl["rarity"], QUEST_RARITIES["common"])
    money, xp = quest_reward(tpl)
    money = int(money * streak_bonus)
    xp = int(xp * streak_bonus)
    target = int(tpl["target"])

    em = Embed(color=rarity["color"])
    em.set_author(
        name=await ctx.tr("cogs.eco.quests.details.author"),
    )
    em.title = f"{rarity_emoji(tpl['rarity'])} {tpl['name']}"

    desc_lines = [
        tpl["description"].replace("{target}", f"{target:,}"),
        "",
    ]
    if progress is not None:
        bar = format_progress_bar(int(progress), target, length=14)
        desc_lines.append(f"{bar} **{int(progress):,}/{target:,}**")
    if completed and not claimed:
        desc_lines.append(await ctx.tr("cogs.eco.quests.details.ready_to_claim"))
    elif claimed:
        desc_lines.append(await ctx.tr("cogs.eco.quests.details.already_claimed"))
    if expires_at is not None:
        ts = expires_at
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        desc_lines.append(
            await ctx.tr(
                "cogs.eco.quests.details.expires",
                timestamp=int(ts.timestamp()),
            )
        )
    em.description = "\n".join(desc_lines)

    em.add_field(
        name=await ctx.tr("cogs.eco.quests.details.rarity_field"),
        value=f"```\n{rarity['name']}\n```",
        inline=True,
    )
    em.add_field(
        name=await ctx.tr("cogs.eco.quests.details.objective_field"),
        value=f"```\n{tpl['type']}\n```",
        inline=True,
    )
    em.add_field(
        name=await ctx.tr("cogs.eco.quests.details.target_field"),
        value=f"```\n{target:,}\n```",
        inline=True,
    )
    em.add_field(
        name=await ctx.tr("cogs.eco.quests.details.reward_field"),
        value=f"```\n{fmt_money(money)}\n```",
        inline=True,
    )
    em.add_field(
        name=await ctx.tr("cogs.eco.quests.details.xp_field"),
        value=f"```\n+{xp}\n```",
        inline=True,
    )
    em.add_field(
        name=await ctx.tr("cogs.eco.quests.details.slot_field"),
        value=f"```\n{slot_label(slot_for_template(tpl))}\n```",
        inline=True,
    )
    if streak_bonus > 1.0:
        em.set_footer(
            text=await ctx.tr(
                "cogs.eco.quests.details.streak_bonus_footer",
                bonus_percent=int((streak_bonus - 1) * 100),
            )
        )
    return em


async def render_quest_view(
    cog,
    ctx: Context,
    quest_id: str,
):
    tpl = quest_template(quest_id.lower())
    if not tpl:
        suggestions = ", ".join(
            f"`{q['id']}`"
            for q in QUEST_TEMPLATES
            if quest_id.lower() in q["id"] or quest_id.lower() in q["name"].lower()
        )[:1500]
        if suggestions:
            return await ctx.warn(
                await ctx.tr(
                    "cogs.eco.quests.view.not_found_suggestions",
                    quest_id=quest_id,
                    suggestions=suggestions,
                )
            )
        return await ctx.warn(
            await ctx.tr(
                "cogs.eco.quests.view.not_found",
                quest_id=quest_id,
            )
        )

    db = cog.bot.db
    row = await db.fetchrow(
        """
        SELECT * FROM economy.user_quest_slots
        WHERE user_id = $1 AND quest_id = $2
        ORDER BY rolled_at DESC
        LIMIT 1
        """,
        ctx.author.id,
        tpl["id"],
    )
    streak = await get_quest_streak(db, ctx.author.id)
    streak_bonus = quest_streak_multiplier(streak["current"])

    if row:
        em = await _format_quest_view(
            ctx,
            tpl,
            progress=int(row["progress"]),
            expires_at=row["expires_at"],
            completed=row["completed"],
            claimed=row["claimed_at"] is not None,
            streak_bonus=streak_bonus,
        )
    else:
        em = await _format_quest_view(ctx, tpl, streak_bonus=streak_bonus)
        em.set_footer(text="Not in any of your slots right now — appears via `,quest`.")
    await ctx.send(embed=em)


async def render_quest_list(
    ctx: Context,
):
    by_rarity: dict = {"common": [], "rare": [], "epic": [], "legendary": []}
    for q in QUEST_TEMPLATES:
        by_rarity.setdefault(q["rarity"], []).append(q)

    em = Embed(color=COLORS.NEUTRAL)
    em.set_author(name=await ctx.tr("cogs.eco.quests.list.author"))
    em.description = await ctx.tr("cogs.eco.quests.list.description")

    for rarity_key in ("common", "rare", "epic", "legendary"):
        bucket = by_rarity.get(rarity_key, [])
        if not bucket:
            continue
        rarity = QUEST_RARITIES.get(rarity_key, {})
        lines = [f"{rarity_emoji(rarity_key)} `{q['id']}` — {q['name']}" for q in bucket]
        em.add_field(
            name=await ctx.tr(
                "cogs.eco.quests.list.rarity_header",
                rarity_name=rarity.get("name", rarity_key.title()),
                count=len(bucket),
            ),
            value="\n".join(lines)[:1024],
            inline=False,
        )
    await ctx.send(embed=em)


async def render_server_quest(
    cog,
    ctx: Context,
):
    if not ctx.guild:
        return await ctx.warn(await ctx.tr("cogs.eco.quests.server.guild_only"))
    db = cog.bot.db
    await end_expired_server_quests(db, ctx.guild.id)
    active = await get_active_server_quest(db, ctx.guild.id)
    if not active:
        return await ctx.neutral(
            await ctx.tr(
                "cogs.eco.quests.server.no_active",
                prefix=ctx.prefix,
            )
        )

    tpl = server_quest_template(active["quest_id"])
    if not tpl:
        return await ctx.warn(await ctx.tr("cogs.eco.quests.server.data_missing"))

    progress = int(active["progress"])
    target = int(active["target"])
    bar = format_progress_bar(progress, target, length=14)
    ends_at = active["expires_at"]
    if ends_at.tzinfo is None:
        ends_at = ends_at.replace(tzinfo=timezone.utc)

    contributions = await get_server_quest_contributions(db, active["id"], limit=10)

    em = Embed(color=COLORS.NEUTRAL)
    em.set_author(
        name=await ctx.tr(
            "cogs.eco.quests.server.author",
            guild_name=ctx.guild.name,
        ),
        icon_url=ctx.guild.icon.url if ctx.guild.icon else None,
    )
    em.title = await ctx.tr(
        "cogs.eco.quests.server.title",
        quest_name=tpl["name"],
    )
    em.description = (
        tpl["description"].replace("{target}", f"{target:,}")
        + f"\n\n{bar} **{progress:,}/{target:,}**\n"
        f"Ends <t:{int(ends_at.timestamp())}:R>"
    )

    rewards = tpl.get("rewards", {})
    em.add_field(
        name=await ctx.tr("cogs.eco.quests.server.top_contributor_field"),
        value=f"```\n{fmt_money(rewards.get('top', 0))}\n```",
        inline=True,
    )
    em.add_field(
        name=await ctx.tr("cogs.eco.quests.server.participation_field"),
        value=f"```\n{fmt_money(rewards.get('participate', 0))}\n```",
        inline=True,
    )
    em.add_field(
        name=await ctx.tr("cogs.eco.quests.server.contributors_field"),
        value=f"```\n{len(contributions)}\n```",
        inline=True,
    )

    if contributions:
        lines = []
        for i, c in enumerate(contributions):
            name = await resolve_username(cog.bot, c["user_id"])
            lines.append(f"`#{i + 1}` **{name}** — {c['contribution']:,}")
        em.add_field(
            name=await ctx.tr("cogs.eco.quests.server.top_contributors_field"),
            value="\n".join(lines)[:1024],
            inline=False,
        )

    await ctx.send(embed=em)


async def render_coop_list(
    cog,
    ctx: Context,
):
    db = cog.bot.db
    rows = await db.fetch(
        """
        SELECT * FROM economy.coop_quests
        WHERE host_id = $1 OR partner_id = $1
        ORDER BY started_at DESC
        LIMIT 20
        """,
        ctx.author.id,
    )
    if not rows:
        return await ctx.neutral(
            f"No co-op quests yet. Start one with `{ctx.clean_prefix}quest coop invite (member) (quest_id)`."
        )

    em = Embed(color=COLORS.NEUTRAL)
    em.set_author(
        name=await ctx.tr(
            "cogs.eco.quests.coop.author",
            user_name=ctx.author.display_name,
        ),
        icon_url=ctx.author.display_avatar.url,
    )

    active_lines: list = []
    ready_lines: list = []
    invited_lines: list = []
    for r in rows:
        tpl = quest_template(r["quest_id"])
        if not tpl:
            continue
        other_id = r["partner_id"] if r["host_id"] == ctx.author.id else r["host_id"]
        role = "host" if r["host_id"] == ctx.author.id else "partner"
        progress = int(r["progress"])
        target = int(tpl["target"])
        bar = format_progress_bar(progress, target, length=8)
        already_claimed = (
            r["claimed_host"] if r["host_id"] == ctx.author.id else r["claimed_partner"]
        )
        line = (
            f"`#{r['id']}` **{tpl['name']}** with <@{other_id}> *(you: {role})*\n"
            f"-# {bar} {progress:,}/{target:,}"
        )
        if not r["accepted"] and r["host_id"] == ctx.author.id:
            invited_lines.append(line + " · awaiting accept")
        elif not r["accepted"] and r["partner_id"] == ctx.author.id:
            invited_lines.append(line + " · accept with `,quest coop accept #" + str(r["id"]) + "`")
        elif r["completed"] and not already_claimed:
            ready_lines.append(line + " · 🟢 ready to claim")
        elif not r["completed"]:
            active_lines.append(line)

    if invited_lines:
        em.add_field(
            name=await ctx.tr("cogs.eco.quests.coop.invitations_field"),
            value="\n".join(invited_lines)[:1024],
            inline=False,
        )
    if ready_lines:
        em.add_field(
            name=await ctx.tr("cogs.eco.quests.coop.ready_field"),
            value="\n".join(ready_lines)[:1024],
            inline=False,
        )
    if active_lines:
        em.add_field(
            name=await ctx.tr("cogs.eco.quests.coop.progress_field"),
            value="\n".join(active_lines)[:1024],
            inline=False,
        )
    if not invited_lines and not ready_lines and not active_lines:
        em.description = await ctx.tr("cogs.eco.quests.coop.empty")
    await ctx.send(embed=em)
