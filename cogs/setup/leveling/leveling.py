# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.

from __future__ import annotations

from typing import Any, Optional, Tuple, TYPE_CHECKING

if TYPE_CHECKING:
    from bot.slug.compat import Slug


def required_xp(level: int, multiplier: float = 1.0) -> int:
    xp = sum((i * 100) + 75 for i in range(level))
    return max(1, int(xp * multiplier))


class LevelData:
    __slots__ = (
        "guild_id",
        "user_id",
        "xp",
        "level",
        "total_xp",
        "voice_xp",
        "voice_level",
        "voice_total_xp",
    )

    def __init__(
        self,
        *,
        guild_id: int,
        user_id: int,
        xp: int = 0,
        level: int = 0,
        total_xp: int = 0,
        voice_xp: int = 0,
        voice_level: int = 0,
        voice_total_xp: int = 0,
    ) -> None:
        self.guild_id = guild_id
        self.user_id = user_id
        self.xp = xp
        self.level = level
        self.total_xp = total_xp
        self.voice_xp = voice_xp
        self.voice_level = voice_level
        self.voice_total_xp = voice_total_xp

    @property
    def next_level(self) -> int:
        return self.level + 1

    @classmethod
    async def fetch_or_create(cls, db: Any, guild_id: int, user_id: int) -> "LevelData":
        record = await db.fetchrow(
            """INSERT INTO level.member (guild_id, user_id)
            VALUES ($1, $2)
            ON CONFLICT (guild_id, user_id) DO NOTHING
            RETURNING *""",
            guild_id,
            user_id,
        )
        if record is None:
            record = await db.fetchrow(
                "SELECT * FROM level.member WHERE guild_id = $1 AND user_id = $2",
                guild_id,
                user_id,
            )
        return cls(
            guild_id=record["guild_id"],
            user_id=record["user_id"],
            xp=record["xp"],
            level=record["level"],
            total_xp=record["total_xp"],
            voice_xp=record["voice_xp"] if "voice_xp" in record.keys() else 0,
            voice_level=record["voice_level"] if "voice_level" in record.keys() else 0,
            voice_total_xp=record["voice_total_xp"] if "voice_total_xp" in record.keys() else 0,
        )

    @classmethod
    async def fetch(cls, bot: "Slug", guild_id: int, user_id: int) -> "LevelData":
        record = await bot.db.fetchrow(
            """INSERT INTO level.member (guild_id, user_id)
            VALUES ($1, $2)
            ON CONFLICT (guild_id, user_id) DO NOTHING
            RETURNING *""",
            guild_id,
            user_id,
        )
        if record is None:
            record = await bot.db.fetchrow(
                "SELECT * FROM level.member WHERE guild_id = $1 AND user_id = $2",
                guild_id,
                user_id,
            )
        return cls(
            guild_id=record["guild_id"],
            user_id=record["user_id"],
            xp=record["xp"],
            level=record["level"],
            total_xp=record["total_xp"],
            voice_xp=record["voice_xp"] if "voice_xp" in record.keys() else 0,
            voice_level=record["voice_level"] if "voice_level" in record.keys() else 0,
            voice_total_xp=record["voice_total_xp"] if "voice_total_xp" in record.keys() else 0,
        )


async def apply_xp_gain(
    db: Any,
    *,
    guild_id: int,
    user_id: int,
    amount: int,
    formula_multiplier: float = 1.0,
) -> Tuple[int, int, LevelData]:
    data = await LevelData.fetch_or_create(db, guild_id, user_id)

    old_level = data.level
    new_xp = data.xp + amount
    new_total_xp = data.total_xp + amount
    new_level = old_level

    while new_xp >= required_xp(new_level + 1, formula_multiplier):
        new_xp -= required_xp(new_level + 1, formula_multiplier)
        new_level += 1

    await db.execute(
        """UPDATE level.member
           SET xp = $3, level = $4, total_xp = $5, updated_at = NOW()
           WHERE guild_id = $1 AND user_id = $2""",
        guild_id,
        user_id,
        new_xp,
        new_level,
        new_total_xp,
    )

    data.xp = new_xp
    data.level = new_level
    data.total_xp = new_total_xp
    return old_level, new_level, data


async def apply_voice_xp_gain(
    db: Any,
    *,
    guild_id: int,
    user_id: int,
    amount: int,
    formula_multiplier: float = 1.0,
) -> Tuple[int, int, LevelData]:
    data = await LevelData.fetch_or_create(db, guild_id, user_id)

    old_level = data.voice_level
    new_xp = data.voice_xp + amount
    new_total_xp = data.voice_total_xp + amount
    new_level = old_level

    while new_xp >= required_xp(new_level + 1, formula_multiplier):
        new_xp -= required_xp(new_level + 1, formula_multiplier)
        new_level += 1

    await db.execute(
        """UPDATE level.member
           SET voice_xp = $3, voice_level = $4, voice_total_xp = $5, updated_at = NOW()
           WHERE guild_id = $1 AND user_id = $2""",
        guild_id,
        user_id,
        new_xp,
        new_level,
        new_total_xp,
    )

    data.voice_xp = new_xp
    data.voice_level = new_level
    data.voice_total_xp = new_total_xp
    return old_level, new_level, data
