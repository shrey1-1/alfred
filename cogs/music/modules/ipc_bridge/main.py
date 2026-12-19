# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

import logging
from typing import Any

import discord
from fluxwave import Filters, NodeStatus, Playlist
from discord.ext.commands import Cog

from bot.slug.compat import MixinMeta
from cogs.music.helpers import queue_to_list, resolve_spotify
from cogs.music.models import SOURCE_PREFIXES, SlugPlayer

log = logging.getLogger("slug.music.ipc")


def _safe_str(v):
    if v is None:
        return None
    if hasattr(v, "value"):
        try:
            return str(v.value)
        except Exception:
            pass
    try:
        return str(v)
    except Exception:
        return None


def _track_dict(t) -> dict:
    if t is None:
        return None
    return {
        "title": _safe_str(getattr(t, "title", None)) or "Unknown",
        "author": _safe_str(getattr(t, "author", None)),
        "uri": _safe_str(getattr(t, "uri", None)),
        "url": _safe_str(getattr(t, "uri", None)),
        "length_ms": int(getattr(t, "length", 0) or 0),
        "thumbnail": _safe_str(getattr(t, "artwork_url", None)),
        "source": _safe_str(getattr(t, "source", None)),
    }


def _get_player(bot, guild_id: int) -> SlugPlayer | None:
    guild = bot.get_guild(int(guild_id))
    if guild:
        vc = guild.voice_client
        if isinstance(vc, SlugPlayer):
            return vc
    flux = getattr(bot, "flux", None)
    if flux is not None:
        for node in flux.nodes.values():
            p = node._live_players.get(int(guild_id))
            if isinstance(p, SlugPlayer):
                return p
    return None


