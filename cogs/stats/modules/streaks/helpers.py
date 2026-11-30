# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from discord import (
    AllowedMentions,
    Forbidden,
    HTTPException,
    Message,
)

from .models import StreakConfig, StreakMessageMode, StreakProgress


def utc_today():
    return datetime.now(timezone.utc).date()


async def fetch_streak_config(
    db: Any,
    guild_id: int,
) -> Optional[StreakConfig]:
    record = await db.fetchrow(
        """SELECT enabled, daily_threshold, unlock_requirement,
                  announcement_channel_id, message_mode, embed_code
           FROM statistics.streak_configs
           WHERE guild_id = $1""",
        guild_id,
    )
    if not record:
        return None
    return StreakConfig.from_record(guild_id, record)


_DEFAULT_STREAK_SCRIPT = (
    "🔥 {user.mention} continued their streak: **{streak.current} {streak.day_word}**!"
    "{streak.reward_text}"
)


async def send_streak_notice(
    bot: Any,
    message: Message,
    config: StreakConfig,
    *,
    extras: Optional[dict] = None,
) -> None:
    if config.message_mode is StreakMessageMode.NONE:
        return

    if config.message_mode is StreakMessageMode.DM:
        destination = message.author
    elif config.message_mode is StreakMessageMode.CHANNEL:
        destination = (
            message.guild.get_channel(config.announcement_channel_id)
            if config.announcement_channel_id
            else None
        ) or message.channel
    else:
        destination = message.channel

    from bot.slug.parser.embeds import resolve_embed_references
    from bot.slug.parser.TagScript.script import Script

    code = config.embed_code or _DEFAULT_STREAK_SCRIPT
    try:
        code = await resolve_embed_references(bot, message.guild.id, code)
        script = Script(code, [(message.author, "target"), (message.author, "user")], extras=extras)
        await script.send(
            destination,
            member=message.author,
            allowed_mentions=AllowedMentions(
                everyone=False,
                users=True,
                roles=False,
                replied_user=False,
            ),
        )
    except (Forbidden, HTTPException, AttributeError):
        pass


async def process_streak_message(bot: Any, message: Message) -> None:
    config = await fetch_streak_config(bot.db, message.guild.id)
    if not config or not config.enabled:
        return

    progress_record = await bot.db.fetchrow(
        """INSERT INTO statistics.streak_members
               (guild_id, user_id, total_messages, daily_messages,
                daily_date, unlocked)
           VALUES ($1, $2, 1, 1, CURRENT_DATE, $3)
           ON CONFLICT (guild_id, user_id) DO UPDATE SET
               total_messages = statistics.streak_members.total_messages + 1,
               daily_messages = CASE
                   WHEN statistics.streak_members.daily_date = CURRENT_DATE
                   THEN statistics.streak_members.daily_messages + 1
                   ELSE 1
               END,
               daily_date = CURRENT_DATE,
               unlocked = statistics.streak_members.unlocked
                   OR statistics.streak_members.total_messages + 1 >= $4
           RETURNING current_streak, longest_streak, daily_messages,
                     last_qualified, unlocked""",
        message.guild.id,
        message.author.id,
        config.unlock_requirement == 0,
        config.unlock_requirement,
    )
    progress = StreakProgress.from_record(progress_record)
    if not progress.unlocked:
        return

    today = utc_today()
    if progress.daily_messages < config.daily_threshold or progress.last_qualified == today:
        return

    continued = progress.last_qualified == today - timedelta(days=1)
    current_streak = progress.current_streak + 1 if continued else 1
    longest_streak = max(progress.longest_streak, current_streak)

    await bot.db.execute(
        """UPDATE statistics.streak_members
           SET current_streak = $3,
               longest_streak = $4,
               last_qualified = CURRENT_DATE
           WHERE guild_id = $1 AND user_id = $2""",
        message.guild.id,
        message.author.id,
        current_streak,
        longest_streak,
    )

    rewards = await bot.db.fetch(
        """SELECT role_id
           FROM statistics.streak_rewards
           WHERE guild_id = $1 AND days = $2""",
        message.guild.id,
        current_streak,
    )

    granted = []
    member = message.author
    for reward in rewards:
        role = message.guild.get_role(int(reward["role_id"]))
        if not role or role in member.roles:
            continue
        try:
            await member.add_roles(
                role,
                reason=f"Reached a {current_streak}-day message streak",
            )
            granted.append(role.mention)
        except (Forbidden, HTTPException):
            pass

    reward_text = f" You earned {', '.join(granted)}." if granted else ""
    day_word = "day" if current_streak == 1 else "days"
    await send_streak_notice(
        bot,
        message,
        config,
        extras={
            "streak.current": str(current_streak),
            "streak.reward_text": reward_text,
            "streak.day_word": day_word,
        },
    )
