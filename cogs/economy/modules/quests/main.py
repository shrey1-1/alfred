# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

from cogs.economy.modules._header import *
from cogs.economy.modules._base import BaseEcoMixin
from bot.slug.compat import get_eco_multiplier
from cogs.economy.modules.quests.helpers import (
    QuestPanelView,
    handle_claim,
    handle_abandon,
    reroll_slot,
    render_quest_panel,
    render_quest_view,
    render_quest_list,
    render_server_quest,
    render_coop_list,
    resolve_username,
    medal,
    slot_label,
    rarity_emoji,
    format_progress_bar,
)


class QuestsMixin(BaseEcoMixin):
    @hybrid_group(
        name="job",
        description="View available jobs or your current job.",
        brief="job",
        invoke_without_command=True,
    )
    async def job(
        self,
        ctx: Context,
    ):
        db = self.bot.db
        acc = await ensure_account(db, ctx.author.id)
        level = level_from_xp(acc["xp"])
        if acc.get("job"):
            job_data = JOBS.get(acc["job"])
            if job_data:
                em = Embed(color=COLORS.NEUTRAL)
                em.set_author(name=ctx.author.display_name, icon_url=ctx.author.display_avatar.url)
                em.description = await ctx.tr(
                    "cogs.eco.quests.job.current_job",
                    job_emoji=job_data["emoji"],
                    job_name=job_data["name"],
                    job_description=job_data["description"],
                    salary_min=f"{job_data['salary_min']:,}",
                    salary_max=f"{job_data['salary_max']:,}",
                )
                return await ctx.send(embed=em)
        lines = []
        for job_id, jd in JOBS.items():
            locked = level < jd["level_req"]
            lock_icon = E.WORK if locked else E.CASH
            lines.append(
                f"{lock_icon} {jd['emoji']} **{jd['name']}**\n"
                f"-# **{E.SALARY} {jd['salary_min']:,} – {jd['salary_max']:,} dallars**\n"
                f"-# **{jd['level_req']}x required**"
                f"-# `{job_id}`"
            )
        em = Embed(color=COLORS.NEUTRAL)
        em.set_author(name=await ctx.tr("cogs.eco.quests.job.available_jobs_author"))
        em.description = (
            "\n\n".join(lines)
            + f"\n\n> "
            + await ctx.tr("cogs.eco.quests.job.available_jobs_description", level=level)
        )
        await ctx.send(embed=em)

    @job.command(
        name="apply",
        description="Apply for a job.",
        brief="developer",
    )
    async def job_apply(
        self,
        ctx: Context,
        job_id: str,
    ):
        db = self.bot.db
        job_id = job_id.lower()
        jd = JOBS.get(job_id)
        if not jd:
            return await ctx.warn(
                await ctx.tr("cogs.eco.quests.job.apply.not_found", job_id=job_id)
            )
        acc = await ensure_account(db, ctx.author.id)
        level = level_from_xp(acc["xp"])
        if level < jd["level_req"]:
            return await ctx.warn(
                await ctx.tr(
                    "cogs.eco.quests.job.apply.level_required",
                    required_level=jd["level_req"],
                    level=level,
                    job_name=jd["name"],
                )
            )
        await db.execute(
            "UPDATE economy.users SET job = $1, job_shifts = 0 WHERE user_id = $2",
            job_id,
            ctx.author.id,
        )
        await ctx.approve(
            await ctx.tr(
                "cogs.eco.quests.job.apply.success", job_name=jd["name"], job_emoji=jd["emoji"]
            )
        )

    @job.command(
        name="quit",
        description="Quit your current job.",
        brief="quit",
        aliases=["resign"],
    )
    async def job_quit(
        self,
        ctx: Context,
    ):
        db = self.bot.db
        acc = await ensure_account(db, ctx.author.id)
        if not acc.get("job"):
            return await ctx.warn(await ctx.tr("cogs.eco.quests.job.quit.no_job"))
        job_data = JOBS.get(acc["job"], {})
        await db.execute(
            "UPDATE economy.users SET job = NULL, job_shifts = 0 WHERE user_id = $1", ctx.author.id
        )
        await ctx.approve(
            await ctx.tr(
                "cogs.eco.quests.job.quit.success", job_name=job_data.get("name", "your job")
            )
        )

    @hybrid_group(
        name="quest",
        description="View and manage your active quests.",
        invoke_without_command=True,
    )
    async def quest(
        self,
        ctx: Context,
    ):
        await ensure_account(self.bot.db, ctx.author.id)
        await render_quest_panel(self, ctx)

    @quest.command(
        name="panel",
        aliases=["open"],
        description="Open the quest panel (same as `,quest`).",
    )
    async def quest_panel(
        self,
        ctx: Context,
    ):
        await ensure_account(self.bot.db, ctx.author.id)
        await render_quest_panel(self, ctx)

    @quest.command(
        name="view",
        aliases=["info"],
        description="View details on a specific quest by id.",
        brief="earn_500",
    )
    async def quest_view(
        self,
        ctx: Context,
        quest_id: str,
    ):
        await ensure_account(self.bot.db, ctx.author.id)
        await render_quest_view(self, ctx, quest_id)

    @quest.command(
        name="list",
        aliases=["all", "browse"],
        description="List every quest id grouped by rarity.",
    )
    async def quest_list(
        self,
        ctx: Context,
    ):
        await render_quest_list(ctx)

    @quest.command(
        name="reroll",
        description="Use a quest scroll to re-roll a daily/weekly/special quest.",
        brief="daily",
    )
    async def quest_reroll(
        self,
        ctx: Context,
        slot: str = "daily",
    ):
        slot = slot.lower()
        valid = (QUEST_DAILY_SLOT, QUEST_WEEKLY_SLOT, QUEST_SPECIAL_SLOT)
        if slot not in valid:
            return await ctx.warn(
                await ctx.tr("cogs.eco.quests.reroll.invalid_slot", slots=" · ".join(valid))
            )
        db = self.bot.db
        rows = await list_quest_slots(db, ctx.author.id, slot)
        unclaimed = [r for r in rows if r["claimed_at"] is None and not r["completed"]]
        if not unclaimed:
            return await ctx.warn(await ctx.tr("cogs.eco.quests.reroll.no_quests"))

        inv = await get_inventory(db, ctx.author.id)
        scrolls = next((i for i in inv if i["item_id"] == "quest_scroll"), None)
        mystery = next((i for i in inv if i["item_id"] == "mystery_scroll"), None)

        from bot.slug.compat import get_user_tier, TIER_APEX
        from datetime import date as _date

        free_apex = False
        if await get_user_tier(self.bot, ctx.author.id) == TIER_APEX:
            today = _date.today()
            used = (
                await db.fetchval(
                    "SELECT count FROM economy.apex_quest_rerolls WHERE user_id = $1 AND day = $2",
                    ctx.author.id,
                    today,
                )
                or 0
            )
            if int(used) < 3:
                free_apex = True
                await db.execute(
                    """INSERT INTO economy.apex_quest_rerolls (user_id, day, count) VALUES ($1, $2, 1)
                       ON CONFLICT (user_id, day) DO UPDATE SET count = economy.apex_quest_rerolls.count + 1""",
                    ctx.author.id,
                    today,
                )

        if not free_apex and not scrolls and not mystery:
            return await ctx.warn(await ctx.tr("cogs.eco.quests.reroll.need_scroll"))

        use_mystery = (not free_apex) and (mystery is not None)
        if not free_apex:
            if use_mystery:
                await remove_from_inventory(db, ctx.author.id, "mystery_scroll", 1)
            else:
                await remove_from_inventory(db, ctx.author.id, "quest_scroll", 1)

        await reroll_slot(db, ctx.author.id, slot, use_mystery=use_mystery)
        await ctx.approve(
            await ctx.tr(
                "cogs.eco.quests.reroll.success",
                scroll_type="🪄 Legendary" if use_mystery else "📜",
                slot=slot_label(slot),
            )
        )

    @quest.command(
        name="achievements",
        aliases=["achievement", "ach"],
        description="View your unlocked achievements.",
    )
    async def quest_achievements(
        self,
        ctx: Context,
        member: Optional[discord.Member] = None,
    ):
        target = member or ctx.author
        db = self.bot.db
        rows = await get_user_achievements(db, target.id)
        unlocked_ids = {r["achievement_id"] for r in rows}

        em = Embed(color=COLORS.NEUTRAL)
        em.set_author(
            name=await ctx.tr("cogs.eco.quests.achievements.author", user_name=target.display_name),
            icon_url=target.display_avatar.url,
        )
        em.description = await ctx.tr(
            "cogs.eco.quests.achievements.description",
            unlocked=len(unlocked_ids),
            total=len(ACHIEVEMENTS),
        )

        unlocked_lines: list = []
        locked_lines: list = []
        for a in ACHIEVEMENTS:
            if a["id"] in unlocked_ids:
                unlocked_lines.append(f"{a['emoji']} **{a['name']}** — {a['desc']}")
            else:
                locked_lines.append(f"🔒 *{a['name']}* — {a['desc']}")
        if unlocked_lines:
            em.add_field(
                name=await ctx.tr(
                    "cogs.eco.quests.achievements.unlocked_field", count=len(unlocked_lines)
                ),
                value="\n".join(unlocked_lines)[:1024],
                inline=False,
            )
        if locked_lines:
            em.add_field(
                name=await ctx.tr(
                    "cogs.eco.quests.achievements.locked_field", count=len(locked_lines)
                ),
                value="\n".join(locked_lines)[:1024],
                inline=False,
            )
        await ctx.send(embed=em)

    @quest.command(
        name="leaderboard",
        aliases=["lb", "top"],
        description="See who's claimed the most quests.",
    )
    async def quest_leaderboard(
        self,
        ctx: Context,
    ):
        db = self.bot.db
        all_time = await get_quest_leaderboard(db, limit=10)
        this_month = await get_quest_leaderboard(db, limit=10, period_days=30)

        em = Embed(color=COLORS.NEUTRAL)
        em.set_author(
            name=await ctx.tr("cogs.eco.quests.leaderboard.author"),
            icon_url=ctx.guild.icon.url if ctx.guild and ctx.guild.icon else None,
        )

        if all_time:
            lines = []
            for i, r in enumerate(all_time):
                name = await resolve_username(self.bot, r["user_id"])
                lines.append(
                    f"{medal(i)} **{name}** — {r['claims']} claim{'s' if r['claims'] != 1 else ''}"
                )
            em.add_field(
                name=await ctx.tr("cogs.eco.quests.leaderboard.alltime_field"),
                value="\n".join(lines)[:1024],
                inline=False,
            )
        else:
            em.add_field(
                name=await ctx.tr("cogs.eco.quests.leaderboard.alltime_field"),
                value=await ctx.tr("cogs.eco.quests.leaderboard.alltime_empty"),
                inline=False,
            )

        if this_month:
            lines = []
            for i, r in enumerate(this_month):
                name = await resolve_username(self.bot, r["user_id"])
                lines.append(
                    f"{medal(i)} **{name}** — {r['claims']} claim{'s' if r['claims'] != 1 else ''}"
                )
            em.add_field(
                name=await ctx.tr("cogs.eco.quests.leaderboard.month_field"),
                value="\n".join(lines)[:1024],
                inline=False,
            )

        await ctx.send(embed=em)

    @quest.group(
        name="server",
        aliases=["srv", "guild"],
        description="Manage server-wide quests.",
        invoke_without_command=True,
    )
    async def quest_server(
        self,
        ctx: Context,
    ):
        await render_server_quest(self, ctx)

    @quest_server.command(
        name="info",
        aliases=["status", "view"],
        description="Show the active server quest progress.",
    )
    async def quest_server_info(
        self,
        ctx: Context,
    ):
        await render_server_quest(self, ctx)

    @quest_server.command(
        name="start",
        description="(Admin) Start a server-wide quest.",
        brief="server_earn_500k",
    )
    @FakePerms("manage_guild")
    async def quest_server_start(
        self,
        ctx: Context,
        quest_id: Optional[str] = None,
    ):
        if not ctx.guild:
            return await ctx.warn(await ctx.tr("cogs.eco.quests.server.guild_only"))
        db = self.bot.db
        existing = await get_active_server_quest(db, ctx.guild.id)
        if existing:
            return await ctx.warn(
                await ctx.tr("cogs.eco.quests.server.already_active", prefix=ctx.prefix)
            )

        if quest_id is None:
            tpl = random.choice(SERVER_QUEST_POOL)
            quest_id = tpl["id"]
        elif not server_quest_template(quest_id):
            available = ", ".join(f"`{q['id']}`" for q in SERVER_QUEST_POOL)
            return await ctx.warn(
                await ctx.tr("cogs.eco.quests.server.start.unknown", available=available)
            )

        row = await start_server_quest(db, ctx.guild.id, quest_id, channel_id=ctx.channel.id)
        if not row:
            return await ctx.warn(await ctx.tr("cogs.eco.quests.server.start.failed"))
        tpl = server_quest_template(row["quest_id"])
        await ctx.approve(
            await ctx.tr(
                "cogs.eco.quests.server.start.success",
                quest_name=tpl["name"],
                target=f"{int(row['target']):,}",
                prefix=ctx.prefix,
            )
        )

    @quest_server.command(
        name="end",
        description="(Admin) End the active server quest and pay out rewards.",
    )
    @FakePerms("manage_guild")
    async def quest_server_end(
        self,
        ctx: Context,
    ):
        if not ctx.guild:
            return await ctx.warn(await ctx.tr("cogs.eco.quests.server.end.guild_only"))
        db = self.bot.db
        active = await get_active_server_quest(db, ctx.guild.id)
        if not active:
            return await ctx.warn(await ctx.tr("cogs.eco.quests.server.end.no_active"))
        tpl = server_quest_template(active["quest_id"])
        rewards = tpl.get("rewards", {}) if tpl else {}

        contributions = await get_server_quest_contributions(db, active["id"], limit=1000)
        target = int(active["target"])
        progress = int(active["progress"])
        success = progress >= target

        paid = []
        if success and contributions:
            top_user_id = contributions[0]["user_id"]
            top_reward = int(rewards.get("top", 0))
            participate = int(rewards.get("participate", 0))
            for c in contributions:
                cut = top_reward if c["user_id"] == top_user_id else participate
                if cut > 0:
                    await add_currency(db, c["user_id"], cut)
                    await db.execute(
                        """
                        INSERT INTO economy.transactions (user_id, type, amount, currency, description)
                        VALUES ($1, 'quest_server', $2, 'aura', $3)
                        """,
                        c["user_id"],
                        cut,
                        f"server quest: {tpl['name']}",
                    )
                    paid.append((c["user_id"], cut))
                    await unlock_achievement(db, c["user_id"], "server_1")

        await db.execute(
            "UPDATE economy.server_quests SET ended = TRUE WHERE id = $1",
            active["id"],
        )

        if success:
            await ctx.approve(
                await ctx.tr(
                    "cogs.eco.quests.server.end.complete",
                    quest_name=tpl["name"],
                    count=len(paid),
                )
            )
        else:
            await ctx.neutral(
                await ctx.tr(
                    "cogs.eco.quests.server.end.incomplete",
                    quest_name=tpl["name"],
                    progress=f"{progress:,}",
                    target=f"{target:,}",
                )
            )

    @quest.group(
        name="coop",
        aliases=["co", "friend"],
        description="Co-op quests with a friend.",
        invoke_without_command=True,
    )
    async def quest_coop(
        self,
        ctx: Context,
    ):
        await render_coop_list(self, ctx)

    @quest_coop.command(
        name="list",
        description="List your co-op quests.",
    )
    async def quest_coop_list(
        self,
        ctx: Context,
    ):
        await render_coop_list(self, ctx)

    @quest_coop.command(
        name="invite",
        description="Invite a friend to a co-op quest.",
        brief="@wanderer earn_5000",
    )
    async def quest_coop_invite(
        self,
        ctx: Context,
        member: discord.Member,
        quest_id: str,
    ):
        if member.bot:
            return await ctx.warn(await ctx.tr("cogs.eco.quests.coop.invite.no_bots"))
        if member.id == ctx.author.id:
            return await ctx.warn(await ctx.tr("cogs.eco.quests.coop.invite.not_self"))
        tpl = quest_template(quest_id.lower())
        if not tpl:
            available = ", ".join(
                f"`{q['id']}`" for q in QUEST_TEMPLATES if q["rarity"] in ("common", "rare")
            )
            return await ctx.warn(
                await ctx.tr(
                    "cogs.eco.quests.coop.invite.unknown_quest", available=available[:1500]
                )
            )
        db = self.bot.db
        await ensure_account(db, member.id)
        row = await start_coop_quest(
            db,
            host_id=ctx.author.id,
            partner_id=member.id,
            quest_id=quest_id.lower(),
        )
        if not row:
            return await ctx.warn(await ctx.tr("cogs.eco.quests.coop.invite.failed"))
        await ctx.approve(
            await ctx.tr(
                "cogs.eco.quests.coop.invite.success",
                member=member.mention,
                quest_name=tpl["name"],
                coop_id=row["id"],
                prefix=ctx.prefix,
            )
        )

    @quest_coop.command(
        name="accept",
        description="Accept a co-op quest invitation by ID.",
        brief="42",
    )
    async def quest_coop_accept(
        self,
        ctx: Context,
        coop_id: int,
    ):
        ok = await accept_coop_quest(self.bot.db, coop_id, ctx.author.id)
        if not ok:
            return await ctx.warn(await ctx.tr("cogs.eco.quests.coop.accept.failed"))
        await ctx.approve(await ctx.tr("cogs.eco.quests.coop.accept.success", coop_id=coop_id))

    @quest_coop.command(
        name="claim",
        description="Claim your co-op quest reward by ID.",
        brief="42",
    )
    async def quest_coop_claim(
        self,
        ctx: Context,
        coop_id: int,
    ):
        result = await claim_coop_quest(self.bot.db, coop_id, ctx.author.id)
        if not result:
            return await ctx.warn(await ctx.tr("cogs.eco.quests.coop.claim.failed"))
        await unlock_achievement(self.bot.db, ctx.author.id, "coop_1")
        em = Embed(color=COLORS.APPROVE)
        em.set_author(
            name=await ctx.tr(
                "cogs.eco.quests.coop.claim.author", user_name=ctx.author.display_name
            ),
            icon_url=ctx.author.display_avatar.url,
        )
        em.title = await ctx.tr(
            "cogs.eco.quests.coop.claim.title", quest_name=result["template"]["name"]
        )
        em.description = await ctx.tr("cogs.eco.quests.coop.claim.description")
        em.add_field(
            name=await ctx.tr("cogs.eco.quests.coop.claim.reward_field"),
            value=f"```ansi\n\x1b[1;32m+{fmt_money(result['money'])}\x1b[0m\n```",
            inline=True,
        )
        em.add_field(
            name=await ctx.tr("cogs.eco.quests.coop.claim.xp_field"),
            value=f"```\n+{result['xp']}\n```",
            inline=True,
        )
        await ctx.send(embed=em)

    @command(
        name="daily",
        description="Claim your daily reward.",
        brief="daily",
    )
    async def daily(
        self,
        ctx: Context,
    ):
        db = self.bot.db
        acc = await ensure_account(db, ctx.author.id)
        if acc["last_daily"]:
            diff = datetime.now(timezone.utc) - acc["last_daily"].replace(tzinfo=timezone.utc)
            if diff.total_seconds() < 86400:
                next_claim = acc["last_daily"].replace(tzinfo=timezone.utc) + timedelta(days=1)
                return await ctx.warn(
                    await ctx.tr(
                        "cogs.eco.quests.daily.cooldown",
                        next_time=f"<t:{int(next_claim.timestamp())}:R>",
                    )
                )
            streak = acc["daily_streak"] + 1 if diff.total_seconds() < 172800 else 1
        else:
            streak = 1
        base = 500
        streak_bonus = min(streak * 50, 500)
        total = base + streak_bonus

        await add_currency(db, ctx.author.id, total)
        try:
            await db.execute(
                "INSERT INTO economy.transactions (user_id, type, amount, currency, description) VALUES ($1, 'daily', $2, 'money', $3)",
                ctx.author.id,
                total,
                f"daily: streak {streak}",
            )
        except Exception:
            pass

        await add_xp(db, ctx.author.id, 25)
        await db.execute(
            "UPDATE economy.users SET last_daily = NOW(), daily_streak = $2 WHERE user_id = $1",
            ctx.author.id,
            streak,
        )
        await update_quest_progress(db, ctx.author.id, "daily")
        next_dt = datetime.now(timezone.utc) + timedelta(days=1)
        flame = " 🔥" if streak >= 3 else ""
        em = Embed(color=COLORS.APPROVE)
        em.set_author(
            name=await ctx.tr("cogs.eco.quests.daily.author", user_name=ctx.author.display_name),
            icon_url=getattr(ctx.author.display_avatar, "url", None),
        )
        em.description = await ctx.tr(
            "cogs.eco.quests.daily.description",
            base_reward=fmt_money(base),
            streak_bonus=fmt_money(streak_bonus),
            next_time=f"<t:{int(next_dt.timestamp())}:R>",
        )
        em.add_field(
            name=await ctx.tr("cogs.eco.quests.daily.money_field"),
            value=f"```diff\n+ ${total:,}\n```",
            inline=True,
        )
        em.add_field(
            name=await ctx.tr("cogs.eco.quests.daily.streak_field"),
            value=f"```\n{streak}{flame}\n```",
            inline=True,
        )
        em.add_field(
            name=await ctx.tr("cogs.eco.quests.daily.xp_field"),
            value=f"```diff\n+ 25\n```",
            inline=True,
        )
        em.timestamp = next_dt
        await ctx.send(embed=em)

    @command(
        name="weekly",
        description="Claim your weekly reward.",
        brief="weekly",
    )
    async def weekly(
        self,
        ctx: Context,
    ):
        db = self.bot.db
        acc = await ensure_account(db, ctx.author.id)
        if acc.get("last_weekly"):
            diff = datetime.now(timezone.utc) - acc["last_weekly"].replace(tzinfo=timezone.utc)
            if diff.total_seconds() < 7 * 86400:
                next_claim = acc["last_weekly"].replace(tzinfo=timezone.utc) + timedelta(days=7)
                return await ctx.warn(
                    await ctx.tr(
                        "cogs.eco.quests.weekly.cooldown",
                        next_time=f"<t:{int(next_claim.timestamp())}:R>",
                    )
                )

        money_reward = 5000
        xp_reward = 100
        multiplier = await get_eco_multiplier(self.bot, ctx.author.id)
        money_reward = int(money_reward * multiplier)
        await add_currency(db, ctx.author.id, money_reward)
        try:
            await db.execute(
                "INSERT INTO economy.transactions (user_id, type, amount, currency, description) VALUES ($1, 'weekly', $2, 'money', $3)",
                ctx.author.id,
                money_reward,
                "weekly reward",
            )
        except Exception:
            pass

        await add_xp(db, ctx.author.id, xp_reward)
        await db.execute(
            "UPDATE economy.users SET last_weekly = NOW() WHERE user_id = $1", ctx.author.id
        )
        next_dt = datetime.now(timezone.utc) + timedelta(days=7)
        em = Embed(color=COLORS.APPROVE)
        em.set_author(
            name=await ctx.tr("cogs.eco.quests.weekly.author", user_name=ctx.author.display_name),
            icon_url=getattr(ctx.author.display_avatar, "url", None),
        )
        em.description = await ctx.tr(
            "cogs.eco.quests.weekly.description",
            next_time=f"<t:{int(next_dt.timestamp())}:R>",
        )
        em.add_field(
            name=await ctx.tr("cogs.eco.quests.weekly.money_field"),
            value=f"```diff\n+ ${money_reward:,}\n```",
            inline=True,
        )
        em.add_field(
            name=await ctx.tr("cogs.eco.quests.weekly.xp_field"),
            value=f"```diff\n+ {xp_reward}\n```",
            inline=True,
        )
        em.timestamp = next_dt
        await ctx.send(embed=em)

    @command(
        name="monthly",
        description="Claim your monthly reward.",
        brief="monthly",
    )
    async def monthly(
        self,
        ctx: Context,
    ):
        db = self.bot.db
        acc = await ensure_account(db, ctx.author.id)
        if acc.get("last_month"):
            diff = datetime.now(timezone.utc) - acc["last_month"].replace(tzinfo=timezone.utc)
            if diff.total_seconds() < 30 * 86400:
                next_claim = acc["last_month"].replace(tzinfo=timezone.utc) + timedelta(days=30)
                return await ctx.warn(
                    await ctx.tr(
                        "cogs.eco.quests.monthly.cooldown",
                        next_time=f"<t:{int(next_claim.timestamp())}:R>",
                    )
                )

        money_reward = 15000
        xp_reward = 300
        multiplier = await get_eco_multiplier(self.bot, ctx.author.id)
        money_reward = int(money_reward * multiplier)
        await add_currency(db, ctx.author.id, money_reward)
        try:
            await db.execute(
                "INSERT INTO economy.transactions (user_id, type, amount, currency, description) VALUES ($1, 'monthly', $2, 'money', $3)",
                ctx.author.id,
                money_reward,
                "monthly reward",
            )
        except Exception:
            pass

        await add_xp(db, ctx.author.id, xp_reward)
        await db.execute(
            "UPDATE economy.users SET last_month = NOW() WHERE user_id = $1", ctx.author.id
        )
        next_dt = datetime.now(timezone.utc) + timedelta(days=30)
        em = Embed(color=COLORS.APPROVE)
        em.set_author(
            name=await ctx.tr("cogs.eco.quests.monthly.author", user_name=ctx.author.display_name),
            icon_url=getattr(ctx.author.display_avatar, "url", None),
        )
        em.description = await ctx.tr(
            "cogs.eco.quests.monthly.description",
            next_time=f"<t:{int(next_dt.timestamp())}:R>",
        )
        em.add_field(
            name=await ctx.tr("cogs.eco.quests.monthly.money_field"),
            value=f"```diff\n+ ${money_reward:,}\n```",
            inline=True,
        )
        em.add_field(
            name=await ctx.tr("cogs.eco.quests.monthly.xp_field"),
            value=f"```diff\n+ {xp_reward}\n```",
            inline=True,
        )
        em.timestamp = next_dt
        await ctx.send(embed=em)