class MusicIpcMixin(MixinMeta, Cog):
    def _register_ipc(self) -> bool:
        if not hasattr(self.bot, "ipc") or self.bot.ipc is None:
            return False
        self.bot.ipc.add_handler("music_state", self._h_state)
        self.bot.ipc.add_handler("music_action", self._h_action)
        self.bot.ipc.add_handler("music_queue_add", self._h_queue_add)
        self.bot.ipc.add_handler("music_queue_remove", self._h_queue_remove)
        self.bot.ipc.add_handler("music_search", self._h_search)
        log.info("[music-ipc] handlers registered")
        return True

    async def cog_load(self) -> None:
        if not self._register_ipc():
            log.warning("[music-ipc] bot.ipc not ready at cog_load — will retry on_ready")

    @Cog.listener("on_ready")
    async def _ipc_ready(self) -> None:
        self._register_ipc()

    async def _h_state(self, data: dict[str, Any]) -> dict[str, Any]:
        guild_id = int(data.get("guild_id") or 0)
        player = _get_player(self.bot, guild_id)
        if player is None:
            return {
                "found": False,
                "queue": [],
                "current": None,
                "paused": False,
                "repeat": "off",
                "filter": "none",
                "volume": 100,
                "channel_id": None,
                "position_ms": 0,
            }
        current = player.current
        queue = queue_to_list(player)
        ch = getattr(player, "channel", None)
        return {
            "found": True,
            "paused": bool(player.is_paused),
            "volume": int(getattr(player, "volume", 100)),
            "position_ms": int(getattr(player, "position", 0) or 0),
            "channel_id": str(ch.id) if ch else None,
            "current": _track_dict(current) if current else None,
            "queue": [_track_dict(t) for t in queue],
            "repeat": str(getattr(player, "loop_mode", "off") or "off").lower(),
            "filter": (getattr(player, "current_filter", "none") or "none").lower(),
        }

    async def _h_action(self, data: dict[str, Any]) -> dict[str, Any]:
        guild_id = int(data.get("guild_id") or 0)
        player = _get_player(self.bot, guild_id)
        if player is None:
            if not self.bot.get_guild(guild_id):
                return {"skip": True}
            return {"ok": False, "reason": "no active player"}
        action = str(data.get("action") or "")
        value = data.get("value")
        try:
            if action == "pause":
                await player.pause(True)
            elif action == "resume":
                await player.pause(False)
            elif action == "skip":
                await player.skip(force=True)
            elif action == "stop":
                await player.disconnect()
            elif action == "shuffle":
                player.queue.shuffle()
            elif action == "repeat":
                player.loop_mode = str(value or "off").lower()
            elif action == "volume":
                v = max(0, min(200, int(value or 100)))
                await player.set_volume(v)
            elif action == "seek":
                pos = max(0, int(value or 0))
                await player.seek(pos)
            elif action == "filter":
                name = str(value or "none").lower()
                from fluxwave import Filters

                if name in ("none", "reset"):
                    await player.clear_filters(seek=True)
                elif name == "bass":
                    await player.set_filters(Filters().bass_boost(), seek=True)
                elif name == "nightcore":
                    await player.set_filters(Filters().nightcore(), seek=True)
                elif name == "vaporwave":
                    await player.set_filters(Filters().vaporwave(), seek=True)
                elif name == "pop":
                    bands = [
                        {"band": 0, "gain": -0.1},
                        {"band": 1, "gain": 0.05},
                        {"band": 2, "gain": 0.1},
                        {"band": 3, "gain": 0.15},
                    ]
                    await player.set_filters(Filters().set_equalizer(bands), seek=True)
                elif name == "soft":
                    await player.set_filters(Filters().set_low_pass(smoothing=20.0), seek=True)
                elif name == "treble":
                    bands = [
                        {"band": b, "gain": g}
                        for b, g in [
                            (0, -0.2),
                            (1, -0.2),
                            (2, -0.2),
                            (3, -0.1),
                            (4, -0.1),
                            (5, 0),
                            (6, 0.1),
                            (7, 0.1),
                            (8, 0.2),
                            (9, 0.2),
                        ]
                    ]
                    await player.set_filters(Filters().set_equalizer(bands), seek=True)
                elif name == "karaoke":
                    await player.set_filters(
                        Filters().set_karaoke(
                            level=1.0, mono_level=1.0, filter_band=220.0, filter_width=100.0
                        ),
                        seek=True,
                    )
                elif name == "8d":
                    await player.set_filters(Filters().set_rotation(rotation_hz=0.2), seek=True)
                elif name == "tremolo":
                    await player.set_filters(
                        Filters().set_tremolo(frequency=2.0, depth=0.5), seek=True
                    )
                elif name == "vibrato":
                    await player.set_filters(
                        Filters().set_vibrato(frequency=2.0, depth=0.5), seek=True
                    )
                else:
                    return {"ok": False, "reason": f"unknown filter '{name}'"}

                player.current_filter = "None" if name in ("none", "reset") else name
            else:
                return {"ok": False, "reason": "unknown action"}
        except Exception as e:
            log.exception("music_action %s failed", action)
            return {"ok": False, "reason": str(e)}
        return {"ok": True}

    async def _resolve_voice(
        self,
        guild: discord.Guild,
        actor: int,
        requested_channel_id: int | None,
    ) -> tuple[discord.VoiceChannel | None, str | None]:
        bot_vc = guild.voice_client.channel if guild.voice_client else None

        if requested_channel_id:
            ch = guild.get_channel(requested_channel_id)
            if ch is None or not isinstance(ch, (discord.VoiceChannel, discord.StageChannel)):
                return None, "selected voice channel not found"
            if bot_vc and bot_vc.id != requested_channel_id:
                return (
                    None,
                    f"bot is already in #{bot_vc.name}; stop the player first to switch channels",
                )
            return ch, None

        if bot_vc:
            return bot_vc, None

        member = guild.get_member(actor)
        if member is None:
            try:
                member = await guild.fetch_member(actor)
            except discord.HTTPException:
                member = None
        user_vc = getattr(getattr(member, "voice", None), "channel", None) if member else None
        if user_vc is None:
            return None, "select a voice channel from the dropdown or join one in Discord"
        if not isinstance(user_vc, (discord.VoiceChannel, discord.StageChannel)):
            return None, "your current channel is not a voice channel"
        return user_vc, None

    async def _h_queue_add(self, data: dict[str, Any]) -> dict[str, Any]:
        guild_id = int(data.get("guild_id") or 0)
        query = str(data.get("query") or "").strip()
        uri = (data.get("uri") or "").strip() or None
        source = (data.get("source") or "").strip().lower() or None
        actor = int(data.get("actor") or 0)
        channel_id = data.get("channel_id")
        if not (query or uri) or not guild_id:
            return {"ok": False, "reason": "missing query"}
        guild = self.bot.get_guild(guild_id)
        if not guild:
            return {"skip": True}

        player = _get_player(self.bot, guild_id)
        if player is None:
            user_vc, err = await self._resolve_voice(
                guild, actor, int(channel_id) if channel_id else None
            )
            if err:
                return {"ok": False, "reason": err}
            try:
                player = await user_vc.connect(cls=SlugPlayer, self_deaf=True)
            except Exception as e:
                return {"ok": False, "reason": f"connect failed: {e}"}

        if uri:
            search = uri
        elif query.startswith(("http://", "https://")):
            search = await resolve_spotify(query)
        else:
            prefix = SOURCE_PREFIXES.get(source or "", "ytmsearch:")
            search = f"{prefix}{query}"

        try:
            tracks = await player.node.search(search, source=None)
        except Exception as e:
            return {"ok": False, "reason": f"search failed: {e}"}
        if not tracks:
            return {"ok": False, "reason": "no results"}

        if isinstance(tracks, Playlist):
            track_list = list(tracks.tracks)
        else:
            track_list = list(tracks)

        priority = False
        if actor:
            try:
                from bot.slug.compat import TIER_APEX, get_user_tier

                if await get_user_tier(self.bot, actor) == TIER_APEX:
                    priority = True
            except Exception:
                pass

        added: list[dict] = []
        for idx, track in enumerate(track_list):
            if priority:
                player.queue.put_at(idx, track)
            else:
                player.queue.put(track)
            added.append(_track_dict(track))

        if not player.is_playing and not player.is_paused:
            try:
                await player.skip(force=True)
            except Exception as e:
                log.exception("music_ipc play failed | guild=%s err=%s", guild_id, e)
                return {"ok": False, "reason": f"playback failed: {e}"}

        return {
            "ok": True,
            "added": added[0] if added else None,
            "count": len(added),
            "priority": priority,
        }

    async def _h_queue_remove(self, data: dict[str, Any]) -> dict[str, Any]:
        guild_id = int(data.get("guild_id") or 0)
        index = int(data.get("index") or 0)
        if not self.bot.get_guild(guild_id):
            return {"skip": True}
        player = _get_player(self.bot, guild_id)
        if player is None:
            return {"ok": False, "reason": "no active player"}
        try:
            if index < 0 or index >= len(player.queue):
                return {"ok": False, "reason": "index out of range"}
            player.queue.delete(index)
            return {"ok": True}
        except Exception as e:
            return {"ok": False, "reason": str(e)}

    async def _h_search(self, data: dict[str, Any]) -> dict[str, Any]:
        query = str(data.get("query") or "").strip()
        source = (data.get("source") or "").strip().lower() or None
        if not query:
            return {"ok": False, "reason": "missing query"}

        import fluxwave

        if query.startswith(("http://", "https://")):
            search = await resolve_spotify(query)
        else:
            prefix = SOURCE_PREFIXES.get(source or "", "ytmsearch:")
            search = f"{prefix}{query}"

        try:
            tracks = await fluxwave.Pool.search(search)
        except Exception as e:
            return {"ok": False, "reason": f"lavalink unreachable: {e}"}

        if isinstance(tracks, Playlist):
            track_list = list(tracks.tracks)
            load_type = "playlist"
        else:
            track_list = list(tracks)
            load_type = "search" if track_list else "empty"

        results = [_track_dict(t) for t in track_list[:10]]
        return {"ok": True, "results": results, "load_type": load_type}
