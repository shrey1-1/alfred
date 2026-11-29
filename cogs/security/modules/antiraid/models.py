# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

from typing import Literal, Optional

from discord.ext.commands import FlagConverter, flag


class MassJoinFlags(FlagConverter, prefix="--", delimiter=" "):
    threshold: Optional[int] = flag(
        default=None, description="Joins within 5s window to trigger (default: 5)"
    )
    do: Optional[Literal["ban", "kick", "mute"]] = flag(
        default=None, description="Action to take (default: kick)"
    )
    lock: Optional[bool] = flag(
        default=None, description="Lock server when raid detected (default: false)"
    )
    punish: Optional[bool] = flag(
        default=None, description="Punish members on detection (default: true)"
    )


class NoAvatarFlags(FlagConverter, prefix="--", delimiter=" "):
    do: Optional[Literal["ban", "kick", "mute"]] = flag(
        default=None, description="Action to take (default: kick)"
    )
    punish: Optional[bool] = flag(
        default=None, description="Punish members on detection (default: true)"
    )


class AgeCheckFlags(FlagConverter, prefix="--", delimiter=" "):
    threshold: Optional[int] = flag(
        default=None, description="Minimum account age in days (default: 7)"
    )
    do: Optional[Literal["ban", "kick", "mute"]] = flag(
        default=None, description="Action to take (default: kick)"
    )
    punish: Optional[bool] = flag(
        default=None, description="Punish members on detection (default: true)"
    )


class AdvertNameFlags(FlagConverter, prefix="--", delimiter=" "):
    do: Optional[Literal["ban", "kick"]] = flag(default=None)


class UnverifiedBotFlags(FlagConverter, prefix="--", delimiter=" "):
    do: Optional[Literal["ban", "kick"]] = flag(default=None)


class UsernameFilterFlags(FlagConverter, prefix="--", delimiter=" "):
    do: Optional[Literal["ban", "kick"]] = flag(default=None)
    add: Optional[str] = flag(
        default=None,
        description="Pattern to add: 'word:type' where type is contains/exact/startswith/endswith",
    )
    remove: Optional[str] = flag(default=None, description="Pattern text to remove")
