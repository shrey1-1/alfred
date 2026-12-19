# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

import os

from cogs.music.modules._header import *

_SESSION_TTL = float(os.getenv("MUSIC_SESSION_TTL", "3600"))


class BaseMusicMixin(MixinMeta):
    async def cog_load(self):
        self._unloading = False
        if not self.save_loop.is_running():
            self.save_loop.start()
        asyncio.create_task(self._try_resume())
        asyncio.create_task(self._restore_music_panels())
        self._register_ipc_handlers()

    _node_listeners_attached: set = set()

    def _attach_node_listeners(self) -> None:
        flux = getattr(self.bot, "flux", None)
        if not flux:
            return
        for node in flux.nodes.values():
            if node.identifier in self._node_listeners_attached:
                continue
            node.on("track_exception", self._on_track_exception)
            node.on("track_stuck", self._on_track_stuck)
            node.on("node_disconnected", self._on_node_disconnected)
            self._node_listeners_attached.add(node.identifier)

    async def _on_node_disconnected(self, event) -> None:
        log.warning(
            "node_disconnected | node=%s code=%s reason=%r",
            getattr(event, "identifier", "?"),
            getattr(event, "code", None),
            getattr(event, "reason", None),
        )

    async def _on_track_exception(self, event) -> None:
        exc = getattr(event, "exception", None) or {}
        log.warning(
            "track_exception | guild=%s track=%r severity=%s cause=%r",
            getattr(event, "guild_id", None),
            getattr(getattr(event, "track", None), "title", "?"),
            exc.get("severity"),
            exc.get("message") or exc.get("cause"),
        )

    async def _on_track_stuck(self, event) -> None:
        log.warning(
            "track_stuck | guild=%s track=%r threshold=%sms",
            getattr(event, "guild_id", None),
            getattr(getattr(event, "track", None), "title", "?"),
            getattr(event, "threshold_ms", None),
        )
        player = self._live_player(getattr(event, "guild_id", 0))
        if player and not player.destroyed:
            with suppress(Exception):
                await player.skip(force=True)

    def _register_ipc_handlers(self) -> None:
        if not hasattr(self.bot, "ipc") or self.bot.ipc is None:
            return

        async def _get_now_playing(data: dict) -> dict | None:
            try:
                gid = int(data.get("guild_id", 0))
            except (TypeError, ValueError):
                log.warning("[NP] bad guild_id: %s", data.get("guild_id"))
                return None
            guild = self.bot.get_guild(gid)
            if not guild:
                log.warning("[NP] guild %s not found on cluster %s", gid, self.bot.cluster_id)
                return None
            player = guild.voice_client
            if not isinstance(player, SlugPlayer):
                player = self._live_player(gid)
            if not isinstance(player, SlugPlayer):
                log.warning("[NP] guild %s has no SlugPlayer", gid)
                return None
            track = player.current
            if not track:
                log.warning("[NP] guild %s player has no current track", gid)
                return None
            return {
                "track": {
                    "title": track.title,
                    "author": track.author,
                    "duration": track.length,
                    "uri": track.uri,
                    "identifier": track.identifier,
                    "is_stream": track.is_stream,
                    "source": track.source,
                    "thumbnail": track.artwork_url,
                },
                "position": player.position,
                "is_paused": player.is_paused,
                "loop_mode": player.loop_mode,
                "volume": player.volume,
                "channel_id": str(player.channel.id) if player.channel else None,
                "channel_name": player.channel.name if player.channel else None,
                "listener_count": player.human_members(),
                "queue_length": len(player.queue),
            }

        async def _debug_music(data: dict) -> dict:
            result = {"guild_id": data.get("guild_id"), "nodes": {}}
            gid = int(data.get("guild_id", 0)) if data.get("guild_id") else None
            guild = self.bot.get_guild(gid) if gid else None
            result["guild_found"] = guild is not None
            result["voice_client"] = (
                str(type(guild.voice_client)) if guild and guild.voice_client else None
            )
            for name, node in self.bot.flux.nodes.items():
                result["nodes"][name] = {
                    "connected": node.status is NodeStatus.CONNECTED,
                    "player_ids": [str(p) for p in node.players],
                    "has_guild_player": gid in node.players if gid else False,
                }
            player = guild.voice_client if guild else None
            if not isinstance(player, SlugPlayer) and gid:
                player = self._live_player(gid)
            if isinstance(player, SlugPlayer) and player.current:
                t = player.current
                result["track_thumbnail"] = t.artwork_url
                result["track_info"] = dict(t.info.raw) if t.info else {}
            return result

        self.bot.ipc.add_handler("get_now_playing", _get_now_playing)
        self.bot.ipc.add_handler("debug_music", _debug_music)
        log.info("[IPC] Registered 'get_now_playing' and 'debug_music' handlers.")

    def _live_player(self, guild_id: int) -> SlugPlayer | None:
        for node in self.bot.flux.nodes.values():
            p = node._live_players.get(guild_id)
            if isinstance(p, SlugPlayer):
                return p
        return None

    async def cog_unload(self):
        self._unloading = True
        self.save_loop.cancel()
        flux = getattr(self.bot, "flux", None)
        if flux:
            for node in flux.nodes.values():
                with suppress(Exception):
                    node.remove_listener("track_exception", self._on_track_exception)
                    node.remove_listener("track_stuck", self._on_track_stuck)
                    node.remove_listener("node_disconnected", self._on_node_disconnected)
        self._node_listeners_attached.clear()
        await self._save_all_sessions()
        for guild in self.bot.guilds:
            if isinstance(guild.voice_client, SlugPlayer):
                with suppress(Exception):
                    await guild.voice_client.disconnect(force=True)

    @tasks.loop(seconds=30)
    async def save_loop(self):
        with suppress(Exception):
            self._attach_node_listeners()
        await self._save_all_sessions()

    @save_loop.before_loop
    async def before_save_loop(self):
        await self.bot.wait_until_ready()

    async def get_user_source(self, user_id: int) -> str:
        source = await self.bot.db.fetchval(
            "SELECT source FROM public.music_source WHERE user_id = $1", user_id
        )
        # Alfred: YouTube Music by default. LavaSrc's anonymous Spotify lookup broke
        # (Spotify changed its web player); Spotify needs a Spotify app's client ID now.
        return source or "youtube music"

    async def get_search_prefix(self, user_id: int) -> str:
        source = await self.get_user_source(user_id)
        return SOURCE_PREFIXES.get(source, "ytmsearch:")

    async def is_247(self, guild_id: int) -> bool:
        enabled = await self.bot.db.fetchval(
            "SELECT enabled FROM public.guild_247 WHERE guild_id = $1", guild_id
        )
        return bool(enabled)

    async def apply_247(self, player: SlugPlayer) -> None:
        try:
            player.auto_disconnect = not await self.is_247(player.guild.id)
        except Exception:
            pass

    async def get_ui_translations(self, ctx: Context) -> dict:
        return {
            "NOW_PLAYING": await ctx.tr("cogs.music.queue.now_playing"),
            "UP_NEXT": await ctx.tr("cogs.music.queue.up_next"),
            "QUEUE_EMPTY": await ctx.tr("cogs.music.queue.empty"),
            "QUEUE_FOOTER": await ctx.tr(
                "cogs.music.queue.footer",
                page="{page}",
                pages="{pages}",
                count="{count}",
                plural="{plural}",
            ),
            "CANNOT_INTERACT": await ctx.tr("cogs.music.queue.cannot_interact"),
            "REMOVE_LABEL": await ctx.tr("cogs.music.queue.remove_button"),
            "UP_NEXT_LABEL": await ctx.tr("cogs.music.queue.up_next_button"),
            "REMOVE_MODAL_TITLE": await ctx.tr("cogs.music.queue.remove_modal_title"),
            "UP_NEXT_MODAL_TITLE": await ctx.tr("cogs.music.queue.upnext_modal_title"),
            "GOTO_MODAL_TITLE": await ctx.tr("cogs.music.queue.goto_modal_title"),
            "TRACK_ID_LABEL": await ctx.tr("cogs.music.queue.track_id_label"),
            "TRACK_ID_PLACEHOLDER_REMOVE": await ctx.tr("cogs.music.queue.remove_placeholder"),
            "TRACK_ID_PLACEHOLDER_UPNEXT": await ctx.tr("cogs.music.queue.upnext_placeholder"),
            "PAGE_LABEL": await ctx.tr("cogs.music.queue.page_label"),
            "PAGE_PLACEHOLDER": await ctx.tr("cogs.music.queue.page_placeholder"),
            "INVALID_INPUT": await ctx.tr("cogs.music.queue.invalid_input"),
            "INVALID_TRACK_ID": await ctx.tr("cogs.music.queue.invalid_track_id", max="{max}"),
            "INVALID_PAGE": await ctx.tr("cogs.music.queue.invalid_page", max="{max}"),
            "REMOVED": await ctx.tr("cogs.music.queue.removed", track="{track}"),
            "MOVED": await ctx.tr("cogs.music.queue.moved", track="{track}"),
            "IDLE_DISCONNECT": await ctx.tr("cogs.music.base.idle_disconnect"),
            "ALONE_DISCONNECT": await ctx.tr("cogs.music.base.alone_disconnect"),
            "QUEUE_TITLE": await ctx.tr("cogs.music.queue.title"),
        }

    async def get_player(self, ctx_or_guild) -> SlugPlayer | None:
        guild = getattr(ctx_or_guild, "guild", ctx_or_guild)
        if not guild:
            return None
        player = guild.voice_client
        if not isinstance(player, SlugPlayer) or player.destroyed:
            return None
        return player

    async def _patch_lavalink(self, player: SlugPlayer, payload: dict) -> bool:
        try:
            await player.set_filters(Filters.from_payload(payload.get("filters", {})), seek=True)
            return True
        except Exception as e:
            log.error("Filter apply failed: %s", e)
            return False

    async def check_voice(self, ctx: Context) -> bool:
        if not ctx.author.voice:
            msg = await ctx.tr("cogs.music.base.voice_required")
            c = ui.Container(
                ui.TextDisplay(f"{EMOJIS.CONTEXT.WARN} {ctx.author.mention}: {msg}"),
                accent_colour=COLORS.WARN,
            )
            v = ui.LayoutView()
            v.add_item(c)
            await ctx.send(view=v)
            return False
        player = await self.get_player(ctx)
        if player and player.channel and player.channel != ctx.author.voice.channel:
            msg = await ctx.tr("cogs.music.base.wrong_channel", channel=player.channel.mention)
            c = ui.Container(
                ui.TextDisplay(f"{EMOJIS.CONTEXT.WARN} {ctx.author.mention}: {msg}"),
                accent_colour=COLORS.WARN,
            )
            v = ui.LayoutView()
            v.add_item(c)
            await ctx.send(view=v)
            return False
        return True

    async def _save_all_sessions(self):
        saved_count = 0
        for guild in self.bot.guilds:
            player = guild.voice_client
            if not isinstance(player, SlugPlayer):
                continue
            if player.current is None and not await self.is_247(guild.id):
                with suppress(Exception):
                    await self.store.delete(guild.id)
                continue
            try:
                extra = {
                    "text_channel_id": player.text_channel.id if player.text_channel else 0,
                    "saved_at": time.time(),
                }
                await self.store.save(guild.id, player.save_state(extra=extra))
                saved_count += 1
            except Exception as e:
                log.error("Failed to save session for guild %s: %s", guild.id, e)

        if saved_count > 0:
            log.debug("Saved %d music sessions for cluster %s", saved_count, self.bot.cluster_id)

    def _session_age(self, guild_id: int) -> float | None:
        try:
            path = self.store.directory / f"{guild_id}.json"
            return time.time() - path.stat().st_mtime
        except OSError:
            return None

    async def _try_resume(self):
        await self.bot.wait_until_ready()

        try:
            saved_ids = await self.store.all_guild_ids()
        except Exception:
            saved_ids = []

        guild_ids = []
        for gid in saved_ids:
            age = self._session_age(gid)
            if age is not None and age > _SESSION_TTL:
                log.debug(
                    "Discarding stale music session for guild %s (age %.0fs > %ss)",
                    gid,
                    age,
                    _SESSION_TTL,
                )
                await self.store.delete(gid)
                continue
            guild_ids.append(gid)

        for _ in range(15):
            if any(n.status is NodeStatus.CONNECTED for n in self.bot.flux.nodes.values()):
                break
            await asyncio.sleep(2)

        if not any(n.status is NodeStatus.CONNECTED for n in self.bot.flux.nodes.values()):
            log.warning("Lavalink nodes not connected after 30s, skipping auto-resume")
            return

        self._attach_node_listeners()

        await asyncio.sleep(3)

        if not guild_ids:
            return

        resumed_count = 0
        for gid in guild_ids:
            try:
                guild = self.bot.get_guild(gid)
                if not guild:
                    continue

                state = await self.store.load(gid)
                if state is None:
                    await self.store.delete(gid)
                    continue

                vc = guild.get_channel(state.channel_id) if state.channel_id else None
                if not vc:
                    await self.store.delete(gid)
                    continue

                if guild.voice_client:
                    with suppress(Exception):
                        await guild.voice_client.disconnect(force=True)

                player: SlugPlayer = await vc.connect(cls=SlugPlayer, self_deaf=True)
                tc_id = int(state.extra.get("text_channel_id", 0) or 0)
                player.text_channel = (
                    (guild.get_channel(tc_id) or await self.bot.fetch_channel(tc_id))
                    if tc_id
                    else None
                )
                await self.apply_247(player)

                await player.restore_state(state)
                resumed_count += 1
                await self.store.delete(gid)
            except Exception as e:
                log.error("Error resuming music for guild %s: %s", gid, e)
                with suppress(Exception):
                    await self.store.delete(gid)

        if resumed_count > 0:
            log.debug(
                "Auto-resumed %d music sessions on cluster %s", resumed_count, self.bot.cluster_id
            )
