# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

SPAM_WINDOW: float = 5.0  # legacy default; per-guild value lives on FilterConfig.window_seconds
MUSIC_EXT: frozenset[str] = frozenset(
    {
        ".mp3",
        ".flac",
        ".wav",
        ".ogg",
        ".m4a",
        ".aac",
        ".opus",
        ".wma",
        ".aiff",
        ".alac",
    }
)


@dataclass
class FilterConfig:
    module: str
    enabled: bool
    log_channel: Optional[int]
    threshold: int
    window_seconds: int = 5
    punishment: str = "delete"
    punish_duration: Optional[int] = None


@dataclass
class GuildFilterState:
    configs: dict[str, FilterConfig] = field(default_factory=dict)
    exempt: dict[str, set[int]] = field(default_factory=dict)
