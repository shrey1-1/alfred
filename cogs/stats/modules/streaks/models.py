# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from enum import StrEnum
from typing import Any, Mapping, Optional


class StreakMessageMode(StrEnum):
    CURRENT = "current"
    DM = "dm"
    CHANNEL = "channel"
    NONE = "none"


@dataclass(slots=True, frozen=True)
class StreakConfig:
    guild_id: int
    enabled: bool
    daily_threshold: int
    unlock_requirement: int
    announcement_channel_id: Optional[int]
    message_mode: StreakMessageMode
    embed_code: Optional[str]

    @classmethod
    def from_record(
        cls,
        guild_id: int,
        record: Mapping[str, Any],
    ) -> "StreakConfig":
        channel_id = record["announcement_channel_id"]
        return cls(
            guild_id=guild_id,
            enabled=bool(record["enabled"]),
            daily_threshold=int(record["daily_threshold"]),
            unlock_requirement=int(record["unlock_requirement"]),
            announcement_channel_id=int(channel_id) if channel_id else None,
            message_mode=StreakMessageMode(str(record["message_mode"])),
            embed_code=record["embed_code"],
        )


@dataclass(slots=True, frozen=True)
class StreakProgress:
    current_streak: int
    longest_streak: int
    daily_messages: int
    last_qualified: Optional[date]
    unlocked: bool

    @classmethod
    def from_record(
        cls,
        record: Mapping[str, Any],
    ) -> "StreakProgress":
        return cls(
            current_streak=int(record["current_streak"]),
            longest_streak=int(record["longest_streak"]),
            daily_messages=int(record["daily_messages"]),
            last_qualified=record["last_qualified"],
            unlocked=bool(record["unlocked"]),
        )
