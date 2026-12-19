# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

from cogs.music.modules._header import *

from bot.slug.compat import tr, resolve_locale


class ListenersMixin(MixinMeta):
    async def _swap_np(self, player: SlugPlayer, view) -> None:
        if not player.text_channel:
            return
        prev = player.np_message
        if prev:
            with suppress(Exception):
                await prev.delete()
            player.np_message = None
        try:
            msg = await player.text_channel.send(view=view)
            view.message = msg
            player.np_message = msg
        except Exception:
            pass

    @Cog.listener()
    async def on_voice_state_update(self, member, before, after):
        guild = member.guild
        player = guild.voice_client
        if not isinstance(player, SlugPlayer):
            return
        channel = player.channel
        if not channel or channel.id not in (
            getattr(before.channel, "id", None),
            getattr(after.channel, "id", None),
        ):
            return
        with suppress(Exception):
            await player.check_voice_channel_safety()

    @Cog.listener()
    async def on_fluxwave_track_start(self, event):
        player = event.player
        if not isinstance(player, SlugPlayer):
            return
        player._track_start_ts = time.time()
        player.touch()
        player.ensure_watchdog()

        with suppress(Exception):
            requester = getattr(player, "last_requester", None)
            if requester:
                await self.bot.db.execute(
                    """INSERT INTO statistics.music_plays
                       (user_id, guild_id, title, uri, author, duration_ms)
                       VALUES ($1, $2, $3, $4, $5, $6)""",
                    int(requester),
                    player.guild.id if player.guild else None,
                    (getattr(event.track, "title", None) or "Unknown Track")[:512],
                    (getattr(event.track, "uri", None) or "")[:1024],
                    (getattr(event.track, "author", None) or None),
                    int(getattr(event.track, "length", 0) or 0),
                )

        with suppress(Exception):
            title = getattr(event.track, "title", "Unknown Track")
            author = getattr(event.track, "author", "Unknown Artist")
            status = f"🎶 {title} - {author}"
            if len(status) > 500:
                status = status[:497] + "..."
            if player.channel:
                await player.channel.edit(status=status)

        panel = await self.get_master_panel(player.guild.id)
        suppress_np = getattr(player, "_suppress_np_once", False)
        if suppress_np:
            player._suppress_np_once = False

        if panel:
            if player.np_message:
                with suppress(Exception):
                    await player.np_message.delete()
                player.np_message = None
            await self.refresh_panel(player.guild.id)
        else:
            if player.text_channel:
                fl = await self.get_filters_translations(player.guild.id)
                view = NowPlayingView(self, player, event.track, filter_labels=fl)
                await self._swap_np(player, view)
            if panel:
                await self.refresh_panel(player.guild.id)

    @Cog.listener()
    async def on_fluxwave_track_end(self, event):
        player = event.player
        if not isinstance(player, SlugPlayer):
            return
        player.touch()

        played = time.time() - getattr(player, "_track_start_ts", time.time())
        log.info(
            "track_end | guild=%s reason=%s played=%.2fs title=%r",
            player.guild.id,
            event.reason,
            played,
            getattr(event.track, "title", "?"),
        )

        if event.reason == "replaced":
            return

        panel = await self.get_master_panel(player.guild.id)
        if panel:
            await self.refresh_panel(player.guild.id)

        if player.current is None and player.queue.is_empty and not player.autoplay_enabled:
            if player.np_message:
                with suppress(Exception):
                    await player.np_message.delete()
                player.np_message = None
            if player.channel:
                with suppress(Exception):
                    await player.channel.edit(status=None)

    @Cog.listener()
    async def on_fluxwave_inactive_player(self, event):
        player = event.player
        if not isinstance(player, SlugPlayer):
            return
        if await self.is_247(player.guild.id):
            return

        has_music = (
            player.current is not None
            or not player.queue.is_empty
            or (player.auto_queue and not player.auto_queue.is_empty)
        )
        non_bot_members = getattr(event, "non_bot_members", player.human_members())

        if has_music and non_bot_members > 0:
            log.info(
                "inactive_player ignored | guild=%s — music still queued/playing",
                player.guild.id,
            )
            return

        channel = player.text_channel
        guild = player.guild
        with suppress(Exception):
            await player.disconnect()

        with suppress(Exception):
            await self.refresh_panel(guild.id)

        if channel:
            locale = await resolve_locale(self.bot, guild_id=guild.id)
            if getattr(event, "non_bot_members", 0) <= 0:
                reason_msg = await tr(
                    "cogs.music.listeners.alone_disconnect_message", locale=locale
                )
            else:
                reason_msg = await tr(
                    "cogs.music.listeners.idle_disconnect_description", locale=locale
                )
            mention = f"<@{player.last_requester}> " if player.last_requester else ""
            c = ui.Container(
                ui.TextDisplay(f"{EMOJIS.CONTEXT.WARN} {mention}{reason_msg}"),
                accent_colour=COLORS.WARN,
            )
            with suppress(Exception):
                v = ui.LayoutView()
                v.add_item(c)
                await channel.send(view=v, delete_after=10.0)

    @Cog.listener()
    async def on_fluxwave_disconnect(self, event):
        if getattr(self, "_unloading", False):
            return
        player = event.player
        if not isinstance(player, SlugPlayer):
            return
        with suppress(Exception):
            await self.store.delete(player.guild.id)

    _RECOVERABLE_VOICE_CODES = {4006, 4009, 4014, 4015, 4022}

    @Cog.listener()
    async def on_fluxwave_websocket_closed(self, event):
        player = event.player
        if not isinstance(player, SlugPlayer):
            return
        code = getattr(event, "code", None)
        log.warning(
            "voice_ws_closed | guild=%s code=%s reason=%r by_remote=%s",
            player.guild.id,
            code,
            getattr(event, "reason", None),
            getattr(event, "by_remote", None),
        )
        has_music = player.current is not None or not player.queue.is_empty
        if code in self._RECOVERABLE_VOICE_CODES and has_music:
            with suppress(Exception):
                player._cancel_inactivity_timer()
            with suppress(Exception):
                await self._save_all_sessions()
