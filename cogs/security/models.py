# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

from typing import Literal, Optional

from pydantic import field_validator

from bot.slug.models_base import CogBaseModel


_PUNISHMENT_ALIASES = {"striproles": "strip"}


class AntiNukeConfig(CogBaseModel):
    guild_id: int
    enabled: bool = False
    owner_id: Optional[int] = None
    punishment: Literal["ban", "kick", "strip", "softban"] = "ban"
    duration: int = 5
    log_channel: Optional[int] = None

    @field_validator("punishment", mode="before")
    @classmethod
    def _normalise_punishment(cls, v: object) -> object:
        if isinstance(v, str):
            return _PUNISHMENT_ALIASES.get(v, v)
        return v


class AntiNukeModule(CogBaseModel):
    guild_id: int
    module: str
    enabled: bool = False
    threshold: int = 3
    punishment: Optional[str] = None


class AntiNukeWhitelist(CogBaseModel):
    guild_id: int
    target_id: int
    type: Literal["user", "role"]


class AntiNukePunished(CogBaseModel):
    guild_id: int
    user_id: int
    roles: list[int] = []


class ServerWhitelistConfig(CogBaseModel):
    guild_id: int
    enabled: bool = False
    punishment: Optional[Literal["ban", "kick", "dm"]] = "kick"
    message: Optional[str] = None
