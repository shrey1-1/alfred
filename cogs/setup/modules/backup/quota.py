# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

from typing import Optional


MAX_MANUAL_BACKUPS_PER_USER = 5
MAX_AUTO_BACKUPS_PER_GUILD = 5
MAX_PAYLOAD_BYTES = 5 * 1024 * 1024


async def check_manual_quota(
    db,
    user_id: int,
) -> Optional[str]:
    count = await db.fetchval(
        """
        SELECT COUNT(*)
        FROM backups.backups
        WHERE creator_id = $1 AND is_auto = FALSE
        """,
        user_id,
    )
    if count is not None and count >= MAX_MANUAL_BACKUPS_PER_USER:
        return (
            f"Backup limit reached ({MAX_MANUAL_BACKUPS_PER_USER}). "
            f"Delete an old backup before creating a new one."
        )
    return None


async def rotate_auto_backups(
    db,
    guild_id: int,
) -> int:
    """Delete oldest auto backups exceeding the cap. Returns rows deleted."""
    deleted = await db.execute(
        """
        DELETE FROM backups.backups
        WHERE id IN (
            SELECT id
            FROM backups.backups
            WHERE guild_id = $1 AND is_auto = TRUE
            ORDER BY created_at DESC
            OFFSET $2
        )
        """,
        guild_id,
        MAX_AUTO_BACKUPS_PER_GUILD,
    )
    try:
        return int(deleted.split()[-1])
    except (ValueError, IndexError):
        return 0


def check_payload_size(
    size_bytes: int,
) -> Optional[str]:
    if size_bytes > MAX_PAYLOAD_BYTES:
        return (
            f"Backup payload too large ({size_bytes // 1024} KB). "
            f"Max allowed is {MAX_PAYLOAD_BYTES // 1024} KB. "
            f"Try snapshotting fewer components."
        )
    return None
