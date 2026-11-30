# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional


@dataclass(slots=True, frozen=True)
class VoiceLevelConfig:
    guild_id: int
    enabled: bool
    interval_seconds: int
    xp_per_interval: int
    ignore_muted: bool
    ignore_deafened: bool
    ignore_streaming: bool
    ignore_afk_channel: bool
    require_min_members: int
    merge_xp: bool
    stack_roles: bool
    embed_code: Optional[str]
    notification_channel_id: Optional[int]
