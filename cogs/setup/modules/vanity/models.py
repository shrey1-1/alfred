# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional


@dataclass
class VanityConfig:
    guild_id: int
    target: Optional[str]
    enabled: bool
    channel_id: Optional[int]
    strict: bool
    message_enabled: bool
    message: Optional[str]
    message_channel_id: Optional[int]
    revoke_enabled: bool
    revoke_message: Optional[str]
    revoke_channel_id: Optional[int]

    @classmethod
    def from_record(cls, r) -> "VanityConfig":
        return cls(
            guild_id=r["guild_id"],
            target=r.get("target"),
            enabled=r["enabled"],
            channel_id=r["channel_id"],
            strict=r["strict"],
            message_enabled=r["message_enabled"],
            message=r["message"],
            message_channel_id=r["message_channel_id"],
            revoke_enabled=r["revoke_enabled"],
            revoke_message=r["revoke_message"],
            revoke_channel_id=r["revoke_channel_id"],
        )
