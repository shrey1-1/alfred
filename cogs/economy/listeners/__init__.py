# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
"""Background tasks for the economy cog."""

from __future__ import annotations

import asyncio

import discord

from bot.slug.compat import COLORS, EMOJIS
from bot.slug.compat import log
from bot.slug.compat import Embed
from bot.slug.compat import tr, resolve_locale
from cogs.economy.helpers import fmt_money


VOTE_REWARD = 50_000
REMINDER_INTERVAL_S = 60


async def reminder_loop(bot) -> None:
    """Tick every minute and DM eligible users about expired vote cooldowns."""
    await bot.wait_until_ready()
    while not bot.is_closed():
        try:
            await dispatch_reminders(bot)
        except Exception:
            log.exception("reminder loop tick failed")
        await asyncio.sleep(REMINDER_INTERVAL_S)


async def dispatch_reminders(bot) -> None:
    db = bot.db
    rows = await db.fetch(
        """
        SELECT u.user_id, u.last_vote_claim, vr.last_sent
        FROM economy.users u
        JOIN economy.vote_reminders vr ON u.user_id = vr.user_id
        WHERE vr.enabled = TRUE
          AND u.last_vote_claim IS NOT NULL
          AND EXTRACT(EPOCH FROM (NOW() - u.last_vote_claim)) >= 43200
          AND (vr.last_sent IS NULL OR EXTRACT(EPOCH FROM (NOW() - vr.last_sent)) >= 43200)
        """
    )
    for row in rows:
        user_id = row["user_id"]
        user = bot.get_user(user_id)
        if user is None:
            try:
                user = await bot.fetch_user(user_id)
                await bot.asset_cache.cache_user(user)
                bot.user_cache.put(user)
            except Exception:
                continue

        try:
            locale = await resolve_locale(bot, user_id=user_id)
            em = Embed(color=COLORS.NEUTRAL)
            em.set_author(
                name=await tr("cogs.eco.listeners.vote_reminder_title", locale=locale),
                icon_url=user.display_avatar.url,
            )
            em.description = await tr(
                "cogs.eco.listeners.vote_reminder_body",
                locale=locale,
                bot_id=bot.user.id,
                reward=fmt_money(VOTE_REWARD),
            )
            await user.send(embed=em)
            await db.execute(
                "UPDATE economy.vote_reminders SET last_sent = NOW() WHERE user_id = $1",
                user_id,
            )
        except discord.Forbidden:
            await db.execute(
                "UPDATE economy.vote_reminders SET enabled = FALSE WHERE user_id = $1",
                user_id,
            )
        except Exception:
            log.exception("vote reminder DM failed for user_id=%s", user_id)
