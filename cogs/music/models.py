# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

import asyncio
import time

from fluxwave import (
    AutoPlayMode,
    FluxPlayer,
    InactivePlayerEvent,
    QueueMode,
    SearchRecommendationProvider,
    Track,
    WatchdogConfig,
)
from fluxwave.autoplay import (
    _queries_for_track,
    _rank_recommendations,
    _track_key,
)
from discord import app_commands
from discord.ext import commands
from discord.ext.commands import FlagConverter

from bot.slug.compat import log


SOURCE_PREFIXES = {
    "spotify": "ytmsearch:",  # Alfred: Spotify's API needs Premium; saved "spotify" picks get YT Music
    "youtube": "ytsearch:",
    "youtube music": "ytmsearch:",
    "soundcloud": "scsearch:",
    "deezer": "dzsearch:",
    "apple music": "amsearch:",
    "amazon music": "azsearch:",
    "tidal": "tdsearch:",
    "yandex music": "ymsearch:",
    "jiosaavn": "jssearch:",
    "vk music": "vksearch:",
}

# Alfred: only the sources Alfred's Lavalink can search (tested on the server 2026-12-19).
# SoundCloud is broken in Lavalink itself (lavaplayer#204); Spotify's API needs the app
# owner to have Premium (Spotify links still play: helpers.resolve_spotify); the rest aren't enabled.
SOURCE_CHOICES = [
    app_commands.Choice(name="YouTube Music", value="youtube music"),
    app_commands.Choice(name="YouTube", value="youtube"),
    app_commands.Choice(name="Apple Music", value="apple music"),
]

LOOP_TO_MODE = {
    "off": QueueMode.NORMAL,
    "track": QueueMode.LOOP,
    "queue": QueueMode.LOOP_ALL,
}
MODE_TO_LOOP = {
    QueueMode.NORMAL: "off",
    QueueMode.LOOP: "track",
    QueueMode.LOOP_ALL: "queue",
}


class PlayFlags(FlagConverter):
    source: str = commands.flag(
        default=None,
        description="Music source to search from (youtube music, youtube, apple music)",
        aliases=["src", "s"],
    )
    upnext: bool = commands.flag(
        default=False,
        description="Play this track next in the queue",
        aliases=["next", "un"],
    )
    position: int = commands.flag(
        default=None,
        description="Insert at a specific queue position",
        aliases=["pos", "p"],
    )


class SafeRecommendationProvider(SearchRecommendationProvider):
    """Recommendation provider that tolerates per-query search failures.

    The stock provider issues several queries per seed (a source-native one
    plus YouTube / YouTube Music fallbacks) but does not isolate failures: if
    any single query raises — e.g. Spotify's deprecated ``sprec:`` seed
    endpoint now returns a Lavalink ``ERROR`` load type — the whole run aborts
    before the fallbacks are tried, leaving the autoplay queue empty and
    silently breaking autoplay. We catch each query independently so a bad
    source just falls through to the next.
    """

    _NON_MUSIC_MARKERS = (
        "reaction",
        "reacts",
        "reacting",
        "first time hearing",
        "review",
        "reviewing",
        "explained",
        "explains",
        "breakdown",
        "analysis",
        "interview",
        "podcast",
        "documentary",
        "behind the scenes",
        "making of",
        "trailer",
        "teaser",
        "tutorial",
        "how to",
        "gameplay",
        "walkthrough",
        "tier list",
        "ranking every",
        "live stream",
        "livestream",
        "full episode",
        "vlog",
    )
    _MAX_LEN_MS = 16 * 60 * 1000
    _MIN_LEN_MS = 30 * 1000

    @classmethod
    def _looks_like_music(cls, track: Track) -> bool:
        length = getattr(track, "length", 0) or 0
        if length and (length > cls._MAX_LEN_MS or length < cls._MIN_LEN_MS):
            return False
        if getattr(track, "is_stream", False):
            return False
        title = (getattr(track, "title", "") or "").lower()
        return not any(marker in title for marker in cls._NON_MUSIC_MARKERS)

    async def recommendations(
        self,
        seed: Track,
        *,
        limit: int = 5,
    ) -> list[Track]:
        tracks: list[Track] = []
        seen = {_track_key(seed)}
        for query, source in _queries_for_track(seed, limit=limit, source=self.source):
            try:
                result = await self.node.search(query, source=source)
            except Exception:
                log.debug("Autoplay recommendation query failed: %r", query, exc_info=True)
                continue

            if not isinstance(result, list):
                continue

            for track in result:
                key = _track_key(track)
                if key in seen:
                    continue
                if not self._looks_like_music(track):
                    continue

                seen.add(key)
                tracks.append(track.as_recommended())
                if len(tracks) >= limit:
                    return _rank_recommendations(seed, tracks)

        return _rank_recommendations(seed, tracks)


class SlugPlayer(FluxPlayer):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.text_channel = None
        self.last_activity: float = time.time()
        self.last_requester: int | None = None
        self.np_message = None
        self.current_filter: str = "None"
        self._track_start_ts: float = time.time()
        self._watchdog = None

        self.auto_disconnect = True
        self.inactive_timeout = 120
        self.voice_empty_timeout = 60
        self.auto_pause_on_empty = True
        self.auto_resume_on_member_join = True

        # Use a failure-tolerant provider so a single dead source (e.g. the
        # deprecated Spotify recommendation endpoint) doesn't break autoplay.
        self.recommendation_provider = SafeRecommendationProvider(self.node)

    async def _disconnect_after_inactivity(self, delay: float) -> None:
        # The base implementation disconnects silently. We instead dispatch the
        # inactive_player event so the cog can post a "left due to inactivity"
        # notice; the listener performs the actual disconnect (matching the
        # inactive-channel-tokens path).
        await asyncio.sleep(delay)
        if self._current is None and not self.queue and not self.auto_queue:
            self._dispatch_client_event(
                "inactive_player",
                InactivePlayerEvent(
                    guild_id=self.guild.id,
                    player=self,
                    non_bot_members=self._non_bot_member_count(),
                    remaining_tokens=None,
                    node_identifier=self.node.identifier,
                ),
            )

    def touch(self):
        self.last_activity = time.time()

    def human_members(self) -> int:
        if not self.channel:
            return 0
        return sum(1 for m in self.channel.members if not m.bot)

    @property
    def loop_mode(self) -> str:
        return MODE_TO_LOOP.get(self.queue.mode, "off")

    @loop_mode.setter
    def loop_mode(self, value: str) -> None:
        self.queue.mode = LOOP_TO_MODE.get(value, QueueMode.NORMAL)

    @property
    def autoplay_enabled(self) -> bool:
        return self.autoplay is AutoPlayMode.ENABLED

    def set_autoplay(self, enabled: bool) -> None:
        self.autoplay = AutoPlayMode.ENABLED if enabled else AutoPlayMode.DISABLED

    def ensure_watchdog(self) -> None:
        if self._watchdog is None:
            self._watchdog = self.start_watchdog(
                WatchdogConfig(
                    check_interval=5.0,
                    stagnation_threshold=30.0,
                    max_strikes=4,
                )
            )
