# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

import asyncio
import json
import logging

from discord.ext import tasks

from .ids import make_short_id
from .payload import build_payload
from .quota import MAX_PAYLOAD_BYTES, rotate_auto_backups


log = logging.getLogger(__name__)


_bot_ref = None


async def _snapshot_one(
    bot,
    guild_id: int,
    components: list[str],
) -> None:
    guild = bot.get_guild(guild_id)
    if guild is None:
        return

    try:
        payload = build_payload(guild, components)
    except Exception as exc:
        log.warning("auto backup payload build failed for %s: %s", guild_id, exc)
        return

    raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    if len(raw) > MAX_PAYLOAD_BYTES:
        log.warning("auto backup payload too large for %s (%s bytes)", guild_id, len(raw))
        return

    name = f"auto · {guild.name[:40]}"
    short_id = make_short_id()
    await bot.db.execute(
        """
        INSERT INTO backups.backups (short_id, guild_id, creator_id, name, is_auto, components, payload, size_bytes)
        VALUES ($1, $2, $3, $4, TRUE, $5, $6::jsonb, $7)
        """,
        short_id,
        guild_id,
        bot.user.id,
        name,
        components,
        raw.decode("utf-8"),
        len(raw),
    )
    await rotate_auto_backups(bot.db, guild_id)
    await bot.db.execute(
        "UPDATE backups.settings SET last_auto_at = NOW() WHERE guild_id = $1",
        guild_id,
    )


@tasks.loop(hours=1)
async def auto_backup_loop() -> None:
    bot = _bot_ref
    if bot is None:
        return

    try:
        rows = await bot.db.fetch(
            """
            SELECT guild_id, auto_components
            FROM backups.settings
            WHERE auto_enabled = TRUE
              AND (last_auto_at IS NULL OR last_auto_at < NOW() - INTERVAL '7 days')
            """,
        )
    except Exception as exc:
        log.warning("auto backup query failed: %s", exc)
        return

    for r in rows:
        try:
            await _snapshot_one(bot, r["guild_id"], list(r["auto_components"]))
        except Exception as exc:
            log.warning("auto backup snapshot failed for %s: %s", r["guild_id"], exc)
        await asyncio.sleep(2)


@auto_backup_loop.before_loop
async def _before() -> None:
    bot = _bot_ref
    if bot is not None:
        await bot.wait_until_ready()


def start_auto_backup_loop(
    bot,
) -> None:
    global _bot_ref
    _bot_ref = bot
    if not auto_backup_loop.is_running():
        auto_backup_loop.start()


def stop_auto_backup_loop() -> None:
    if auto_backup_loop.is_running():
        auto_backup_loop.cancel()
