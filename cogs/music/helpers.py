# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

from urllib.parse import quote

from fluxwave import Track

from cogs.music.models import SlugPlayer


def format_track(track: Track) -> str:
    title = track.title or "Unknown"
    artist = (track.author or "Unknown").replace(" - Topic", "").strip()
    track_url = f"https://open.spotify.com/search/{quote(f'{title} {artist}')}"
    artist_url = f"https://open.spotify.com/search/{quote(artist)}"
    return f"[{title}]({track_url}) by [{artist}]({artist_url})"


def format_ms(ms: int) -> str:
    s = (ms // 1000) % 60
    m = (ms // (1000 * 60)) % 60
    h = ms // (1000 * 60 * 60)
    if h > 0:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m}:{s:02d}"


def queue_to_list(player: SlugPlayer) -> list[Track]:
    return list(player.queue)
