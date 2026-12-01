# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations
from contextlib import suppress

from cogs.economy.modules._header import *
from cogs.economy.helpers import grant_lab_energy
from cogs.economy.modules._base import BaseEcoMixin
from cogs.economy.modules.earn.runner import (
    EARN_REGISTRY,
    EarnSpec,
    WANTED_MAX,
    apply_jail,
    build_earn_embed,
    bump_wanted,
    clear_jail,
    emoji_for,
    get_wanted,
    jail_status,
    roll_crit,
    run_earn,
    update_streak,
    wanted_modifiers,
    weighted_pick,
)
from cogs.economy.modules.earn.heist import (
    HEIST_SCENARIOS,
    HeistLobbyView,
    HeistMixin,
)
from cogs.economy.modules.earn.achievements import (
    ACHIEVEMENTS,
    check_balance_milestones,
    check_counter_milestone,
    check_streak_milestone,
    get_counter,
    get_unlocked,
    grant,
    increment_counter,
)

ROB_COOLDOWN_VICTIM_S = 5 * 60
ROB_MIN_VICTIM_WALLET = 100
ROB_SUCCESS_RATE = 0.55
ROB_FAIL_FINE_LO = 50
ROB_FAIL_FINE_HI = 200
ROB_FAIL_JAIL_CHANCE = 0.20
ROB_FAIL_JAIL_MIN = 25
ROB_FAIL_JAIL_MAX = 75
ROB_BAIL_BASE = 7_500
WORK_BASE_XP = 10


