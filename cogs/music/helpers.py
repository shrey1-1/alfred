# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

import html
import re
from urllib.parse import quote

import aiohttp
from fluxwave import Track

from cogs.music.models import SlugPlayer


_SPOTIFY_TRACK = re.compile(
    r"^https?://open\.spotify\.com/(?:intl-[\w-]+/)?track/([A-Za-z0-9]{22})"
)
_OG = re.compile(r'<meta property="og:(title|description)" content="([^"]*)"')


async def resolve_spotify(query: str) -> str:
    """Alfred: Spotify's API needs the app owner to have Premium, so Lavalink can't load
    Spotify links. For a track link, read the title and artist from the public track
    page and search YouTube Music instead. Anything else is returned unchanged."""
    m = _SPOTIFY_TRACK.match(query.strip())
    if not m:
        return query
    url = f"https://open.spotify.com/track/{m.group(1)}"  # rebuilt from the ID: no other host
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=8)) as s:
            async with s.get(url, headers={"User-Agent": "Mozilla/5.0"}) as r:
                page = await r.text() if r.status == 200 else ""
    except (aiohttp.ClientError, TimeoutError):
        return query
    og = {k: html.unescape(v) for k, v in _OG.findall(page)}
    if not og.get("title"):
        return query
    artist = og.get("description", "").split(" · ")[0]  # "Artist · Album · Song · 1987"
    return f"ytmsearch:{og['title']} {artist}".strip()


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
