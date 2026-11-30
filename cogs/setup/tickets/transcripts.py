# Adapted from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug: bot/utilities/media/transcripts.py.
"""HTML transcripts of a channel, rendered by chat-exporter (GPL-3.0).

slug uploaded them to its CDN and linked them on its website. Alfred has no
website until Phase 9, so the HTML is returned as bytes for callers to attach
as a file (ticket log, the member's DM) and the URL is always None.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import chat_exporter

from bot.slug.compat import log

if TYPE_CHECKING:
    import discord


async def create_transcript(
    bot,
    channel: discord.abc.Messageable,
    *,
    user_id: int | None = None,
) -> tuple[str | None, bytes | None]:
    """Export a channel to HTML. Returns (url, content); url is None until Phase 9."""
    try:
        transcript = await chat_exporter.export(channel=channel, bot=bot)
    except Exception:  # noqa: BLE001 - a failed transcript must never block closing a ticket
        log.exception("transcript export failed for channel %s", getattr(channel, "id", None))
        return None, None
    if not transcript:
        log.warning("transcript export was empty for channel %s", getattr(channel, "id", None))
        return None, None
    return None, transcript.encode()


__all__ = ("create_transcript",)
