# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
"""Music control panels (Boogie-style) — text-label buttons, no emojis.

Two flavours are produced by the `,panel setup` wizard:

* **Personal** — DMed to the invoker, usable only by them, lives until the bot
  restarts (it is never re-registered, so it simply stops responding after a
  restart). Controls the player in the guild the wizard was run from.
* **Master** — posted into a channel, usable by everyone in the server and
  persistent across restarts (re-registered on startup from ``public.music_panels``).
  One per guild.

Both share :class:`MusicPanelView`; the only differences are who may click
(``invoker_id``) and whether the cog registers/stores the panel.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Optional

import discord
from discord import ButtonStyle, Interaction, SelectOption, TextStyle, ui
from discord.ui import Button, ChannelSelect, Modal, Select, TextInput

from bot.slug.compat import log
from bot.slug.compat import TIER_NAMES, TIER_PREMIUM, get_guild_tier
from cogs.music.components import QueueView, fetch_fallback_lyrics
from cogs.music.helpers import format_ms, format_track, queue_to_list
from cogs.music.models import SOURCE_CHOICES, SlugPlayer
from bot.slug.compat import COLORS

if TYPE_CHECKING:
    from cogs.music.music import Music


# Static English translations for the ephemeral QueueView opened from a panel
# (panels have an Interaction, not a Context, so there is no ``ctx.tr``).
_QUEUE_TR = {
    "NOW_PLAYING": "**Now Playing**",
    "UP_NEXT": "**Up Next**",
    "QUEUE_EMPTY": "The queue is empty.",
    "QUEUE_FOOTER": "Page {page}/{pages} • {count} song{plural} in queue",
    "QUEUE_TITLE": "Music Queue",
    "CANNOT_INTERACT": "This isn't your menu.",
    "INVALID_INPUT": "Please enter a valid number.",
    "INVALID_TRACK_ID": "Invalid position. Enter a number between 1 and {max}.",
    "INVALID_PAGE": "Invalid page. Enter a number between 1 and {max}.",
    "REMOVED": "Removed **{track}** from the queue.",
    "MOVED": "Moved **{track}** to play next.",
    "REMOVE_LABEL": "Remove",
    "UP_NEXT_LABEL": "Up Next",
    "REMOVE_MODAL_TITLE": "Remove Track",
    "UP_NEXT_MODAL_TITLE": "Move Track Up Next",
    "GOTO_MODAL_TITLE": "Go to Page",
    "TRACK_ID_LABEL": "Track Position",
    "TRACK_ID_PLACEHOLDER_REMOVE": "Enter the queue position to remove (e.g. 1)",
    "TRACK_ID_PLACEHOLDER_UPNEXT": "Enter the queue position to move up next (e.g. 2)",
    "PAGE_LABEL": "Page Number",
    "PAGE_PLACEHOLDER": "Enter the page number (e.g. 1)",
}

# Options for the "More Features..." dropdown, per level. Values map to the
# ``_more_*`` handlers on the view.
_SIMPLE_MORE = [
    ("playlists", "Your Playlists", "View your saved playlists"),
    ("lyrics", "Lyrics", "Show lyrics for the current track"),
    ("autoplay", "Toggle AutoPlay", "Auto-play similar songs when the queue ends"),
    ("seek", "Seek", "Jump to a position in the current track"),
    ("repeat", "Repeat", "Cycle loop mode (off / track / queue)"),
    ("shuffle", "Shuffle", "Shuffle the queue"),
    ("filters", "Filters", "Apply an audio filter (Premium)"),
    ("volume", "Volume", "Change the volume"),
    ("source", "Default Platform", "Set your preferred search source"),
    ("disconnect", "Disconnect", "Stop and disconnect the bot"),
]
_ADVANCED_MORE = [
    ("lyrics", "Lyrics", "Show lyrics for the current track"),
    ("seek", "Seek", "Jump to a position in the current track"),
    ("autoplay", "Toggle AutoPlay", "Auto-play similar songs when the queue ends"),
    ("source", "Default Platform", "Set your preferred search source"),
    ("disconnect", "Disconnect", "Stop and disconnect the bot"),
]


def _cid(name: str) -> str:
    return f"music:panel:{name}"


class MusicPanelView(ui.LayoutView):
    """A control panel rendered with Components V2 containers and text buttons.

    ``invoker_id`` set  -> personal panel (only that user may click).
    ``invoker_id`` None -> master panel (anyone in the server may click).
    Always ``timeout=None``; persistence is decided by the cog (whether it calls
    ``bot.add_view`` and stores a row), not by the view itself.
    """

    def __init__(
        self,
        cog: "Music",
        *,
        level: str = "advanced",
        guild_id: int,
        channel_id: Optional[int] = None,
        invoker_id: Optional[int] = None,
    ):
        super().__init__(timeout=None)
        self.cog = cog
        self.bot = cog.bot
        self.level = level if level in ("simple", "advanced") else "advanced"
        self.guild_id = guild_id
        self.channel_id = channel_id
        self.invoker_id = invoker_id
        self.message = None
        self.queue_page = 0
        self.build()

    # ----- helpers ---------------------------------------------------------

    @property
    def is_personal(self) -> bool:
        return self.invoker_id is not None

    def _safe_player(self) -> Optional[SlugPlayer]:
        try:
            guild = self.bot.get_guild(self.guild_id)
            if not guild:
                return None
            player = guild.voice_client
            if isinstance(player, SlugPlayer) and not player.destroyed:
                return player
        except Exception:
            pass
        return None

    def _btn(self, label: str, name: str, style: ButtonStyle) -> Button:
        btn = Button(label=label, style=style, custom_id=_cid(name))
        btn.callback = getattr(self, f"_cb_{name}")
        return btn

    async def _toast(self, interaction: Interaction, text: str, colour: int = None) -> None:
        c = ui.Container(
            ui.TextDisplay(text), accent_colour=colour if colour is not None else COLORS.APPROVE
        )
        v = ui.LayoutView()
        v.add_item(c)
        try:
            if interaction.response.is_done():
                await interaction.followup.send(view=v, ephemeral=True)
            else:
                await interaction.response.send_message(view=v, ephemeral=True)
        except Exception:
            pass

    async def _rerender(self, interaction: Interaction) -> None:
        """Rebuild the panel in place to reflect new state. Tolerates the global
        rate-limit listener having already answered this interaction."""
        self.build()
        try:
            if not interaction.response.is_done():
                await interaction.response.edit_message(view=self)
                return
        except discord.InteractionResponded:
            pass
        except discord.HTTPException:
            return
        if self.message:
            try:
                await self.message.edit(view=self)
            except discord.HTTPException:
                pass

    async def _ack(self, interaction: Interaction) -> None:
        """Silently acknowledge, tolerating the global rate-limit listener
        having already answered this interaction (avoids a 40060)."""
        try:
            if not interaction.response.is_done():
                await interaction.response.defer()
        except (discord.InteractionResponded, discord.HTTPException):
            pass

    def _in_vc(self, interaction: Interaction, player: SlugPlayer) -> bool:
        member = interaction.user if isinstance(interaction.user, discord.Member) else None
        if member is None and player.guild:
            member = player.guild.get_member(interaction.user.id)
        member_vc = getattr(getattr(member, "voice", None), "channel", None)
        bot_vc = getattr(player.channel, "id", None)
        return bool(member_vc and bot_vc and member_vc.id == bot_vc)

    async def _require_active(self, interaction: Interaction) -> Optional[SlugPlayer]:
        """Return the player if it exists and the clicker is in its VC, else
        warn and return None."""
        player = self._safe_player()
        if not player or not player.is_connected:
            await self._toast(interaction, "Nothing is playing right now.", COLORS.WARN)
            return None
        if not self._in_vc(interaction, player):
            await self._toast(
                interaction, "Join my voice channel to use the controls.", COLORS.WARN
            )
            return None
        return player

    # ----- layout ----------------------------------------------------------

    def build(self) -> None:
        self.clear_items()
        player = self._safe_player()
        paused = bool(player and player.is_paused)
        loop_mode = player.loop_mode if player else "off"

        pause_label = "Resume" if paused else "Pause"
        repeat_style = (
            ButtonStyle.success
            if loop_mode == "track"
            else ButtonStyle.primary
            if loop_mode == "queue"
            else ButtonStyle.secondary
        )

        subtitle = "User-friendly controls" if self.level == "simple" else "Advanced controls"
        scope = (
            "Only you can use this panel."
            if self.is_personal
            else "Anyone in the voice channel can use this panel."
        )

        c = ui.Container(accent_colour=COLORS.NEUTRAL)
        # Title + subtitle as one TextDisplay to keep the component count under
        # the 40-per-message ceiling (advanced layout + paginated queue is tight).
        c.add_item(ui.TextDisplay(f"## Music Control Panel\n-# {subtitle} · {scope}"))
        c.add_item(ui.Separator())

        current = player.current if player else None
        if current:
            qn = len(player.queue)
            np_text = (
                f"**Now playing:** {format_track(current)}\n"
                f"-# Duration: {format_ms(current.length)} · {qn} song{'s' if qn != 1 else ''} in queue"
            )
            thumb = self._thumb(current)
            if thumb:
                c.add_item(
                    ui.Section(
                        ui.TextDisplay(np_text),
                        accessory=ui.Thumbnail(media=discord.UnfurledMediaItem(url=thumb)),
                    )
                )
            else:
                c.add_item(ui.TextDisplay(np_text))
        else:
            c.add_item(ui.TextDisplay("Nothing is playing — press **Play** to start."))
        c.add_item(ui.Separator())

        if self.level == "simple":
            c.add_item(
                ui.ActionRow(
                    self._btn("Play", "play", ButtonStyle.primary),
                    self._btn(pause_label, "pause", ButtonStyle.secondary),
                    self._btn("Next", "next", ButtonStyle.secondary),
                    self._btn("Queue", "queue", ButtonStyle.secondary),
                    self._btn("Stop", "stop", ButtonStyle.danger),
                )
            )
        else:
            c.add_item(
                ui.ActionRow(
                    self._btn("Play", "play", ButtonStyle.primary),
                    self._btn("Prev", "prev", ButtonStyle.secondary),
                    self._btn(pause_label, "pause", ButtonStyle.secondary),
                    self._btn("Next", "next", ButtonStyle.secondary),
                    self._btn("Queue", "queue", ButtonStyle.secondary),
                )
            )
            c.add_item(
                ui.ActionRow(
                    self._btn("Repeat", "repeat", repeat_style),
                    self._btn("Rewind", "rewind", ButtonStyle.secondary),
                    self._btn("Like", "like", ButtonStyle.secondary),
                    self._btn("Forward", "forward", ButtonStyle.secondary),
                    self._btn("Volume", "volume", ButtonStyle.secondary),
                )
            )
            c.add_item(
                ui.ActionRow(
                    self._btn("Playlists", "playlists", ButtonStyle.secondary),
                    self._btn("Shuffle", "shuffle", ButtonStyle.secondary),
                    self._btn("Stop", "stop", ButtonStyle.danger),
                    self._btn("Filters", "filters", ButtonStyle.secondary),
                    self._btn("Help", "help", ButtonStyle.secondary),
                )
            )

        c.add_item(ui.ActionRow(_PanelMoreSelect(self)))
        self.add_item(c)

        upcoming = queue_to_list(player) if player else []
        if upcoming:
            self._add_queue_container(upcoming)

    PER_PAGE = 10

    def _thumb(self, track) -> Optional[str]:
        thumb = getattr(track, "artwork_url", None) or getattr(track, "thumbnail", None)
        if not thumb and getattr(track, "identifier", None):
            uri = str(getattr(track, "uri", "")).lower()
            if "youtube" in uri or "youtu.be" in uri:
                thumb = f"https://img.youtube.com/vi/{track.identifier}/mqdefault.jpg"
        return thumb

    def _add_queue_container(self, upcoming: list) -> None:
        total_pages = max(1, -(-len(upcoming) // self.PER_PAGE))
        self.queue_page = max(0, min(self.queue_page, total_pages - 1))
        start = self.queue_page * self.PER_PAGE
        chunk = upcoming[start : start + self.PER_PAGE]
        lines = "\n".join(f"`{start + i + 1}.` {format_track(t)}" for i, t in enumerate(chunk))

        qc = ui.Container(accent_colour=COLORS.NEUTRAL)
        qc.add_item(
            ui.TextDisplay(f"### Up Next — {len(upcoming)} song{'s' if len(upcoming) != 1 else ''}")
        )
        qc.add_item(ui.Separator())
        qc.add_item(ui.TextDisplay(lines or "—"))
        if total_pages > 1:
            qc.add_item(ui.Separator())
            qc.add_item(ui.TextDisplay(f"-# Page {self.queue_page + 1}/{total_pages}"))
            prev_b = Button(
                label="Prev Page",
                style=ButtonStyle.secondary,
                custom_id=_cid("qprev"),
                disabled=self.queue_page == 0,
            )
            prev_b.callback = self._cb_qprev
            next_b = Button(
                label="Next Page",
                style=ButtonStyle.secondary,
                custom_id=_cid("qnext"),
                disabled=self.queue_page >= total_pages - 1,
            )
            next_b.callback = self._cb_qnext
            qc.add_item(ui.ActionRow(prev_b, next_b))
        self.add_item(qc)

    async def _cb_qprev(self, interaction: Interaction):
        self.queue_page = max(0, self.queue_page - 1)
        await self._rerender(interaction)

    async def _cb_qnext(self, interaction: Interaction):
        self.queue_page += 1
        await self._rerender(interaction)

    async def interaction_check(self, interaction: Interaction) -> bool:
        if interaction.extras.get("_rl_blocked"):
            return False
        if self.is_personal and interaction.user.id != self.invoker_id:
            try:
                await interaction.response.send_message("This isn't your panel.", ephemeral=True)
            except Exception:
                pass
            return False
        return True

    async def _cb_play(self, interaction: Interaction):
        await interaction.response.send_modal(_PlayModal(self))

    async def _cb_pause(self, interaction: Interaction):
        player = await self._require_active(interaction)
        if not player:
            return
        try:
            paused = player.is_paused
            await player.pause(not paused)
            if paused:
                player.touch()
        except Exception:
            return await self._toast(
                interaction, "Couldn't reach the audio node — try again.", COLORS.WARN
            )
        await self._rerender(interaction)

    async def _cb_next(self, interaction: Interaction):
        player = await self._require_active(interaction)
        if not player:
            return
        if player.loop_mode == "track":
            player.loop_mode = "off"
        player.touch()
        player._suppress_np_once = True
        await player.skip(force=True)
        await self._rerender(interaction)

    async def _cb_prev(self, interaction: Interaction):
        player = await self._require_active(interaction)
        if not player:
            return
        prev = getattr(player, "previous", None)
        if not prev:
            return await self._toast(
                interaction, "There's no previous track to go back to.", COLORS.WARN
            )
        player.touch()
        player._suppress_np_once = True
        try:
            current = player.current
            if current:
                player.queue.put_at(0, current)
            await player.play(prev)
        except Exception:
            return await self._toast(
                interaction, "Couldn't go back to the previous track.", COLORS.WARN
            )
        await self._ack(interaction)

    async def _cb_rewind(self, interaction: Interaction):
        player = await self._require_active(interaction)
        if not player:
            return
        await interaction.response.send_modal(_SeekOffsetModal(self, "rewind"))

    async def _cb_forward(self, interaction: Interaction):
        player = await self._require_active(interaction)
        if not player:
            return
        await interaction.response.send_modal(_SeekOffsetModal(self, "forward"))

    async def _cb_repeat(self, interaction: Interaction):
        player = await self._require_active(interaction)
        if not player:
            return
        modes = ["off", "track", "queue"]
        idx = modes.index(player.loop_mode) if player.loop_mode in modes else 0
        player.loop_mode = modes[(idx + 1) % len(modes)]
        await self._rerender(interaction)

    async def _cb_stop(self, interaction: Interaction):
        player = await self._require_active(interaction)
        if not player:
            return
        player.queue.reset()
        player.loop_mode = "off"
        await player.disconnect()
        await self._rerender(interaction)

    async def _cb_shuffle(self, interaction: Interaction):
        player = await self._require_active(interaction)
        if not player:
            return
        if player.queue.is_empty:
            return await self._toast(interaction, "The queue is empty.", COLORS.WARN)
        count = len(player.queue)
        player.queue.shuffle()
        await self._toast(interaction, f"Shuffled **{count}** track{'s' if count != 1 else ''}.")

    async def _cb_volume(self, interaction: Interaction):
        await interaction.response.send_modal(_VolumeModal(self))

    async def _cb_like(self, interaction: Interaction):
        player = self._safe_player()
        track = player.current if player else None
        if not track:
            return await self._toast(interaction, "Nothing is playing right now.", COLORS.WARN)
        exists = await self.bot.db.fetchval(
            "SELECT 1 FROM public.user_liked_songs WHERE user_id = $1 AND uri = $2",
            interaction.user.id,
            track.uri or "",
        )
        if not exists:
            await self.bot.db.execute(
                """INSERT INTO public.user_liked_songs (user_id, title, uri, author, duration_ms)
                   VALUES ($1, $2, $3, $4, $5) ON CONFLICT (user_id, uri) DO NOTHING""",
                interaction.user.id,
                track.title or "Unknown",
                track.uri or "",
                track.author or "Unknown",
                track.length or 0,
            )
            await self._toast(interaction, f"Added **{track.title}** to your liked songs.")
        else:
            await self._toast(
                interaction, f"**{track.title}** is already in your liked songs.", COLORS.WARN
            )

    async def _cb_queue(self, interaction: Interaction):
        player = self._safe_player()
        if not player or (player.queue.is_empty and not player.current):
            return await self._toast(interaction, "The queue is empty.", COLORS.WARN)
        view = QueueView(player, interaction.user.id, _QUEUE_TR)
        await interaction.response.send_message(view=view, ephemeral=True)

    async def _cb_playlists(self, interaction: Interaction):
        rows = await self.bot.db.fetch(
            """SELECT p.name, COUNT(t.id) AS count
               FROM public.user_playlists p
               LEFT JOIN public.playlist_tracks t ON t.playlist_id = p.id
               WHERE p.user_id = $1 GROUP BY p.id, p.name ORDER BY p.name""",
            interaction.user.id,
        )
        if not rows:
            return await self._toast(
                interaction,
                "You have no playlists yet. Create one with `playlist create <name>`.",
                COLORS.WARN,
            )
        desc = "\n".join(
            f"**{r['name']}** — {r['count']} track{'s' if r['count'] != 1 else ''}"
            for r in rows[:25]
        )
        c = ui.Container(
            ui.TextDisplay("### Your Playlists"),
            ui.Separator(),
            ui.TextDisplay(desc),
            accent_colour=COLORS.NEUTRAL,
        )
        v = ui.LayoutView()
        v.add_item(c)
        await interaction.response.send_message(view=v, ephemeral=True)

    async def _cb_filters(self, interaction: Interaction):
        tier = await get_guild_tier(self.bot, self.guild_id)
        if tier < TIER_PREMIUM:
            return await self._toast(
                interaction,
                f"Audio filters need the **{TIER_NAMES.get(TIER_PREMIUM, 'Premium')}** tier on this server.",
                COLORS.WARN,
            )
        player = self._safe_player()
        if not player or not player.is_connected:
            return await self._toast(interaction, "Nothing is playing right now.", COLORS.WARN)
        c = ui.Container(
            ui.TextDisplay("### Audio Filters"),
            ui.ActionRow(_PanelFilterSelect(self)),
            accent_colour=COLORS.NEUTRAL,
        )
        v = ui.LayoutView()
        v.add_item(c)
        await interaction.response.send_message(view=v, ephemeral=True)

    async def _cb_help(self, interaction: Interaction):
        c = ui.Container(
            ui.TextDisplay("### Music Panel — Help"),
            ui.Separator(),
            ui.TextDisplay(
                "**Play** — search and queue a song\n"
                "**Pause / Resume** — toggle playback\n"
                "**Prev** — restart the current track\n"
                "**Next** — skip to the next track\n"
                "**Rewind / Forward** — seek 10 seconds\n"
                "**Repeat** — cycle off / track / queue\n"
                "**Shuffle** — shuffle the queue\n"
                "**Like** — save the current track\n"
                "**Volume** — set volume (0–100)\n"
                "**Queue / Playlists** — view the queue or your playlists\n"
                "**Filters** — audio filters (Premium)\n"
                "**Stop** — stop and disconnect\n"
                "**More Features…** — lyrics, seek, autoplay, default platform & more"
            ),
            accent_colour=COLORS.NEUTRAL,
        )
        v = ui.LayoutView()
        v.add_item(c)
        await interaction.response.send_message(view=v, ephemeral=True)

    # ----- "More Features…" handlers --------------------------------------

    async def _more_lyrics(self, interaction: Interaction):
        player = self._safe_player()
        if not player or not player.current:
            return await self._toast(interaction, "Nothing is playing right now.", COLORS.WARN)
        await interaction.response.defer(ephemeral=True)
        current = player.current
        try:
            res = await player.fetch_lyrics()
        except Exception:
            res = None
        if not res:
            res = await fetch_fallback_lyrics(
                self.bot.session,
                getattr(current, "title", "") or "",
                getattr(current, "author", "") or "",
                getattr(current, "length", 0) or 0,
            )
        if not res:
            return await self._toast(
                interaction, "No lyrics found for the current track.", COLORS.WARN
            )
        text = getattr(res, "text", None)
        if not text and getattr(res, "lines", None):
            text = "\n".join((line.text or "") for line in res.lines)
        text = (text or "").strip()
        if not text:
            return await self._toast(
                interaction, "No lyrics found for the current track.", COLORS.WARN
            )
        text = text[:1800] + ("…" if len(text) > 1800 else "")
        c = ui.Container(
            ui.TextDisplay(f"### Lyrics — {format_track(player.current)}"),
            ui.Separator(),
            ui.TextDisplay(text),
            accent_colour=COLORS.NEUTRAL,
        )
        v = ui.LayoutView()
        v.add_item(c)
        await interaction.followup.send(view=v, ephemeral=True)

    async def _more_autoplay(self, interaction: Interaction):
        player = await self._require_active(interaction)
        if not player:
            return
        new_state = not player.autoplay_enabled
        player.set_autoplay(new_state)
        await self._toast(
            interaction,
            f"AutoPlay is now **{'on' if new_state else 'off'}**.",
            COLORS.APPROVE if new_state else COLORS.WARN,
        )

    async def _more_seek(self, interaction: Interaction):
        player = self._safe_player()
        if not player or not player.is_connected:
            return await self._toast(interaction, "Nothing is playing right now.", COLORS.WARN)
        await interaction.response.send_modal(_SeekModal(self))

    async def _more_repeat(self, interaction: Interaction):
        await self._cb_repeat(interaction)

    async def _more_shuffle(self, interaction: Interaction):
        await self._cb_shuffle(interaction)

    async def _more_filters(self, interaction: Interaction):
        await self._cb_filters(interaction)

    async def _more_volume(self, interaction: Interaction):
        await self._cb_volume(interaction)

    async def _more_playlists(self, interaction: Interaction):
        await self._cb_playlists(interaction)

    async def _more_source(self, interaction: Interaction):
        current = await self.cog.get_user_source(interaction.user.id)
        c = ui.Container(
            ui.TextDisplay(f"### Default Platform\nCurrent: **{current.title()}**"),
            ui.ActionRow(_PanelSourceSelect(self, current)),
            accent_colour=COLORS.NEUTRAL,
        )
        v = ui.LayoutView()
        v.add_item(c)
        await interaction.response.send_message(view=v, ephemeral=True)

    async def _more_disconnect(self, interaction: Interaction):
        await self._cb_stop(interaction)


# --------------------------------------------------------------------------
# Selects & modals used by the panel
# --------------------------------------------------------------------------


class _PanelMoreSelect(Select):
    def __init__(self, view: MusicPanelView):
        self._panel = view
        opts = _SIMPLE_MORE if view.level == "simple" else _ADVANCED_MORE
        options = [SelectOption(label=lbl, value=val, description=desc) for val, lbl, desc in opts]
        super().__init__(placeholder="More Features…", options=options, custom_id=_cid("more"))

    async def callback(self, interaction: Interaction):
        handler = getattr(self._panel, f"_more_{self.values[0]}", None)
        if handler is None:
            return await interaction.response.defer()
        await handler(interaction)


class _PanelSourceSelect(Select):
    _SOURCES = [(c.name, c.value) for c in SOURCE_CHOICES]  # Alfred: the working ones

    def __init__(self, view: MusicPanelView, current: str):
        self._panel = view
        options = [
            SelectOption(label=lbl, value=val, default=(val == current))
            for lbl, val in self._SOURCES
        ]
        super().__init__(
            placeholder="Choose your default platform…", options=options, min_values=1, max_values=1
        )

    async def callback(self, interaction: Interaction):
        selected = self.values[0]
        await self._panel.bot.db.execute(
            """INSERT INTO public.music_source (user_id, source) VALUES ($1, $2)
               ON CONFLICT (user_id) DO UPDATE SET source = EXCLUDED.source""",
            interaction.user.id,
            selected,
        )
        c = ui.Container(
            ui.TextDisplay(f"Default platform set to **{selected.title()}**."),
            accent_colour=COLORS.APPROVE,
        )
        v = ui.LayoutView()
        v.add_item(c)
        try:
            await interaction.response.edit_message(view=v)
        except (discord.InteractionResponded, discord.HTTPException):
            pass


class _PanelFilterSelect(Select):
    def __init__(self, view: MusicPanelView):
        self._panel = view
        current = getattr(view._safe_player(), "current_filter", "None")
        options = [
            SelectOption(label="Bass Boost", value="bass", default=current == "bass"),
            SelectOption(label="Nightcore", value="nightcore", default=current == "nightcore"),
            SelectOption(label="Vaporwave", value="vaporwave", default=current == "vaporwave"),
            SelectOption(label="Pop", value="pop", default=current == "pop"),
            SelectOption(label="Soft", value="soft", default=current == "soft"),
            SelectOption(label="Treble Boost", value="treble", default=current == "treble"),
            SelectOption(label="Karaoke", value="karaoke", default=current == "karaoke"),
            SelectOption(label="8D", value="8d", default=current == "8d"),
            SelectOption(label="Tremolo", value="tremolo", default=current == "tremolo"),
            SelectOption(label="Vibrato", value="vibrato", default=current == "vibrato"),
            SelectOption(label="Reset Filters", value="reset"),
        ]
        super().__init__(
            placeholder="Apply an audio filter…", options=options, min_values=1, max_values=1
        )

    async def callback(self, interaction: Interaction):
        player = self._panel._safe_player()
        if not player:
            return await interaction.response.defer()
        from fluxwave import Filters

        value = self.values[0]
        if value == "reset":
            await player.clear_filters(seek=True)
            player.current_filter = "None"
        elif value == "bass":
            await player.set_filters(Filters().bass_boost(), seek=True)
            player.current_filter = "bass"
        elif value == "nightcore":
            await player.set_filters(Filters().nightcore(), seek=True)
            player.current_filter = "nightcore"
        elif value == "vaporwave":
            await player.set_filters(Filters().vaporwave(), seek=True)
            player.current_filter = "vaporwave"
        elif value == "pop":
            bands = [
                {"band": 0, "gain": -0.1},
                {"band": 1, "gain": 0.05},
                {"band": 2, "gain": 0.1},
                {"band": 3, "gain": 0.15},
            ]
            await player.set_filters(Filters().set_equalizer(bands), seek=True)
            player.current_filter = "pop"
        elif value == "soft":
            await player.set_filters(Filters().set_low_pass(smoothing=20.0), seek=True)
            player.current_filter = "soft"
        elif value == "treble":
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
            player.current_filter = "treble"
        elif value == "karaoke":
            await player.set_filters(
                Filters().set_karaoke(
                    level=1.0, mono_level=1.0, filter_band=220.0, filter_width=100.0
                ),
                seek=True,
            )
            player.current_filter = "karaoke"
        elif value == "8d":
            await player.set_filters(Filters().set_rotation(rotation_hz=0.2), seek=True)
            player.current_filter = "8d"
        elif value == "tremolo":
            await player.set_filters(Filters().set_tremolo(frequency=2.0, depth=0.5), seek=True)
            player.current_filter = "tremolo"
        elif value == "vibrato":
            await player.set_filters(Filters().set_vibrato(frequency=2.0, depth=0.5), seek=True)
            player.current_filter = "vibrato"

        label = "removed" if value == "reset" else f"set to **{value}**"
        c = ui.Container(ui.TextDisplay(f"Filter {label}."), accent_colour=COLORS.APPROVE)
        v = ui.LayoutView()
        v.add_item(c)
        try:
            await interaction.response.edit_message(view=v)
        except (discord.InteractionResponded, discord.HTTPException):
            pass


class _PlayModal(Modal, title="Play a song"):
    def __init__(self, view: MusicPanelView):
        super().__init__()
        self._panel = view
        self.query = TextInput(
            label="Song name or link",
            placeholder="e.g. Phantom By EsdeeKid",
            style=TextStyle.short,
            required=True,
            max_length=400,
        )
        self.add_item(self.query)

    async def on_submit(self, interaction: Interaction):
        panel = self._panel
        cog = panel.cog
        guild = interaction.guild or panel.bot.get_guild(panel.guild_id)
        member = interaction.user if isinstance(interaction.user, discord.Member) else None
        if member is None and guild:
            member = guild.get_member(interaction.user.id)
        if not guild or not member or not member.voice or not member.voice.channel:
            return await panel._toast(interaction, "Join a voice channel first.", COLORS.WARN)

        await interaction.response.defer(ephemeral=True)

        player = guild.voice_client
        if not isinstance(player, SlugPlayer) or player.destroyed:
            try:
                player = await member.voice.channel.connect(cls=SlugPlayer, self_deaf=True)
            except Exception as e:
                return await panel._toast(
                    interaction, f"Couldn't join your channel: {e}", COLORS.DENY
                )
            player.text_channel = (
                guild.get_channel(panel.channel_id) if panel.channel_id else interaction.channel
            )
            await cog.apply_247(player)
        elif not panel._in_vc(interaction, player):
            return await panel._toast(
                interaction, "Join my voice channel to queue songs.", COLORS.WARN
            )

        player.last_requester = interaction.user.id
        player.touch()
        if not panel.is_personal:
            player._suppress_np_once = True

        query = self.query.value.strip()
        if query.startswith(("http://", "https://")):
            search = query
            if "spotify.com" in query:
                search = query.split("?")[0].split("&")[0]
            elif "apple.com" in query:
                search = query.split("?")[0]
            candidates = [search]
        else:
            prefix = await cog.get_search_prefix(interaction.user.id)
            candidates = [f"{prefix}{query}", f"ytmsearch:{query}"]

        was_playing = player.is_playing
        result = None
        for cand in candidates:
            try:
                result = await player.enqueue(cand, source=None)
            except Exception as e:
                log.error("Panel play search failed for %s: %s", cand, e)
                result = None
            if result and result.added:
                break

        if not result or not result.added:
            return await panel._toast(
                interaction, f"No results found for **{query}**.", COLORS.DENY
            )

        if result.playlist is not None:
            msg = f"Added **{result.added}** tracks from **{result.playlist.name}**."
        else:
            msg = f"Added **{result.first_track.title}** to the queue."
        await panel._toast(interaction, msg)

        if not was_playing:
            await player.skip(force=True)
        else:
            # Already playing — reflect the new queue on the panel right away.
            # (When not playing, the upcoming track_start event refreshes it.)
            await cog.refresh_panel(panel.guild_id)


class _VolumeModal(Modal, title="Set volume"):
    def __init__(self, view: MusicPanelView):
        super().__init__()
        self._panel = view
        player = view._safe_player()
        self.level = TextInput(
            label="Volume (0–100)",
            placeholder="e.g. 70",
            default=str(player.volume) if player else "",
            style=TextStyle.short,
            required=True,
            max_length=3,
        )
        self.add_item(self.level)

    async def on_submit(self, interaction: Interaction):
        panel = self._panel
        try:
            level = int(self.level.value.strip())
        except ValueError:
            return await panel._toast(
                interaction, "Please enter a number between 0 and 100.", COLORS.WARN
            )
        if not 0 <= level <= 100:
            return await panel._toast(interaction, "Volume must be between 0 and 100.", COLORS.WARN)
        player = panel._safe_player()
        if not player or not player.is_connected:
            return await panel._toast(interaction, "Nothing is playing right now.", COLORS.WARN)
        if not panel._in_vc(interaction, player):
            return await panel._toast(
                interaction, "Join my voice channel to change the volume.", COLORS.WARN
            )
        try:
            await player.set_volume(level)
        except Exception:
            return await panel._toast(
                interaction, "Couldn't reach the audio node — try again.", COLORS.WARN
            )
        await panel._toast(interaction, f"Volume set to **{level}%**.")


class _SeekModal(Modal, title="Seek"):
    def __init__(self, view: MusicPanelView):
        super().__init__()
        self._panel = view
        self.position = TextInput(
            label="Position (mm:ss, seconds, or +/-seconds)",
            placeholder="e.g. 1:30, 90, +15, -10",
            style=TextStyle.short,
            required=True,
            max_length=10,
        )
        self.add_item(self.position)

    async def on_submit(self, interaction: Interaction):
        panel = self._panel
        player = panel._safe_player()
        if not player or not player.is_connected:
            return await panel._toast(interaction, "Nothing is playing right now.", COLORS.WARN)
        if not panel._in_vc(interaction, player):
            return await panel._toast(interaction, "Join my voice channel to seek.", COLORS.WARN)

        raw = self.position.value.strip()
        try:
            if raw.startswith(("+", "-")):
                target = int(player.position) + int(raw) * 1000
            elif ":" in raw:
                mm, ss = raw.split(":", 1)
                target = (int(mm) * 60 + int(ss)) * 1000
            else:
                target = int(raw) * 1000
        except ValueError:
            return await panel._toast(
                interaction,
                "Couldn't read that position. Try `1:30`, `90`, `+15` or `-10`.",
                COLORS.WARN,
            )

        length = int(getattr(player.current, "length", 0) or 0)
        target = max(0, target)
        if length:
            target = min(target, length)
        try:
            await player.seek(target)
        except Exception:
            return await panel._toast(interaction, "Couldn't seek — try again.", COLORS.WARN)
        await panel._toast(interaction, f"Seeked to **{format_ms(target)}**.")


class _SeekOffsetModal(Modal):
    def __init__(self, view: MusicPanelView, direction: str):
        super().__init__(title="Rewind" if direction == "rewind" else "Forward")
        self._panel = view
        self._direction = direction
        verb = "back" if direction == "rewind" else "forward"
        self.amount = TextInput(
            label=f"How far to skip {verb}? (seconds or mm:ss)",
            placeholder="e.g. 30 or 1:15",
            style=TextStyle.short,
            required=True,
            max_length=10,
        )
        self.add_item(self.amount)

    async def on_submit(self, interaction: Interaction):
        panel = self._panel
        player = panel._safe_player()
        if not player or not player.is_connected:
            return await panel._toast(interaction, "Nothing is playing right now.", COLORS.WARN)
        if not panel._in_vc(interaction, player):
            return await panel._toast(interaction, "Join my voice channel to seek.", COLORS.WARN)

        raw = self.amount.value.strip().lstrip("+-")
        try:
            if ":" in raw:
                mm, ss = raw.split(":", 1)
                offset = (int(mm) * 60 + int(ss)) * 1000
            else:
                offset = int(round(float(raw) * 1000))
        except ValueError:
            return await panel._toast(
                interaction, "Couldn't read that amount. Try `30` or `1:15`.", COLORS.WARN
            )

        if offset <= 0:
            return await panel._toast(
                interaction, "Enter an amount greater than zero.", COLORS.WARN
            )

        position = int(player.position)
        length = int(getattr(player.current, "length", 0) or 0)
        if self._direction == "rewind":
            target = max(0, position - offset)
        else:
            target = position + offset
            if length:
                target = min(target, length)

        try:
            await player.seek(target)
        except Exception:
            return await panel._toast(interaction, "Couldn't seek — try again.", COLORS.WARN)

        verb = "Rewound" if self._direction == "rewind" else "Skipped forward"
        await panel._toast(interaction, f"{verb} to **{format_ms(target)}**.")


class _TypeSelect(Select):
    def __init__(self, wizard: "PanelSetupWizard"):
        self._wizard = wizard
        super().__init__(
            placeholder="Choose a panel type…",
            options=[
                SelectOption(
                    label="Personal Panel",
                    value="personal",
                    description="Sent to your DMs · only you can use it",
                ),
                SelectOption(
                    label="Master Panel",
                    value="master",
                    description="Posted in a channel · everyone can use it (one per server)",
                ),
            ],
            min_values=1,
            max_values=1,
        )

    async def callback(self, interaction: Interaction):
        wiz = self._wizard
        choice = self.values[0]
        if choice == "master":
            member = wiz.guild.get_member(interaction.user.id)
            perms = member.guild_permissions if member else None
            if not perms or not (perms.manage_guild or perms.administrator):
                return await interaction.response.send_message(
                    "You need the **Manage Server** permission to create a master panel.",
                    ephemeral=True,
                )
        wiz.panel_type = choice
        wiz.step = 1
        await wiz._apply(interaction)


class _LevelSelect(Select):
    def __init__(self, wizard: "PanelSetupWizard"):
        self._wizard = wizard
        super().__init__(
            placeholder="Choose a layout…",
            options=[
                SelectOption(
                    label="Simple (User-Friendly)",
                    value="simple",
                    description="5 core buttons + More Features",
                ),
                SelectOption(
                    label="Advanced (Quick-Actions)",
                    value="advanced",
                    description="Full control grid + More Features",
                ),
            ],
            min_values=1,
            max_values=1,
        )

    async def callback(self, interaction: Interaction):
        wiz = self._wizard
        wiz.level = self.values[0]
        if wiz.panel_type == "master":
            wiz.step = 2
            await wiz._apply(interaction)
        else:
            await wiz.finish_personal(interaction)


class _PanelChannelSelect(ChannelSelect):
    def __init__(self, wizard: "PanelSetupWizard"):
        self._wizard = wizard
        super().__init__(
            channel_types=[discord.ChannelType.text, discord.ChannelType.news],
            placeholder="Choose a channel for the master panel…",
            min_values=1,
            max_values=1,
        )

    async def callback(self, interaction: Interaction):
        await self._wizard.finish_master(interaction, self.values[0])


class PanelSetupWizard(ui.LayoutView):
    def __init__(self, cog: "Music", ctx):
        super().__init__(timeout=300)
        self.cog = cog
        self.bot = cog.bot
        self.ctx = ctx
        self.guild = ctx.guild
        self.author_id = ctx.author.id
        self.step = 0
        self.panel_type: Optional[str] = None
        self.level: Optional[str] = None
        self.done_text: Optional[str] = None
        self.message = None
        self.build()

    async def interaction_check(self, interaction: Interaction) -> bool:
        if interaction.extras.get("_rl_blocked"):
            return False
        if interaction.user.id != self.author_id:
            await interaction.response.send_message("This isn't your setup menu.", ephemeral=True)
            return False
        return True

    async def _apply(self, interaction: Interaction) -> None:
        self.build()
        try:
            if not interaction.response.is_done():
                await interaction.response.edit_message(view=self)
                return
        except discord.InteractionResponded:
            pass
        if self.message:
            try:
                await self.message.edit(view=self)
            except discord.HTTPException:
                pass

    def _total_steps(self) -> int:
        return 3 if self.panel_type == "master" else 2

    def _back_btn(self) -> Button:
        btn = Button(label="Back", style=ButtonStyle.secondary)
        btn.callback = self._back
        return btn

    def build(self) -> None:
        self.clear_items()
        c = ui.Container(accent_colour=COLORS.NEUTRAL)
        c.add_item(ui.TextDisplay("## Music Panel Setup"))

        if self.step == 3:
            c.add_item(ui.Separator())
            c.add_item(ui.TextDisplay(self.done_text or "Done."))
            self.add_item(c)
            return

        c.add_item(ui.TextDisplay(f"-# Step {self.step + 1} of {self._total_steps()}"))
        c.add_item(ui.Separator())

        if self.step == 0:
            c.add_item(
                ui.TextDisplay(
                    "Choose which panel to create:\n\n"
                    "**Personal** — sent to your DMs, only you can use it. Stops working when the bot restarts.\n"
                    "**Master** — posted in a channel, anyone in the server can use it, and it survives restarts. "
                    "Only one master panel per server."
                )
            )
            c.add_item(ui.ActionRow(_TypeSelect(self)))
        elif self.step == 1:
            c.add_item(
                ui.TextDisplay(
                    "Choose a layout:\n\n"
                    "**Simple** — Play, Pause/Resume, Next, Queue, Stop + a More Features menu.\n"
                    "**Advanced** — the full control grid (Prev, Rewind, Forward, Repeat, Shuffle, "
                    "Like, Volume, Filters, Help…) + a More Features menu."
                )
            )
            c.add_item(ui.ActionRow(_LevelSelect(self)))
            c.add_item(ui.ActionRow(self._back_btn()))
        elif self.step == 2:
            c.add_item(
                ui.TextDisplay("Pick the channel where the **master** panel should be posted.")
            )
            c.add_item(ui.ActionRow(_PanelChannelSelect(self)))
            c.add_item(ui.ActionRow(self._back_btn()))

        self.add_item(c)

    async def _back(self, interaction: Interaction):
        self.step = max(0, self.step - 1)
        await self._apply(interaction)

    async def finish_personal(self, interaction: Interaction):
        view = MusicPanelView(
            self.cog,
            level=self.level or "advanced",
            guild_id=self.guild.id,
            channel_id=self.ctx.channel.id,
            invoker_id=self.author_id,
        )
        self.done_text = "Your **personal** panel is below — only you can see it. It won't survive a bot restart."
        self.step = 3
        self.build()
        if not interaction.response.is_done():
            try:
                await interaction.response.edit_message(view=self)
            except discord.HTTPException:
                pass
        elif self.message:
            try:
                await self.message.edit(view=self)
            except discord.HTTPException:
                pass
        try:
            view.message = await interaction.followup.send(view=view, ephemeral=True)
        except discord.HTTPException:
            pass

    async def finish_master(self, interaction: Interaction, raw_channel):
        member = self.guild.get_member(self.author_id)
        perms = member.guild_permissions if member else None
        if not perms or not (perms.manage_guild or perms.administrator):
            return await interaction.response.send_message(
                "You need the **Manage Server** permission to create a master panel.",
                ephemeral=True,
            )

        channel = self.guild.get_channel(raw_channel.id)
        if channel is None:
            return await interaction.response.send_message(
                "I can't find that channel.", ephemeral=True
            )

        perms_here = channel.permissions_for(self.guild.me)
        if not (perms_here.send_messages and perms_here.view_channel):
            return await interaction.response.send_message(
                f"I don't have permission to send messages in {channel.mention}.",
                ephemeral=True,
            )

        # Remove any existing master panel (one per guild).
        existing = await self.bot.db.fetchrow(
            "SELECT channel_id, message_id FROM public.music_panels WHERE guild_id = $1",
            self.guild.id,
        )
        if existing:
            old_channel = self.guild.get_channel(existing["channel_id"])
            if old_channel:
                try:
                    old_msg = await old_channel.fetch_message(existing["message_id"])
                    await old_msg.delete()
                except Exception:
                    pass

        view = MusicPanelView(
            self.cog,
            level=self.level or "advanced",
            guild_id=self.guild.id,
            channel_id=channel.id,
        )
        try:
            panel_msg = await channel.send(view=view)
        except discord.Forbidden:
            return await interaction.response.send_message(
                f"I don't have permission to send messages in {channel.mention}.",
                ephemeral=True,
            )
        view.message = panel_msg

        await self.bot.db.execute(
            """INSERT INTO public.music_panels (guild_id, channel_id, message_id, level, created_by)
               VALUES ($1, $2, $3, $4, $5)
               ON CONFLICT (guild_id) DO UPDATE SET
                   channel_id = EXCLUDED.channel_id,
                   message_id = EXCLUDED.message_id,
                   level = EXCLUDED.level,
                   created_by = EXCLUDED.created_by,
                   created_at = NOW()""",
            self.guild.id,
            channel.id,
            panel_msg.id,
            self.level or "advanced",
            self.author_id,
        )
        try:
            self.bot.add_view(view, message_id=panel_msg.id)
        except Exception:
            log.exception(
                "[music-panel] failed to register persistent view for guild %s", self.guild.id
            )

        self.done_text = (
            f"Master panel created in {channel.mention}. Everyone in the server can use it. 🎶"
        )
        self.step = 3
        await self._apply(interaction)

    async def on_timeout(self):
        if self.message:
            try:
                await self.message.edit(view=None)
            except Exception:
                pass
