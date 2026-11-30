# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional, Tuple

from .models import VoiceLevelConfig
from ..leveling import apply_xp_gain, LevelData


def utcnow():
    return datetime.now(timezone.utc)


async def fetch_voice_level_config(
    db: Any,
    guild_id: int,
) -> Optional[VoiceLevelConfig]:
    row = await db.fetchrow(
        """SELECT
            guild_id,
            enabled,
            interval_seconds,
            xp_per_interval,
            ignore_self_mute,
            ignore_self_deaf,
            ignore_streaming,
            ignore_afk_channel,
            min_members,
            merge_xp,
            stack_roles,
            embed_code,
            notification_channel_id
        FROM level.voice_config
        WHERE guild_id = $1""",
        guild_id,
    )
    if not row:
        return None
    return VoiceLevelConfig(
        guild_id=int(row["guild_id"]),
        enabled=bool(row["enabled"]),
        interval_seconds=int(row["interval_seconds"]),
        xp_per_interval=int(row["xp_per_interval"]),
        ignore_muted=bool(row["ignore_self_mute"]),
        ignore_deafened=bool(row["ignore_self_deaf"]),
        ignore_streaming=bool(row["ignore_streaming"]),
        ignore_afk_channel=bool(row["ignore_afk_channel"]),
        require_min_members=int(row["min_members"]),
        merge_xp=bool(row["merge_xp"]) if "merge_xp" in row.keys() else True,
        stack_roles=bool(row["stack_roles"]) if "stack_roles" in row.keys() else True,
        embed_code=row["embed_code"] if "embed_code" in row.keys() else None,
        notification_channel_id=row["notification_channel_id"]
        if row["notification_channel_id"]
        else None,
    )


async def upsert_voice_active(
    db: Any,
    *,
    guild_id: int,
    user_id: int,
    channel_id: Optional[int],
) -> None:
    await db.execute(
        """INSERT INTO level.voice_active
               (guild_id, user_id, channel_id, last_tick_at)
           VALUES ($1, $2, $3, NOW())
           ON CONFLICT (guild_id, user_id) DO UPDATE
           SET channel_id = EXCLUDED.channel_id""",
        guild_id,
        user_id,
        channel_id,
    )


async def remove_voice_active(
    db: Any,
    *,
    guild_id: int,
    user_id: int,
) -> None:
    await db.execute(
        "DELETE FROM level.voice_active WHERE guild_id = $1 AND user_id = $2",
        guild_id,
        user_id,
    )


async def tick_voice_xp(
    db: Any,
    *,
    guild_id: int,
    user_id: int,
    xp: int,
    formula_multiplier: float = 1.0,
    merge_xp: bool = True,
) -> Optional[Tuple[int, int, LevelData]]:
    if xp <= 0:
        return None

    if merge_xp:
        old_level, new_level, level_data = await apply_xp_gain(
            db,
            guild_id=guild_id,
            user_id=user_id,
            amount=xp,
            formula_multiplier=formula_multiplier,
        )
    else:
        from ..leveling import apply_voice_xp_gain

        old_level, new_level, level_data = await apply_voice_xp_gain(
            db,
            guild_id=guild_id,
            user_id=user_id,
            amount=xp,
            formula_multiplier=formula_multiplier,
        )

    await db.execute(
        """UPDATE level.voice_active
           SET last_tick_at = NOW()
           WHERE guild_id = $1 AND user_id = $2""",
        guild_id,
        user_id,
    )

    return old_level, new_level, level_data