class EarnMixin(HeistMixin, BaseEcoMixin):
    @command(name="hunt", description="Go hunting for animals.")
    async def hunt(self, ctx: Context):
        await run_earn(ctx, self.bot, "hunt", spec=EARN_REGISTRY["hunt"])

    @command(name="fish", description="Cast your line and catch fish.", aliases=["f"])
    async def fish(self, ctx: Context):
        await run_earn(ctx, self.bot, "fish", spec=EARN_REGISTRY["fish"])

    @command(name="mine", description="Mine for ores and gems.")
    async def mine(self, ctx: Context):
        await run_earn(ctx, self.bot, "mine", spec=EARN_REGISTRY["mine"])

    @command(name="forage", description="Forage for herbs and berries.")
    async def forage(self, ctx: Context):
        await run_earn(ctx, self.bot, "forage", spec=EARN_REGISTRY["forage"])

    @command(name="dig", description="Dig around for hidden items.")
    async def dig(self, ctx: Context):
        await run_earn(ctx, self.bot, "dig", spec=EARN_REGISTRY["dig"])

    @command(name="chop", description="Chop trees for wood.")
    async def chop(self, ctx: Context):
        await run_earn(ctx, self.bot, "chop", spec=EARN_REGISTRY["chop"])

    @command(name="beg", description="Beg for some loose change.")
    async def beg(self, ctx: Context):
        await run_earn(ctx, self.bot, "beg", spec=EARN_REGISTRY["beg"])

    @command(name="search", description="Search around for spare change.")
    async def search(self, ctx: Context):
        await run_earn(ctx, self.bot, "search", spec=EARN_REGISTRY["search"])

    @command(name="loot", description="Open a random loot box.")
    async def loot(self, ctx: Context):
        await run_earn(ctx, self.bot, "loot", spec=EARN_REGISTRY["loot"])

    @command(name="explore", description="Explore mysterious locations.")
    async def explore(self, ctx: Context):
        await run_earn(ctx, self.bot, "explore", spec=EARN_REGISTRY["explore"])

    @command(name="harvest", description="Harvest crops from your garden.")
    async def harvest(self, ctx: Context):
        await run_earn(ctx, self.bot, "harvest", spec=EARN_REGISTRY["harvest"])

    @command(name="craft", description="Craft items and sell them.")
    async def craft(self, ctx: Context):
        await run_earn(ctx, self.bot, "craft", spec=EARN_REGISTRY["craft"])

    @command(name="scavenge", description="Scavenge for electronic parts.")
    async def scavenge(self, ctx: Context):
        await run_earn(ctx, self.bot, "scavenge", spec=EARN_REGISTRY["scavenge"])

    @command(name="patrol", description="Patrol the streets for reward.")
    async def patrol(self, ctx: Context):
        await run_earn(ctx, self.bot, "patrol", spec=EARN_REGISTRY["patrol"])

    @command(name="treasure", description="Go on a treasure hunt.")
    async def treasure(self, ctx: Context):
        await run_earn(ctx, self.bot, "treasure", spec=EARN_REGISTRY["treasure"])

    @command(name="adventure", description="Go on an adventure.")
    async def adventure(self, ctx: Context):
        await run_earn(ctx, self.bot, "adventure", spec=EARN_REGISTRY["adventure"])

    @command(name="crime", description="Commit a crime. High risk, high reward.")
    async def crime(self, ctx: Context):
        await run_earn(ctx, self.bot, "crime", spec=EARN_REGISTRY["crime"])

    @command(name="pickpocket", description="Pickpocket a random NPC. Risky!")
    async def pickpocket(self, ctx: Context):
        await run_earn(ctx, self.bot, "pickpocket", spec=EARN_REGISTRY["pickpocket"])

    @command(
        name="work",
        description="Work a shift. Earnings stack in pending salary, claim with collect.",
        aliases=["w"],
    )
    async def work(self, ctx: Context):
        db = self.bot.db
        await ensure_account(db, ctx.author.id)

        jail = await jail_status(db, ctx.author.id)
        if jail:
            until_unix = int(jail["jailed_until"].timestamp())
            return await ctx.warn(
                await ctx.tr(
                    "cogs.eco.work.in_jail",
                    until_unix=until_unix,
                    bail_amount=int(jail["bail_amount"]),
                    prefix=ctx.prefix,
                )
            )

        cd = await check_cooldown(db, ctx.author.id, "work")
        if cd is not None:
            next_unix = int(datetime.now(timezone.utc).timestamp()) + cd
            return await ctx.warn(await ctx.tr("cogs.eco.work.cooldown", next_unix=next_unix))

        scenarios = WORK_SCENARIOS
        acc = await db.fetchrow(
            "SELECT job, job_shifts FROM economy.users WHERE user_id = $1",
            ctx.author.id,
        )
        job_shifts = int((acc["job_shifts"] if acc else 0) or 0)
        if acc and acc["job"]:
            job_data = JOBS.get(acc["job"])
            if job_data:
                scenarios = [
                    (
                        f"{job_data['emoji']} {job_data['description']}",
                        job_data["salary_min"],
                        job_data["salary_max"],
                    )
                ]

        if job_shifts >= 200:
            promotion_multi = 1.5
            promotion_tier = "Tier 3 (+50%)"
        elif job_shifts >= 50:
            promotion_multi = 1.2
            promotion_tier = "Tier 2 (+20%)"
        else:
            promotion_multi = 1.0
            promotion_tier = None

        scenario = weighted_pick(scenarios)
        lo, hi = int(scenario[1]), int(scenario[2])
        base = random.randint(lo, hi)

        boost_multi = await get_earning_multiplier(db, ctx.author.id, "work")
        streak, streak_multi = await update_streak(db, ctx.author.id)
        crit_multi, crit_label, crit_color = await roll_crit(db, ctx.author.id)
        total_multi = boost_multi * streak_multi * crit_multi * promotion_multi
        earned = max(0, int(base * total_multi))

        await db.execute(
            "UPDATE economy.users SET pending_salary = pending_salary + $1, job_shifts = job_shifts + 1 WHERE user_id = $2",
            earned,
            ctx.author.id,
        )
        try:
            await db.execute(
                "INSERT INTO economy.transactions (user_id, type, amount, currency, description) VALUES ($1, 'work_pending', $2, 'aura', $3)",
                ctx.author.id,
                earned,
                f"work: {scenario[0]}",
            )
        except Exception:
            log.exception("transaction insert failed for work pending")
        await set_cooldown(db, ctx.author.id, "work")
        await add_xp(db, ctx.author.id, WORK_BASE_XP)
        await update_quest_progress(db, ctx.author.id, "earn", earned)
        await update_quest_progress(db, ctx.author.id, "unique_earn")

        spec = EarnSpec("work", scenarios, "💼")
        cd_left = await check_cooldown(db, ctx.author.id, "work")
        extra_lines = [
            f"-# {EMOJIS.CONTEXT.ARROW} Added to **pending salary** — claim with `collect`."
        ]
        new_shifts = job_shifts + 1
        if promotion_tier:
            extra_lines.insert(0, f"💼 **Promotion: {promotion_tier}** • {new_shifts} shifts")
        elif new_shifts < 50:
            extra_lines.insert(0, f"-# Shifts toward promotion: **{new_shifts}/50**")
        elif new_shifts < 200:
            extra_lines.insert(0, f"-# Shifts toward Tier 3: **{new_shifts}/200**")
        energy_lines = await grant_lab_energy(db, ctx.author.id, random.randint(15, 20), 0.15)
        extra_lines.extend(energy_lines)

        em = await build_earn_embed(
            ctx,
            spec=spec,
            title_text=scenario[0],
            earned=earned,
            streak=streak,
            multi_total=total_multi,
            crit_label=crit_label,
            crit_color=crit_color,
            cooldown_seconds=cd_left,
            extra_lines=extra_lines,
        )
        await ctx.send(embed=em)

    @command(
        name="rob",
        description="Attempt to rob another user.",
        brief="@zecroyn",
    )
    async def rob(self, ctx: Context, member: discord.Member):
        db = self.bot.db
        if member.id == ctx.author.id:
            return await ctx.warn(await ctx.tr("cogs.eco.rob.cant_rob_self"))
        if member.bot:
            return await ctx.warn(await ctx.tr("cogs.eco.rob.cant_rob_bot"))

        await ensure_account(db, ctx.author.id)
        await ensure_account(db, member.id)

        jail = await jail_status(db, ctx.author.id)
        if jail:
            until_unix = int(jail["jailed_until"].timestamp())
            return await ctx.warn(
                await ctx.tr(
                    "cogs.eco.rob.in_jail",
                    until_unix=until_unix,
                    prefix=ctx.prefix,
                )
            )

        cd = await check_cooldown(db, ctx.author.id, "rob")
        if cd is not None:
            next_unix = int(datetime.now(timezone.utc).timestamp()) + cd
            return await ctx.warn(await ctx.tr("cogs.eco.rob.cooldown", next_unix=next_unix))

        victim_row = await db.fetchrow(
            "SELECT wallet, last_robbed_at FROM economy.users WHERE user_id = $1",
            member.id,
        )
        if victim_row and victim_row["last_robbed_at"]:
            since = (datetime.now(timezone.utc) - victim_row["last_robbed_at"]).total_seconds()
            if since < ROB_COOLDOWN_VICTIM_S:
                next_unix = int(datetime.now(timezone.utc).timestamp()) + (
                    ROB_COOLDOWN_VICTIM_S - int(since)
                )
                return await ctx.warn(
                    await ctx.tr(
                        "cogs.eco.rob.victim_cooldown",
                        victim_name=member.display_name,
                        next_unix=next_unix,
                    )
                )

        if await has_active_boost(db, member.id, "rob_shield"):
            await set_cooldown(db, ctx.author.id, "rob")
            return await ctx.warn(
                f"{EMOJIS.ECONOMY.SHIELD} "
                + await ctx.tr(
                    "cogs.eco.rob.shield_active",
                    victim_name=member.display_name,
                )
            )

        if not victim_row or int(victim_row["wallet"] or 0) < ROB_MIN_VICTIM_WALLET:
            return await ctx.warn(
                await ctx.tr(
                    "cogs.eco.rob.victim_too_poor",
                    victim_name=member.display_name,
                    min_wallet=ROB_MIN_VICTIM_WALLET,
                )
            )

        await set_cooldown(db, ctx.author.id, "rob")
        spec = EarnSpec("rob", [], "🔫")
        cd_left = await check_cooldown(db, ctx.author.id, "rob")

        wanted = await get_wanted(db, ctx.author.id)
        mods = wanted_modifiers(wanted) if wanted else None
        success_rate = ROB_SUCCESS_RATE
        if mods:
            success_rate *= mods["success_mult"]

        if random.random() < success_rate:
            wallet = int(victim_row["wallet"])
            if wallet >= 10_000_000:
                stolen = random.randint(wallet // 100, wallet // 20)
                max_cap = random.randint(100_000_000, 150_000_000)
                stolen = min(max_cap, stolen)
            else:
                stolen = random.randint(wallet // 20, wallet // 5)
            stolen = max(50, stolen)
            crit_multi, crit_label, crit_color = await roll_crit(db, ctx.author.id)
            stolen = max(1, int(stolen * crit_multi))
            removed = await remove_currency(db, member.id, stolen)
            if not removed:
                stolen = 0
            else:
                await add_currency(db, ctx.author.id, stolen)
            await db.execute(
                "UPDATE economy.users SET last_robbed_at = NOW() WHERE user_id = $1",
                member.id,
            )
            try:
                await db.execute(
                    "INSERT INTO economy.transactions (user_id, type, amount, currency, description, counterparty_id) VALUES ($1, 'rob', $2, 'aura', $3, $4)",
                    ctx.author.id,
                    stolen,
                    f"Robbed {member.id}",
                    member.id,
                )
                await db.execute(
                    "INSERT INTO economy.transactions (user_id, type, amount, currency, description, counterparty_id) VALUES ($1, 'robbed', $2, 'aura', $3, $4)",
                    member.id,
                    -stolen,
                    f"Robbed by {ctx.author.id}",
                    ctx.author.id,
                )
            except Exception:
                log.exception("transaction insert failed for rob")
            await update_quest_progress(db, ctx.author.id, "rob_success")
            await add_xp(db, ctx.author.id, 10)
            streak, streak_multi = await update_streak(db, ctx.author.id)
            try:
                seen = await db.fetchval(
                    """SELECT 1 FROM economy.transactions
                       WHERE user_id = $1 AND type = 'rob' AND counterparty_id = $2
                       LIMIT 1""",
                    ctx.author.id,
                    member.id,
                )
                if not seen:
                    await increment_counter(db, ctx.author.id, "rob_unique_victims")
                    await check_counter_milestone(
                        db, ctx.author.id, "rob_unique_victims", notify_channel=ctx.channel
                    )
            except Exception:
                log.exception("rob achievement hook failed")
            energy_lines = await grant_lab_energy(db, ctx.author.id, random.randint(15, 20), 0.05)
            em = await build_earn_embed(
                ctx,
                spec=spec,
                title_text=await ctx.tr(
                    "cogs.eco.rob.success_title",
                    victim_name=member.display_name,
                ),
                earned=stolen,
                streak=streak,
                multi_total=crit_multi,
                crit_label=crit_label,
                crit_color=crit_color,
                cooldown_seconds=cd_left,
                extra_lines=energy_lines,
            )
            return await ctx.send(embed=em)

        fine = random.randint(ROB_FAIL_FINE_LO, ROB_FAIL_FINE_HI)
        if mods:
            fine = int(fine * mods["fine_mult"])
        await remove_currency(db, ctx.author.id, fine)
        try:
            await db.execute(
                "INSERT INTO economy.transactions (user_id, type, amount, currency, description, counterparty_id) VALUES ($1, 'fine', $2, 'aura', $3, $4)",
                ctx.author.id,
                -fine,
                f"rob: failed against {member.id}",
                member.id,
            )
        except Exception:
            log.exception("transaction insert failed for rob fine")

        extra: list[str] = []
        new_wanted = await bump_wanted(db, ctx.author.id, by=1)
        if new_wanted >= 1:
            extra.append(f"🚨 **Wanted Level: {new_wanted}/{WANTED_MAX}**")
        if random.random() < ROB_FAIL_JAIL_CHANCE:
            minutes = random.randint(ROB_FAIL_JAIL_MIN, ROB_FAIL_JAIL_MAX)
            if mods:
                minutes = int(minutes * mods["jail_mult"])
            bail = ROB_BAIL_BASE + minutes * 150
            if mods:
                bail = int(bail * mods["bail_mult"])
            await apply_jail(
                db,
                ctx.author.id,
                minutes=minutes,
                bail=bail,
                reason=f"rob: failed against {member.id}",
            )
            extra.append(
                f"🔒 **JAILED for {minutes} min!** Bail: **${bail:,}** • use `{ctx.prefix}bail` to pay."
            )
            try:
                await increment_counter(db, ctx.author.id, "jailings")
                await grant(db, ctx.author.id, "first_jail", notify_channel=ctx.channel)
                await check_counter_milestone(
                    db, ctx.author.id, "jailings", notify_channel=ctx.channel
                )
            except Exception:
                log.exception("rob jail achievement hook failed")

        energy_lines = await grant_lab_energy(db, ctx.author.id, random.randint(5, 10), 0.0)
        extra.extend(energy_lines)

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
            fail_text=await ctx.tr(
                "cogs.eco.rob.caught",
                victim_mention=member.mention,
                fine=fine,
            ),
            cooldown_seconds=cd_left,
            extra_lines=extra,
        )
        await ctx.send(embed=em)

    @command(
        name="prison",
        description="Check your prison status.",
        aliases=["cell", "sentence"],
    )
    async def prison(self, ctx: Context):
        db = self.bot.db
        jail = await jail_status(db, ctx.author.id)
        if not jail:
            return await ctx.neutral(await ctx.tr("cogs.eco.prison.not_jailed"))
        until_unix = int(jail["jailed_until"].timestamp())
        em = Embed(color=COLORS.WARN)
        em.set_author(
            name=f"{ctx.author.display_name} — Behind Bars",
            icon_url=getattr(ctx.author.display_avatar, "url", None),
        )
        em.description = f"🔒 **{jail.get('jail_reason') or 'Locked up.'}**\n\n" + await ctx.tr(
            "cogs.eco.prison.status",
            until_unix=until_unix,
            bail_amount=int(jail["bail_amount"]),
            prefix=ctx.prefix,
            author_name=ctx.author.name,
        )
        await ctx.send(embed=em)

    @command(
        name="bail",
        description="Pay bail to get out of jail (or bail out a friend).",
        brief="@zecroyn",
    )
    async def bail(self, ctx: Context, member: Optional[discord.Member] = None):
        db = self.bot.db
        target = member or ctx.author
        await ensure_account(db, ctx.author.id)
        await ensure_account(db, target.id)

        jail = await jail_status(db, target.id)
        if not jail:
            if target.id == ctx.author.id:
                return await ctx.warn(await ctx.tr("cogs.eco.bail.not_jailed_self"))
            return await ctx.warn(
                await ctx.tr(
                    "cogs.eco.bail.not_jailed_other",
                    target_name=target.display_name,
                )
            )

        bail_amt = int(jail["bail_amount"])
        ok = await remove_currency(db, ctx.author.id, bail_amt)
        if not ok:
            return await ctx.warn(
                await ctx.tr("cogs.eco.bail.insufficient_funds", bail_amt=bail_amt)
            )

        await clear_jail(db, target.id)
        try:
            await db.execute(
                "INSERT INTO economy.transactions (user_id, type, amount, currency, description, counterparty_id) VALUES ($1, 'bail', $2, 'aura', $3, $4)",
                ctx.author.id,
                -bail_amt,
                f"Bailed {target.id}" if target.id != ctx.author.id else "Self-bail",
                target.id if target.id != ctx.author.id else None,
            )
        except Exception:
            log.exception("transaction insert failed for bail")

        if target.id == ctx.author.id:
            return await ctx.approve(
                "🔓 " + await ctx.tr("cogs.eco.bail.self_bail", bail_amt=bail_amt)
            )

        await ctx.approve(
            "🔓 "
            + await ctx.tr(
                "cogs.eco.bail.other_bail",
                target_mention=target.mention,
                bail_amt=bail_amt,
            )
        )
        try:
            await increment_counter(db, ctx.author.id, "bails_given")
            await check_counter_milestone(
                db, ctx.author.id, "bails_given", notify_channel=ctx.channel
            )
        except Exception:
            log.exception("achievement hook (bail) failed")
        try:
            em = Embed(color=COLORS.APPROVE)
            em.set_author(
                name="You've been bailed out!",
                icon_url=getattr(target.display_avatar, "url", None),
            )
            em.description = await ctx.tr(
                "cogs.eco.bail.dm_bailed",
                payer_mention=ctx.author.mention,
                bail_amt=bail_amt,
            )
            await target.send(embed=em)
        except discord.Forbidden:
            pass
        except Exception:
            log.exception("bail DM failed")

    @command(
        name="achievements",
        description="View your unlocked achievements.",
        aliases=["badges"],
    )
    async def achievements(self, ctx: Context):

        db = self.bot.db
        with suppress(Exception):
            await check_balance_milestones(db, ctx.author.id, notify_channel=ctx.channel, ctx=ctx)
            row = await db.fetchrow(
                "SELECT daily_streak FROM economy.users WHERE user_id = $1", ctx.author.id
            )
            if row and row["daily_streak"]:
                await check_streak_milestone(
                    db, ctx.author.id, int(row["daily_streak"]), notify_channel=ctx.channel, ctx=ctx
                )

        unlocked = await get_unlocked(db, ctx.author.id)
        unlocked_eco = {a for a in unlocked if a in ACHIEVEMENTS}

        em = Embed(color=COLORS.NEUTRAL)
        em.set_author(
            name=f"{ctx.author.display_name} — Achievements",
            icon_url=getattr(ctx.author.display_avatar, "url", None),
        )
        em.add_field(
            name="Unlocked",
            value="```\n"
            + await ctx.tr(
                "cogs.eco.achievements.progress",
                unlocked_count=len(unlocked_eco),
                total_count=len(ACHIEVEMENTS),
                unlocked=len(unlocked_eco),
                total=len(ACHIEVEMENTS),
            )
            + "\n```",
            inline=True,
        )
        total_money = sum(ACHIEVEMENTS[a].reward_money for a in unlocked_eco)
        total_xp = sum(ACHIEVEMENTS[a].reward_xp for a in unlocked_eco)
        em.add_field(name="Reward Earned", value=f"```\n${total_money:,}\n```", inline=True)
        em.add_field(name="XP Earned", value=f"```\n+{total_xp:,}\n```", inline=True)

        approve = EMOJIS.CONTEXT.APPROVE or "✅"
        deny = EMOJIS.CONTEXT.DENY or "❌"
        unlocked_lines = []
        locked_lines = []
        for ach in ACHIEVEMENTS.values():
            if ach.id in unlocked_eco:
                unlocked_lines.append(f"{approve} **{ach.name}** — {ach.description}")
            else:
                progress = ""
                if ach.counter_key and ach.counter_target:
                    cur = await get_counter(db, ctx.author.id, ach.counter_key)
                    progress = f" `({min(cur, ach.counter_target)}/{ach.counter_target})`"
                locked_lines.append(f"{deny} **{ach.name}** — {ach.description}{progress}")

        sections = []
        if unlocked_lines:
            sections.append(
                await ctx.tr("cogs.eco.achievements.section_earned") + "\n".join(unlocked_lines)
            )
        if locked_lines:
            sections.append(
                await ctx.tr("cogs.eco.achievements.section_locked") + "\n".join(locked_lines)
            )
        em.description = "\n\n".join(sections)[:4096]
        await ctx.send(embed=em)

    @command(
        name="wanted",
        description="Check your wanted level.",
    )
    async def wanted(self, ctx: Context):
        db = self.bot.db
        level = await get_wanted(db, ctx.author.id)
        em = Embed(color=COLORS.WARN if level >= 3 else COLORS.NEUTRAL)
        em.set_author(
            name=f"{ctx.author.display_name} — Wanted Level",
            icon_url=getattr(ctx.author.display_avatar, "url", None),
        )
        stars = "⭐" * level + "☆" * (WANTED_MAX - level)
        mods = wanted_modifiers(level)
        em.description = (
            f"**Level:** {stars} ({level}/{WANTED_MAX})\n\n"
            f"**Effects on crime / rob / pickpocket:**\n"
            f"• Success rate: x{mods['success_mult']:.2f}\n"
            f"• Fine: x{mods['fine_mult']:.2f}\n"
            f"• Jail duration: x{mods['jail_mult']:.2f}\n"
            f"• Bail cost: x{mods['bail_mult']:.2f}\n\n"
            f"-# Decays by **1 level per hour** of staying clean."
        )
        await ctx.send(embed=em)

    @command(
        name="heist",
        description="Start a multi-player heist. Crew up, split the score.",
    )
    async def heist(self, ctx: Context):
        db = self.bot.db
        await ensure_account(db, ctx.author.id)

        existing = await jail_status(db, ctx.author.id)
        if existing:
            return await ctx.warn(await ctx.tr("cogs.eco.heist.leader_in_jail"))

        cd = await check_cooldown(db, ctx.author.id, "heist")
        if cd is not None:
            next_unix = int(datetime.now(timezone.utc).timestamp()) + cd
            return await ctx.warn(await ctx.tr("cogs.eco.heist.cooldown", next_unix=next_unix))

        scenario = random.choice(HEIST_SCENARIOS)
        text, lo, hi, base_rate, buy_in, mn, mx = scenario

        bal = await get_balance(db, ctx.author.id)
        if bal["wallet"] < buy_in:
            return await ctx.warn(await ctx.tr("cogs.eco.heist.insufficient_funds", buy_in=buy_in))

        ok = await remove_currency(db, ctx.author.id, buy_in)
        if not ok:
            return await ctx.warn(await ctx.tr("cogs.eco.heist.lock_failed"))

        ends_at = datetime.now(timezone.utc) + timedelta(seconds=60)
        row = await db.fetchrow(
            """
            INSERT INTO economy.heists (crime_type, leader_id, channel_id, ends_at)
            VALUES ($1, $2, $3, $4) RETURNING id
            """,
            text,
            ctx.author.id,
            ctx.channel.id,
            ends_at,
        )
        heist_id = int(row["id"])
        await db.execute(
            "INSERT INTO economy.heist_members (heist_id, user_id) VALUES ($1, $2)",
            heist_id,
            ctx.author.id,
        )
        await set_cooldown(db, ctx.author.id, "heist")

        view = HeistLobbyView(self, ctx, scenario, heist_id)
        em = await self.build_lobby_embed(ctx, scenario, heist_id, view.members, view.lobby_end_at)
        msg = await ctx.send(embed=em, view=view)
        view.message = msg
        await db.execute(
            "UPDATE economy.heists SET message_id = $1 WHERE id = $2",
            msg.id,
            heist_id,
        )
        view.start_countdown()
