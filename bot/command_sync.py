"""Keep Discord's slash commands in step with the code, and remember what changed.

On every start the bot compares its commands with the previous version it ran and
stores what was added or removed (`sync` shows it). If the slash commands changed it
syncs them with Discord itself, so new code needs no manual `sync`.
"""

import hashlib
import json
import logging
from datetime import UTC, datetime

from discord.ext import commands

log = logging.getLogger(__name__)


def diff_commands(previous: list[str] | None, now: list[str]) -> tuple[list[str], list[str]]:
    """(added, removed). Nothing is "added" on the very first start."""
    if previous is None:
        return [], []
    return sorted(set(now) - set(previous)), sorted(set(previous) - set(now))


def slash_fingerprint(bot: commands.Bot) -> str:
    """Changes whenever a slash command is added, removed or its options change."""
    payload = [c.to_dict(bot.tree) for c in bot.tree.get_commands()]
    return hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()


async def _get(bot, key: str):
    value = await bot.db.fetchval("SELECT value FROM bot_state WHERE key = $1", key)
    return None if value is None else json.loads(value)


async def _set(bot, key: str, value) -> None:
    await bot.db.execute(
        "INSERT INTO bot_state (key, value) VALUES ($1, $2)"
        " ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = now()",
        key,
        json.dumps(value),
    )


async def record_changes(bot: commands.Bot) -> None:
    """Compare this version's commands with the last start's and keep the difference."""
    now = sorted({c.qualified_name for c in bot.walk_commands()})
    added, removed = diff_commands(await _get(bot, "commands"), now)
    if added or removed:
        at = datetime.now(UTC).isoformat(timespec="seconds")
        await _set(bot, "last_changes", {"added": added, "removed": removed, "at": at})
        log.info("commands changed since last start: +%d -%d", len(added), len(removed))
    await _set(bot, "commands", now)


async def last_changes(bot: commands.Bot) -> dict | None:
    return await _get(bot, "last_changes")


async def sync_slash(bot: commands.Bot, *, force: bool = False) -> int | None:
    """Sync slash commands globally if they changed (or `force`). Returns how many were
    synced, or None when nothing needed syncing."""
    fingerprint = slash_fingerprint(bot)
    if not force and fingerprint == await _get(bot, "slash_fingerprint"):
        return None
    synced = await bot.tree.sync()
    await _set(bot, "slash_fingerprint", fingerprint)
    log.info("synced %d slash commands with Discord", len(synced))
    return len(synced)
