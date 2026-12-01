# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations
from contextlib import suppress

from cogs.economy.modules._header import *
from cogs.economy.modules._base import BaseEcoMixin
from bot.slug.compat import get_eco_multiplier, get_user_tier, TIER_APEX
from cogs.economy.modules.earn.achievements import (
    check_streak_milestone,
    check_balance_milestones,
)


DAILY_BASE = 1000
DAILY_PER_STREAK = 1000
DAILY_MAX = 10_000
DAILY_XP = 100
DAILY_RESET_AFTER_HOURS = 36
DAILY_COOLDOWN_HOURS = 22
APEX_STREAK_GRACE_HOURS = 60


def _daily_amount(streak: int) -> int:
    return min(DAILY_MAX, DAILY_BASE + max(0, streak - 1) * DAILY_PER_STREAK)


class DailyMixin(BaseEcoMixin):
    @command(
        name="daily",
        description="Claim your daily reward — streak grows it up to $10,000.",
    )
    async def daily(self, ctx: Context):
        db = self.bot.db
        await ensure_account(db, ctx.author.id)
        row = await db.fetchrow(
            "SELECT last_daily, daily_streak FROM economy.users WHERE user_id = $1",
            ctx.author.id,
        )
        now = datetime.now(timezone.utc)
        last = row["last_daily"] if row else None
        if last and last.tzinfo is None:
            last = last.replace(tzinfo=timezone.utc)

        if last:
            elapsed = (now - last).total_seconds()
            if elapsed < DAILY_COOLDOWN_HOURS * 3600:
                next_ts = int((last + timedelta(hours=DAILY_COOLDOWN_HOURS)).timestamp())
                em = Embed(color=COLORS.WARN)
                em.set_author(
                    name=ctx.author.display_name,
                    icon_url=getattr(ctx.author.display_avatar, "url", None),
                )
                em.description = await ctx.tr(
                    "cogs.eco.daily.cooldown_msg",
                    emoji=EMOJIS.CONTEXT.COOLDOWN or "⏰",
                    next_ts=next_ts,
                    streak=int(row["daily_streak"] or 0),
                )
                return await ctx.send(embed=em)

        prev_streak = int((row["daily_streak"] if row else 0) or 0)
        is_apex = await get_user_tier(self.bot, ctx.author.id) == TIER_APEX
        reset_window = APEX_STREAK_GRACE_HOURS if is_apex else DAILY_RESET_AFTER_HOURS
        if last and (now - last).total_seconds() <= reset_window * 3600:
            new_streak = prev_streak + 1
            broken = False
        else:
            new_streak = 1
            broken = prev_streak > 0 and last is not None

        amount = _daily_amount(new_streak)
        multiplier = await get_eco_multiplier(self.bot, ctx.author.id)
        amount = int(amount * multiplier)
        await add_currency(db, ctx.author.id, amount)
        await add_xp(db, ctx.author.id, DAILY_XP)
        await db.execute(
            "UPDATE economy.users SET last_daily = $1, daily_streak = $2 WHERE user_id = $3",
            now,
            new_streak,
            ctx.author.id,
        )
        try:
            await db.execute(
                "INSERT INTO economy.transactions (user_id, type, amount, currency, description) VALUES ($1, 'daily', $2, 'aura', $3)",
                ctx.author.id,
                amount,
                f"daily streak {new_streak}",
            )
        except Exception:
            log.exception("transaction insert failed for daily")

        with suppress(Exception):
            await check_streak_milestone(
                db, ctx.author.id, new_streak, notify_channel=ctx.channel, ctx=ctx
            )
            await check_balance_milestones(db, ctx.author.id, notify_channel=ctx.channel, ctx=ctx)

        next_ts = int((now + timedelta(hours=DAILY_COOLDOWN_HOURS)).timestamp())
        cash_e = EMOJIS.ECONOMY.CASH or "💵"
        money_e = EMOJIS.ECONOMY.MONEY or "💰"
        daily_e = EMOJIS.ECONOMY.DAILY or "📅"
        levelup_e = EMOJIS.ECONOMY.LEVEL_UP or "✨"

        em = Embed(color=COLORS.APPROVE)
        em.set_author(
            name=f"{ctx.author.display_name} · Daily reward",
            icon_url=getattr(ctx.author.display_avatar, "url", None),
        )
        em.title = await ctx.tr("cogs.eco.daily.title", daily_e=daily_e)
        approve_e = EMOJIS.CONTEXT.APPROVE or "✅"
        desc_lines = [await ctx.tr("cogs.eco.daily.success_msg", emoji=approve_e)]
        if broken:
            desc_lines.append(await ctx.tr("cogs.eco.daily.streak_broken"))
        em.description = "\n\n".join(desc_lines)

        em.add_field(
            name=await ctx.tr("cogs.eco.daily.field_reward", cash_e=cash_e),
            value=f"```ansi\n\x1b[1;32m+${amount:,}\x1b[0m\n```",
            inline=True,
        )
        flame = "🔥" if new_streak >= 3 else ""
        streak_text = await ctx.tr(
            "cogs.eco.daily.streak_display",
            new_streak=new_streak,
            plural="s" if new_streak != 1 else "",
            flame=flame,
        )
        em.add_field(
            name=await ctx.tr("cogs.eco.daily.field_streak", daily_e=daily_e),
            value=f"```\n{streak_text}\n```",
            inline=True,
        )
        em.add_field(
            name=await ctx.tr("cogs.eco.daily.field_xp", levelup_e=levelup_e),
            value=f"```\n+{DAILY_XP}\n```",
            inline=True,
        )
        if amount < DAILY_MAX:
            next_amount = _daily_amount(new_streak + 1)
            em.add_field(
                name=await ctx.tr("cogs.eco.daily.field_tomorrow", money_e=money_e),
                value=await ctx.tr("cogs.eco.daily.next_amount", amount=f"{next_amount:,}"),
                inline=True,
            )
        else:
            em.add_field(
                name=await ctx.tr("cogs.eco.daily.field_max", money_e=money_e),
                value=await ctx.tr("cogs.eco.daily.max_reached", amount=f"{DAILY_MAX:,}"),
                inline=True,
            )
        em.add_field(
            name=await ctx.tr(
                "cogs.eco.daily.field_next_claim", cooldown_e=EMOJIS.CONTEXT.COOLDOWN or "⏰"
            ),
            value=f"<t:{next_ts}:R>",
            inline=True,
        )
        em.set_footer(text=await ctx.tr("cogs.eco.daily.footer"))
        await ctx.send(embed=em)
