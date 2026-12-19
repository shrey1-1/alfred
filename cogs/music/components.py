# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

from typing import TYPE_CHECKING

import asyncio
import json
import logging
import random
import re
import time
from contextlib import suppress
from datetime import timedelta
from typing import Union
from urllib.parse import quote

import aiohttp
import discord
import fluxwave
from discord import (
    ButtonStyle,
    Embed,
    Interaction,
    PartialEmoji,
    SelectOption,
    TextStyle,
    app_commands,
    ui,
)
from discord.ui import Button, Modal, Select, TextInput

from bot.slug.compat import log
from bot.slug.compat import resolve_locale, tr
from cogs.music.helpers import format_ms, format_track, queue_to_list
from cogs.music.models import PlayFlags, SlugPlayer
from bot.slug.compat import COLORS, EMOJIS

if TYPE_CHECKING:
    from cogs.music.music import Music


class _LyricLine:
    __slots__ = ("timestamp", "text")

    def __init__(self, timestamp, text):
        self.timestamp = timestamp
        self.text = text


class _LrcLyrics:
    def __init__(self, synced, lines, text):
        self.synced = synced
        self.lines = lines
        self.text = text

    def at(self, position):
        current = None
        for line in self.lines:
            if line.timestamp is None:
                continue
            if line.timestamp <= position:
                current = line
            else:
                break
        return current


_LRC_TIMESTAMP = re.compile(r"\[(\d+):(\d{1,2})(?:[.:](\d{1,3}))?\]")


def _parse_lrc(text):
    lines = []
    for raw in text.splitlines():
        stamps = list(_LRC_TIMESTAMP.finditer(raw))
        if not stamps:
            continue
        content = _LRC_TIMESTAMP.sub("", raw).strip()
        for match in stamps:
            minutes = int(match.group(1))
            seconds = int(match.group(2))
            fraction = (match.group(3) or "0").ljust(3, "0")[:3]
            ms = (minutes * 60 + seconds) * 1000 + int(fraction)
            lines.append(_LyricLine(ms, content))
    lines.sort(key=lambda line: line.timestamp)
    return lines


def _clean_lyric_title(title):
    if not title:
        return ""
    cleaned = re.sub(r"\([^)]*\)|\[[^\]]*\]", "", title)
    cleaned = re.sub(
        r"(?i)\b(official|music|lyric|lyrics|video|audio|visualizer|hd|4k|mv|remaster(?:ed)?)\b",
        "",
        cleaned,
    )
    cleaned = re.sub(r"(?i)\b(feat\.?|ft\.?|featuring)\b.*$", "", cleaned)
    cleaned = cleaned.replace("|", " ")
    return re.sub(r"\s+", " ", cleaned).strip(" -–—")


def _clean_lyric_author(author):
    if not author:
        return ""
    cleaned = re.sub(r"(?i)\s*-\s*topic$", "", author)
    cleaned = re.sub(r"(?i)\bvevo\b", "", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


def _lrclib_to_lyrics(data):
    if not isinstance(data, dict):
        return None
    synced = data.get("syncedLyrics")
    if synced:
        lines = _parse_lrc(synced)
        if lines:
            return _LrcLyrics(True, lines, "\n".join(line.text for line in lines if line.text))
    plain = data.get("plainLyrics")
    if plain:
        return _LrcLyrics(False, [], plain)
    return None


async def fetch_fallback_lyrics(session, title, author, length_ms):
    title = _clean_lyric_title(title)
    author = _clean_lyric_author(author)
    if not title:
        return None
    headers = {"User-Agent": "Alfred-bot (https://github.com/shrey1-1/alfred)"}
    params = {"track_name": title, "artist_name": author}
    if length_ms:
        params["duration"] = str(round(length_ms / 1000))
    try:
        async with session.get(
            "https://lrclib.net/api/get",
            params=params,
            headers=headers,
            timeout=aiohttp.ClientTimeout(total=10),
        ) as resp:
            if resp.status == 200:
                got = _lrclib_to_lyrics(await resp.json())
                if got:
                    return got
    except Exception:
        pass
    query = f"{title} {author}".strip()
    try:
        async with session.get(
            "https://lrclib.net/api/search",
            params={"q": query},
            headers=headers,
            timeout=aiohttp.ClientTimeout(total=10),
        ) as resp:
            if resp.status != 200:
                return None
            results = await resp.json()
    except Exception:
        return None
    fallback = None
    for item in results or []:
        candidate = _lrclib_to_lyrics(item)
        if not candidate:
            continue
        if candidate.synced:
            return candidate
        if fallback is None:
            fallback = candidate
    return fallback


class NowPlayingView(ui.LayoutView):
    def __init__(
        self,
        cog: "Music",
        player: SlugPlayer,
        track: fluxwave.Track,
        *,
        from_playlist: str = None,
        playlist_url: str = None,
        timeout: float = None,
        notification: str = None,
        filter_labels: dict = None,
        button_labels: dict = None,
        footer_label: str = None,
    ):
        super().__init__(timeout=timeout)
        self.cog = cog
        self.player = player
        self.track = track
        self.from_playlist = from_playlist
        self.playlist_url = playlist_url
        self.notification = notification
        self.filter_labels = filter_labels
        self.button_labels = button_labels or {}
        self.footer_label = footer_label
        self.message = None
        self.bot = cog.bot
        self.lyrics_data = None
        self.lyrics_source = None
        self.lyrics_enabled = False
        self._refresh_lock = asyncio.Lock()
        self._cooldowns: dict[int, float] = {}
        self._lyrics_fetched = False
        self._lyrics_task = None
        self.build_layout()

    async def _fetch_lyrics_background(self):
        try:
            res = None
            try:
                res = await self.player.fetch_lyrics()
            except Exception:
                res = None
            if not res or not getattr(res, "synced", False):
                fallback = await fetch_fallback_lyrics(
                    self.bot.session,
                    getattr(self.track, "title", "") or "",
                    getattr(self.track, "author", "") or "",
                    getattr(self.track, "length", 0) or 0,
                )
                if fallback is not None and (res is None or fallback.synced):
                    res = fallback
            if res:
                self.lyrics_data = res
                self.lyrics_source = "synced" if getattr(res, "synced", False) else "plain"
        except Exception as e:
            log.error("Lyrics fetch error: %s", e)
        finally:
            self._lyrics_fetched = True

    async def lyrics_loop(self):
        try:
            if not self._lyrics_fetched:
                await self._fetch_lyrics_background()

            if not getattr(self.lyrics_data, "synced", False):
                return

            while not self.message:
                import asyncio

                await asyncio.sleep(0.5)
                if self.is_finished():
                    return

            last_timestamp = -2
            while self.message and not self.bot.is_closed():
                import asyncio

                if (
                    self.is_finished()
                    or not self.player
                    or not self.player.is_connected
                    or self.player.current != self.track
                ):
                    break
                if not self.lyrics_enabled:
                    break

                line = self.lyrics_data.at(self.player.position)
                curr_ts = getattr(line, "timestamp", -1) if line else -1
                if curr_ts != last_timestamp:
                    last_timestamp = curr_ts
                    async with self._refresh_lock:
                        await self.refresh_message()

                await asyncio.sleep(0.5)
        except asyncio.CancelledError:
            pass
        except Exception as e:
            log.error("Lyrics loop error: %s", e)

    async def refresh_message(self):
        if not self.message:
            return

        self.clear_items()
        self.build_layout()
        try:
            await self.message.edit(view=self)
        except discord.HTTPException:
            pass

    def build_layout(self):
        if self.lyrics_enabled and self.lyrics_data:
            if getattr(self.lyrics_data, "synced", False):
                line = self.lyrics_data.at(self.player.position)
                idx = (
                    self.lyrics_data.lines.index(line)
                    if line and line in self.lyrics_data.lines
                    else -1
                )
                start = max(0, idx - 2)
                end = min(len(self.lyrics_data.lines), idx + 3)

                if end - start < 5:
                    if start == 0:
                        end = min(len(self.lyrics_data.lines), 5)
                    elif end == len(self.lyrics_data.lines):
                        start = max(0, len(self.lyrics_data.lines) - 5)

                lyrics_items = [
                    ui.TextDisplay(
                        f"### {EMOJIS.SPOTIFY.ICON} {self.button_labels.get('lyrics_live_title', '**Live Lyrics**')}"
                    ),
                    ui.Separator(),
                ]

                for i in range(start, end):
                    l_obj = self.lyrics_data.lines[i]
                    text = (l_obj.text or "").strip()
                    if i == idx:
                        if not text or re.match(r"^\[?Instrumental\]?$", text, re.I):
                            text = self.button_labels.get(
                                "instrumental_marker", "?? **Instrumental** ??"
                            )
                        lyrics_items.append(ui.Separator())
                        lyrics_items.append(ui.TextDisplay(f"## {text}"))
                        lyrics_items.append(ui.Separator())
                    else:
                        if not text:
                            text = "?"
                        lyrics_items.append(ui.TextDisplay(text))

                lyrics_c = ui.Container(*lyrics_items, accent_colour=COLORS.SPOTIFY)
                self.add_item(lyrics_c)
            else:
                lyrics = self.lyrics_data.text
                if lyrics:
                    clean_lyrics = re.sub(
                        r"(?i)(See upcoming|Get tickets|You might also like|Embed|Share|Lyrics).*$",
                        "",
                        lyrics,
                        flags=re.MULTILINE | re.DOTALL,
                    ).strip()
                    lyrics = clean_lyrics[:1000] + ("..." if len(clean_lyrics) > 1000 else "")
                    lyrics_c = ui.Container(
                        ui.TextDisplay(
                            f"### {EMOJIS.SPOTIFY.ICON} {self.button_labels.get('lyrics_title', '**Lyrics**')}"
                        ),
                        ui.Separator(),
                        ui.TextDisplay(lyrics),
                        accent_colour=COLORS.SPOTIFY,
                    )
                    self.add_item(lyrics_c)

        desc = ""
        if self.notification:
            desc += f"{self.notification}\n\n"
        else:
            desc += f"{EMOJIS.SPOTIFY.ICON} Playing **{format_track(self.track)}**"

            if self.from_playlist:
                pl_name = self.from_playlist.strip()
                pl_url = self.playlist_url.strip() if self.playlist_url else None
                pl_part = f"[{pl_name}]" if pl_url else f"**{pl_name}**"
                desc += f" From {pl_part}"

        thumb = getattr(self.track, "thumbnail", None)
        if not thumb and hasattr(self.track, "identifier"):
            if (
                "youtube" in str(getattr(self.track, "uri", "")).lower()
                or "youtu.be" in str(getattr(self.track, "uri", "")).lower()
            ):
                thumb = f"https://img.youtube.com/vi/{self.track.identifier}/mqdefault.jpg"
            elif "spotify" in str(getattr(self.track, "uri", "")).lower():
                thumb = getattr(self.track, "artwork_url", None)

        if thumb:
            section = ui.Section(
                ui.TextDisplay(desc),
                accessory=ui.Thumbnail(media=discord.UnfurledMediaItem(url=thumb)),
            )
            main_c = ui.Container(
                section,
                accent_colour=COLORS.NEUTRAL,
            )
        else:
            main_c = ui.Container(
                ui.TextDisplay(desc),
                accent_colour=COLORS.NEUTRAL,
            )

        dur_str = format_ms(self.track.length)
        q_size = len(self.player.queue)
        if self.footer_label:
            footer = self.footer_label.replace("{duration}", dur_str).replace(
                "{count}", str(q_size)
            )
        else:
            footer = f"Duration: {dur_str} • {q_size} songs in queue"

        main_c.add_item(ui.Separator())
        main_c.add_item(ui.TextDisplay(f"-# {footer}"))

        row1 = ui.ActionRow(
            self._create_button(
                EMOJIS.AUDIO.PAUSE if not self.player.is_paused else EMOJIS.AUDIO.RESUME,
                self.pause_resume,
                ButtonStyle.secondary,
                "np:pause",
            ),
            self._create_button(EMOJIS.AUDIO.SKIP, self.skip_btn, ButtonStyle.secondary, "np:skip"),
            self._create_button(
                EMOJIS.AUDIO.REPEAT,
                self.loop_btn,
                ButtonStyle.success
                if self.player.loop_mode == "track"
                else ButtonStyle.primary
                if self.player.loop_mode == "queue"
                else ButtonStyle.secondary,
                "np:loop",
            ),
            self._create_button(
                self.button_labels.get("stop", "Stop"), self.stop_btn, ButtonStyle.danger, "np:stop"
            ),
        )

        lyrics_style = ButtonStyle.success if self.lyrics_enabled else ButtonStyle.secondary
        row2 = ui.ActionRow(
            self._create_button("-", self.vol_down, ButtonStyle.secondary, "np:vol_down"),
            self._create_button("+", self.vol_up, ButtonStyle.secondary, "np:vol_up"),
            self._create_button(
                EMOJIS.SPOTIFY.FAVORITE, self.like_btn, ButtonStyle.secondary, "np:like"
            ),
            self._create_button(
                self.button_labels.get("lyrics", "Lyrics"),
                self.lyrics_toggle,
                lyrics_style,
                "np:lyrics",
            ),
            self._create_button(
                self.button_labels.get("playlist", "Playlist"),
                self.playlist_btn,
                ButtonStyle.primary,
                "np:playlist",
            ),
        )

        main_c.add_item(row1)
        main_c.add_item(row2)

        if self.filter_labels:

            class FilterSelect(ui.Select):
                def __init__(self, view: "NowPlayingView", labels: dict):
                    options = [
                        discord.SelectOption(
                            label=labels["BASS_BOOST"],
                            value="bass",
                            default=view.player.current_filter == "bass",
                        ),
                        discord.SelectOption(
                            label=labels["NIGHTCORE"],
                            value="nightcore",
                            default=view.player.current_filter == "nightcore",
                        ),
                        discord.SelectOption(
                            label=labels["VAPORWAVE"],
                            value="vaporwave",
                            default=view.player.current_filter == "vaporwave",
                        ),
                        discord.SelectOption(
                            label=labels["POP"],
                            value="pop",
                            default=view.player.current_filter == "pop",
                        ),
                        discord.SelectOption(
                            label=labels["SOFT"],
                            value="soft",
                            default=view.player.current_filter == "soft",
                        ),
                        discord.SelectOption(
                            label=labels["TREBLE_BOOST"],
                            value="treble",
                            default=view.player.current_filter == "treble",
                        ),
                        discord.SelectOption(
                            label=labels["KARAOKE"],
                            value="karaoke",
                            default=view.player.current_filter == "karaoke",
                        ),
                        discord.SelectOption(
                            label=labels["8D"],
                            value="8d",
                            default=view.player.current_filter == "8d",
                        ),
                        discord.SelectOption(
                            label=labels["TREMOLO"],
                            value="tremolo",
                            default=view.player.current_filter == "tremolo",
                        ),
                        discord.SelectOption(
                            label=labels["VIBRATO"],
                            value="vibrato",
                            default=view.player.current_filter == "vibrato",
                        ),
                        discord.SelectOption(label=labels["RESET"], value="reset"),
                    ]
                    super().__init__(
                        placeholder=labels["LABEL"], options=options, custom_id="np:filters"
                    )
                    self.view_obj = view

                async def callback(self, interaction: discord.Interaction):
                    if not self.view_obj.player:
                        return await interaction.response.defer()

                    value = self.values[0]
                    player = self.view_obj.player

                    from fluxwave import Filters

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
                        await player.set_filters(
                            Filters().set_tremolo(frequency=2.0, depth=0.5), seek=True
                        )
                        player.current_filter = "tremolo"
                    elif value == "vibrato":
                        await player.set_filters(
                            Filters().set_vibrato(frequency=2.0, depth=0.5), seek=True
                        )
                        player.current_filter = "vibrato"

                    await self.view_obj.refresh(interaction)

            row3 = ui.ActionRow(FilterSelect(self, self.filter_labels))
            main_c.add_item(row3)

        self.add_item(main_c)

    def _create_button(self, label_or_emoji, callback, style, custom_id=None):
        emoji = None
        label = None

        if isinstance(label_or_emoji, (PartialEmoji, str)):
            if isinstance(label_or_emoji, str):
                custom_emoji = re.search(r"<(a?):(\w+):(\d+)>", label_or_emoji)
                if custom_emoji:
                    emoji = PartialEmoji.from_str(label_or_emoji)
                elif not label_or_emoji.isascii():
                    emoji = label_or_emoji
                else:
                    label = label_or_emoji
            else:
                emoji = label_or_emoji
        else:
            label = str(label_or_emoji)

        if emoji:
            btn = Button(emoji=emoji, style=style, custom_id=custom_id)
        else:
            btn = Button(label=label, style=style, custom_id=custom_id)

        btn.callback = callback
        return btn

    async def on_timeout(self):
        if self.message:
            try:
                await self.message.edit(view=None)
            except Exception:
                pass

    async def interaction_check(self, interaction: Interaction) -> bool:
        bot_vc = getattr(self.player.channel, "id", None)
        member = interaction.user if isinstance(interaction.user, discord.Member) else None
        member_vc = getattr(getattr(member, "voice", None), "channel", None)
        if not bot_vc or not member_vc or member_vc.id != bot_vc:
            try:
                locale = await resolve_locale(
                    self.bot,
                    user_id=interaction.user.id,
                    guild_id=interaction.guild.id if interaction.guild else None,
                )
                await interaction.response.send_message(
                    await tr("cogs.music.nowplaying.must_be_in_channel", locale=locale),
                    ephemeral=True,
                )
            except Exception:
                pass
            return False

        now = time.time()
        user_id = interaction.user.id
        last_use = self._cooldowns.get(user_id, 0)
        if now - last_use < 1.5:
            await interaction.response.defer()
            return False
        self._cooldowns[user_id] = now
        return True

    async def refresh(self, interaction: Interaction):
        async with self._refresh_lock:
            self.clear_items()
            self.build_layout()
            try:
                if interaction.response.is_done():
                    try:
                        await interaction.edit_original_response(view=self)
                    except Exception:
                        if self.message:
                            await self.message.edit(view=self)
                else:
                    await interaction.response.edit_message(view=self)
            except discord.HTTPException:
                if self.message:
                    try:
                        await self.message.edit(view=self)
                    except Exception:
                        pass

    async def _lyrics_unavailable(self, interaction: Interaction):
        c = ui.Container(
            ui.TextDisplay(f"{EMOJIS.CONTEXT.WARN} No lyrics are available for this track."),
            accent_colour=COLORS.WARN,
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

    async def lyrics_toggle(self, interaction: Interaction):
        self.lyrics_enabled = not self.lyrics_enabled

        if self.lyrics_enabled and not self._lyrics_fetched:
            try:
                await interaction.response.defer()
            except (discord.InteractionResponded, discord.HTTPException):
                pass
            await self._fetch_lyrics_background()
            if not self.lyrics_data:
                self.lyrics_enabled = False
                return await self._lyrics_unavailable(interaction)
            async with self._refresh_lock:
                await self.refresh_message()
            if self.lyrics_source == "synced":
                self._lyrics_task = asyncio.create_task(self.lyrics_loop())
            return

        if self.lyrics_enabled and not self.lyrics_data:
            self.lyrics_enabled = False
            return await self._lyrics_unavailable(interaction)

        if self.lyrics_enabled:
            await self.refresh(interaction)
            if self.lyrics_source == "synced":
                self._lyrics_task = asyncio.create_task(self.lyrics_loop())
        else:
            if self._lyrics_task and not self._lyrics_task.done():
                self._lyrics_task.cancel()
            await self.refresh(interaction)

    async def pause_resume(self, interaction: Interaction):
        if not self.player or not self.player.is_connected:
            return await interaction.response.defer()

        try:
            paused = self.player.is_paused
            await self.player.pause(not paused)
            if paused:
                self.player.touch()
        except Exception:
            try:
                if not interaction.response.is_done():
                    await interaction.response.defer()
            except Exception:
                pass
            return

        await self.refresh(interaction)

    async def skip_btn(self, interaction: Interaction):
        if not self.player or not self.player.is_connected:
            return await interaction.response.defer()
        if self.player.loop_mode == "track":
            self.player.loop_mode = "off"
        self.player.touch()
        await self.player.skip(force=True)
        try:
            await interaction.response.edit_message(view=None)
        except Exception:
            # Message may have been deleted, silently ignore
            pass

    async def loop_btn(self, interaction: Interaction):
        if not self.player or not self.player.is_connected:
            return await interaction.response.defer()

        modes = ["off", "track", "queue"]
        current_idx = modes.index(self.player.loop_mode) if self.player.loop_mode in modes else 0
        new_idx = (current_idx + 1) % len(modes)
        self.player.loop_mode = modes[new_idx]

        await self.refresh(interaction)

    async def stop_btn(self, interaction: Interaction):
        if not self.player or not self.player.is_connected:
            try:
                await interaction.response.defer()
            except Exception:
                pass
            return
        self.player.queue.clear()
        self.player.loop_mode = "off"
        await self.player.disconnect()
        locale = await resolve_locale(
            self.bot,
            user_id=interaction.user.id,
            guild_id=interaction.guild.id if interaction.guild else None,
        )
        msg = await tr("cogs.music.nowplaying.stopped", locale=locale)
        c = ui.Container(
            ui.TextDisplay(f"{EMOJIS.CONTEXT.APPROVE} {interaction.user.mention}: {msg}"),
            accent_colour=COLORS.APPROVE,
        )
        v = ui.LayoutView()
        v.add_item(c)
        try:
            await interaction.response.edit_message(view=v)
        except Exception:
            try:
                await interaction.followup.send(msg, ephemeral=True)
            except Exception:
                pass

    async def vol_down(self, interaction: Interaction):
        if not self.player or not self.player.is_connected:
            return await interaction.response.defer()
        new_vol = max(0, self.player.volume - 10)
        await self.player.set_volume(new_vol)

        locale = await resolve_locale(
            self.bot,
            user_id=interaction.user.id,
            guild_id=interaction.guild.id if interaction.guild else None,
        )
        vol_msg = await tr("cogs.music.nowplaying.volume_set", locale=locale, new_vol=new_vol)
        c = ui.Container(
            ui.TextDisplay(f"{EMOJIS.CONTEXT.APPROVE} {vol_msg}"), accent_colour=COLORS.APPROVE
        )
        layout = ui.LayoutView()
        layout.add_item(c)
        await interaction.response.send_message(view=layout, ephemeral=True)

    async def vol_up(self, interaction: Interaction):
        if not self.player or not self.player.is_connected:
            return await interaction.response.defer()
        new_vol = min(100, self.player.volume + 10)
        await self.player.set_volume(new_vol)

        locale = await resolve_locale(
            self.bot,
            user_id=interaction.user.id,
            guild_id=interaction.guild.id if interaction.guild else None,
        )
        vol_msg = await tr("cogs.music.nowplaying.volume_set", locale=locale, new_vol=new_vol)
        c = ui.Container(
            ui.TextDisplay(f"{EMOJIS.CONTEXT.APPROVE} {vol_msg}"), accent_colour=COLORS.APPROVE
        )
        layout = ui.LayoutView()
        layout.add_item(c)
        await interaction.response.send_message(view=layout, ephemeral=True)

    async def like_btn(self, interaction: Interaction):
        track = self.track
        if not track:
            return await interaction.response.defer()

        exists = await self.cog.bot.db.fetchval(
            "SELECT 1 FROM public.user_liked_songs WHERE user_id = $1 AND uri = $2",
            interaction.user.id,
            track.uri or "",
        )

        locale = await resolve_locale(
            self.bot,
            user_id=interaction.user.id,
            guild_id=interaction.guild.id if interaction.guild else None,
        )
        if not exists:
            await self.cog.bot.db.execute(
                """INSERT INTO public.user_liked_songs (user_id, title, uri, author, duration_ms) VALUES ($1, $2, $3, $4, $5) ON CONFLICT (user_id, uri) DO NOTHING""",
                interaction.user.id,
                track.title or "Unknown",
                track.uri or "",
                track.author or "Unknown",
                track.length or 0,
            )
            msg = await tr("cogs.music.nowplaying.liked_added", locale=locale, track=track.title)
        else:
            msg = await tr("cogs.music.nowplaying.liked_exists", locale=locale, track=track.title)

        c = ui.Container(
            ui.TextDisplay(f"{EMOJIS.SPOTIFY.FAVORITE} {msg}"), accent_colour=COLORS.APPROVE
        )
        layout = ui.LayoutView()
        layout.add_item(c)
        await interaction.response.send_message(view=layout, ephemeral=True)

    async def playlist_btn(self, interaction: Interaction):
        track = self.track
        if not track:
            return await interaction.response.defer()

        playlists = await self.cog.bot.db.fetch(
            "SELECT id, name FROM public.user_playlists WHERE user_id = $1 ORDER BY name",
            interaction.user.id,
        )
        locale = await resolve_locale(
            self.bot,
            user_id=interaction.user.id,
            guild_id=interaction.guild.id if interaction.guild else None,
        )
        if not playlists:
            msg = await tr("cogs.music.nowplaying.no_playlists", locale=locale)

            c = ui.Container(
                ui.TextDisplay(f"{EMOJIS.CONTEXT.WARN} {msg}"), accent_colour=COLORS.WARN
            )
            layout = ui.LayoutView()
            layout.add_item(c)
            return await interaction.response.send_message(view=layout, ephemeral=True)

        options = [SelectOption(label=p["name"], value=str(p["id"])) for p in playlists[:25]]

        select_placeholder = await tr("cogs.music.nowplaying.select_playlist", locale=locale)
        bot_ref = self.bot

        class PlaylistSelect(Select):
            def __init__(self, cog, trk):
                self._cog = cog
                self._track = trk
                super().__init__(
                    placeholder=select_placeholder, options=options, min_values=1, max_values=1
                )

            async def callback(self, inter: Interaction):
                pl_id = int(self.values[0])
                inner_locale = await resolve_locale(
                    bot_ref, user_id=inter.user.id, guild_id=inter.guild.id if inter.guild else None
                )
                pl_name = next(
                    (p["name"] for p in playlists if p["id"] == pl_id),
                    await tr("cogs.music.nowplaying.unknown_playlist", locale=inner_locale),
                )
                try:
                    await self._cog.bot.db.execute(
                        """INSERT INTO public.playlist_tracks (playlist_id, title, uri, author, duration_ms)
                        VALUES ($1, $2, $3, $4, $5)""",
                        pl_id,
                        self._track.title or "Unknown",
                        self._track.uri or "",
                        self._track.author or "Unknown",
                        self._track.length or 0,
                    )
                    success_msg = await tr(
                        "cogs.music.nowplaying.added_to_playlist",
                        locale=inner_locale,
                        title=self._track.title,
                        playlist=pl_name,
                    )
                    c = ui.Container(
                        ui.TextDisplay(f"{EMOJIS.CONTEXT.APPROVE} {success_msg}"),
                        accent_colour=COLORS.APPROVE,
                    )
                    layout = ui.LayoutView()
                    layout.add_item(c)
                    await inter.response.edit_message(view=layout)
                except Exception:
                    fail_msg = await tr(
                        "cogs.music.nowplaying.add_track_failed", locale=inner_locale
                    )
                    c = ui.Container(
                        ui.TextDisplay(f"{EMOJIS.CONTEXT.DENY} {fail_msg}"),
                        accent_colour=COLORS.DENY,
                    )
                    layout = ui.LayoutView()
                    layout.add_item(c)
                    await inter.response.edit_message(view=layout)

        prompt = await tr("cogs.music.nowplaying.playlist_prompt", locale=locale)
        c = ui.Container(
            ui.TextDisplay(prompt),
            ui.ActionRow(PlaylistSelect(self.cog, track)),
            accent_colour=COLORS.NEUTRAL,
        )
        layout = ui.LayoutView(timeout=30)
        layout.add_item(c)
        await interaction.response.send_message(view=layout, ephemeral=True)


async def _require_player_vc(interaction: Interaction, player: SlugPlayer) -> bool:
    """Alfred: only listeners in the player's voice channel may edit the queue."""
    vc = getattr(getattr(interaction.user, "voice", None), "channel", None)
    if vc and player.channel and vc.id == player.channel.id:
        return True
    c = ui.Container(
        ui.TextDisplay(f"{EMOJIS.CONTEXT.WARN} Join my voice channel to edit the queue."),
        accent_colour=COLORS.WARN,
    )
    v = ui.LayoutView()
    v.add_item(c)
    await interaction.response.send_message(view=v, ephemeral=True)
    return False


class RemoveModal(Modal):
    def __init__(self, view: "QueueView", *, modal_title: str, label: str, placeholder: str):
        super().__init__(title=modal_title)
        self.queue_view = view
        self.track_id = TextInput(
            label=label, placeholder=placeholder, style=TextStyle.short, required=True
        )
        self.add_item(self.track_id)

    async def on_submit(self, interaction: Interaction):
        t = self.queue_view.translations
        if not await _require_player_vc(interaction, self.queue_view.player):
            return
        try:
            idx = int(self.track_id.value) - 1
        except ValueError:
            c = ui.Container(
                ui.TextDisplay(
                    f"{EMOJIS.CONTEXT.DENY} {interaction.user.mention}: {t['INVALID_INPUT']}"
                ),
                accent_colour=COLORS.DENY,
            )
            v = ui.LayoutView()
            v.add_item(c)
            return await interaction.response.send_message(view=v, ephemeral=True)

        q_list = queue_to_list(self.queue_view.player)
        if idx < 0 or idx >= len(q_list):
            max_val = len(q_list)
            msg = t["INVALID_TRACK_ID"].replace("{max}", str(max_val))
            c = ui.Container(
                ui.TextDisplay(f"{EMOJIS.CONTEXT.DENY} {interaction.user.mention}: {msg}"),
                accent_colour=COLORS.DENY,
            )
            v = ui.LayoutView()
            v.add_item(c)
            return await interaction.response.send_message(view=v, ephemeral=True)

        removed = q_list[idx]
        self.queue_view.player.queue.delete(idx)
        await self.queue_view.refresh(interaction)
        msg = t["REMOVED"].replace("{track}", removed.title)
        c = ui.Container(
            ui.TextDisplay(f"{EMOJIS.CONTEXT.APPROVE} {interaction.user.mention}: {msg}"),
            accent_colour=COLORS.APPROVE,
        )
        view = ui.LayoutView()
        view.add_item(c)
        await interaction.followup.send(view=view, ephemeral=True)


class UpNextModal(Modal):
    def __init__(self, view: "QueueView", *, modal_title: str, label: str, placeholder: str):
        super().__init__(title=modal_title)
        self.queue_view = view
        self.track_id = TextInput(
            label=label, placeholder=placeholder, style=TextStyle.short, required=True
        )
        self.add_item(self.track_id)

    async def on_submit(self, interaction: Interaction):
        t = self.queue_view.translations
        if not await _require_player_vc(interaction, self.queue_view.player):
            return
        try:
            idx = int(self.track_id.value) - 1
        except ValueError:
            c = ui.Container(
                ui.TextDisplay(
                    f"{EMOJIS.CONTEXT.DENY} {interaction.user.mention}: {t['INVALID_INPUT']}"
                ),
                accent_colour=COLORS.DENY,
            )
            v = ui.LayoutView()
            v.add_item(c)
            return await interaction.response.send_message(view=v, ephemeral=True)

        q_list = queue_to_list(self.queue_view.player)
        if idx < 0 or idx >= len(q_list):
            max_val = len(q_list)
            msg = t["INVALID_TRACK_ID"].replace("{max}", str(max_val))
            c = ui.Container(
                ui.TextDisplay(f"{EMOJIS.CONTEXT.DENY} {interaction.user.mention}: {msg}"),
                accent_colour=COLORS.DENY,
            )
            v = ui.LayoutView()
            v.add_item(c)
            return await interaction.response.send_message(view=v, ephemeral=True)

        q = self.queue_view.player.queue
        track = q_list[idx]
        q.delete(idx)
        q.put_at(0, track)
        await self.queue_view.refresh(interaction)
        msg = t["MOVED"].replace("{track}", track.title)
        c = ui.Container(
            ui.TextDisplay(f"{EMOJIS.CONTEXT.APPROVE} {interaction.user.mention}: {msg}"),
            accent_colour=COLORS.APPROVE,
        )
        view = ui.LayoutView()
        view.add_item(c)
        await interaction.followup.send(view=view, ephemeral=True)


class GoToPageModal(Modal):
    def __init__(self, view: "QueueView", *, modal_title: str, label: str, placeholder: str):
        super().__init__(title=modal_title)
        self.queue_view = view
        self.page_input = TextInput(
            label=label, placeholder=placeholder, style=TextStyle.short, required=True
        )
        self.add_item(self.page_input)

    async def on_submit(self, interaction: Interaction):
        t = self.queue_view.translations
        if not await _require_player_vc(interaction, self.queue_view.player):
            return
        try:
            page_num = int(self.page_input.value)
        except ValueError:
            c = ui.Container(
                ui.TextDisplay(
                    f"{EMOJIS.CONTEXT.DENY} {interaction.user.mention}: {t['INVALID_INPUT']}"
                ),
                accent_colour=COLORS.DENY,
            )
            v = ui.LayoutView()
            v.add_item(c)
            return await interaction.response.send_message(view=v, ephemeral=True)
        total = self.queue_view.total_pages
        if page_num < 1 or page_num > total:
            msg = t["INVALID_PAGE"].replace("{max}", str(total))
            c = ui.Container(
                ui.TextDisplay(f"{EMOJIS.CONTEXT.DENY} {interaction.user.mention}: {msg}"),
                accent_colour=COLORS.DENY,
            )
            v = ui.LayoutView()
            v.add_item(c)
            return await interaction.response.send_message(view=v, ephemeral=True)
        self.queue_view.page = page_num - 1
        await self.queue_view.refresh(interaction)


class QueueView(ui.LayoutView):
    PER_PAGE = 10

    def __init__(
        self, player: SlugPlayer, author_id: int, translations: dict, *, timeout: float = 120
    ):
        super().__init__(timeout=timeout)
        self.player = player
        self.author_id = author_id
        self.translations = translations
        self.page = 0
        self.message = None
        self.build_layout()

    @property
    def total_pages(self) -> int:
        q = queue_to_list(self.player)
        return max(1, -(-len(q) // self.PER_PAGE))

    def build_layout(self):
        t = self.translations
        desc = ""
        if self.player.current:
            desc += f"{t['NOW_PLAYING']}\n{format_track(self.player.current)}\n\n"

        q = queue_to_list(self.player)
        if q:
            desc += f"{t['UP_NEXT']}\n"
            start = self.page * self.PER_PAGE
            end = start + self.PER_PAGE
            for i, track in enumerate(q[start:end], start=start + 1):
                desc += f"`{i}.` {format_track(track)}\n"
        elif not self.player.current:
            desc = t["QUEUE_EMPTY"]

        footer_text = (
            t["QUEUE_FOOTER"]
            .replace("{page}", str(self.page + 1))
            .replace("{pages}", str(self.total_pages))
            .replace("{count}", str(len(q)))
            .replace("{plural}", "s" if len(q) != 1 else "")
        )

        c = ui.Container(
            ui.TextDisplay(f"### {EMOJIS.AUDIO.QUEUE} {t.get('QUEUE_TITLE', 'Music Queue')}"),
            ui.Separator(),
            ui.TextDisplay(desc),
            ui.Separator(),
            ui.TextDisplay(f"-# {footer_text}"),
            accent_colour=COLORS.NEUTRAL,
        )

        row0 = ui.ActionRow(
            self._create_button(EMOJIS.PAGINATOR.LEFT, self.prev_page, ButtonStyle.secondary),
            self._create_button(
                f"{self.page + 1}/{self.total_pages}", self.page_indicator, ButtonStyle.secondary
            ),
            self._create_button(EMOJIS.PAGINATOR.RIGHT, self.next_page, ButtonStyle.secondary),
        )

        row1 = ui.ActionRow(
            self._create_button(
                t.get("REMOVE_LABEL", "Remove"), self.remove_btn, ButtonStyle.danger
            ),
            self._create_button(
                t.get("UP_NEXT_LABEL", "Up Next"), self.up_next_btn, ButtonStyle.primary
            ),
        )

        self.clear_items()
        c.add_item(row0)
        c.add_item(row1)
        self.add_item(c)

    def _create_button(self, label_or_emoji, callback, style):
        emoji = None
        label = None

        if isinstance(label_or_emoji, (PartialEmoji, str)):
            if isinstance(label_or_emoji, str):
                custom_emoji = re.search(r"<(a?):(\w+):(\d+)>", label_or_emoji)
                if custom_emoji:
                    emoji = PartialEmoji.from_str(label_or_emoji)
                elif not label_or_emoji.isascii():
                    emoji = label_or_emoji
                else:
                    label = label_or_emoji
            else:
                emoji = label_or_emoji
        else:
            label = str(label_or_emoji)

        if emoji:
            btn = Button(emoji=emoji, style=style)
        else:
            btn = Button(label=label, style=style)

        btn.callback = callback
        return btn

    async def refresh(self, interaction: Interaction):
        if self.page >= self.total_pages:
            self.page = max(0, self.total_pages - 1)
        self.clear_items()
        self.build_layout()
        if interaction.response.is_done():
            await self.message.edit(view=self)
        else:
            await interaction.response.edit_message(view=self)

    async def interaction_check(self, interaction: Interaction) -> bool:
        if interaction.user.id != self.author_id:
            c = ui.Container(
                ui.TextDisplay(
                    f"{EMOJIS.CONTEXT.DENY} {interaction.user.mention}: {self.translations['CANNOT_INTERACT']}"
                ),
                accent_colour=COLORS.DENY,
            )
            v = ui.LayoutView()
            v.add_item(c)
            await interaction.response.send_message(view=v, ephemeral=True)
            return False
        return True

    async def prev_page(self, interaction: Interaction):
        if self.page > 0:
            self.page -= 1
        await self.refresh(interaction)

    async def page_indicator(self, interaction: Interaction):
        t = self.translations
        modal = GoToPageModal(
            self,
            modal_title=t.get("GOTO_MODAL_TITLE", "Go to Page"),
            label=t.get("PAGE_LABEL", "Page Number"),
            placeholder=t.get("PAGE_PLACEHOLDER", "Enter the page number (e.g. 1)"),
        )
        await interaction.response.send_modal(modal)

    async def next_page(self, interaction: Interaction):
        if self.page < self.total_pages - 1:
            self.page += 1
        await self.refresh(interaction)

    async def remove_btn(self, interaction: Interaction):
        t = self.translations
        modal = RemoveModal(
            self,
            modal_title=t.get("REMOVE_MODAL_TITLE", "Remove Track"),
            label=t.get("TRACK_ID_LABEL", "Track ID"),
            placeholder=t.get(
                "TRACK_ID_PLACEHOLDER_REMOVE", "Enter the queue position to remove (e.g. 1)"
            ),
        )
        await interaction.response.send_modal(modal)

    async def up_next_btn(self, interaction: Interaction):
        t = self.translations
        modal = UpNextModal(
            self,
            modal_title=t.get("UP_NEXT_MODAL_TITLE", "Move Track Up Next"),
            label=t.get("TRACK_ID_LABEL", "Track ID"),
            placeholder=t.get(
                "TRACK_ID_PLACEHOLDER_UPNEXT", "Enter the queue position to move up next (e.g. 2)"
            ),
        )
        await interaction.response.send_modal(modal)


class LikedSongsView(ui.LayoutView):
    PER_PAGE = 10

    def __init__(self, songs: list, author_id: int, translations: dict, *, timeout: float = 120):
        super().__init__(timeout=timeout)
        self.songs = songs
        self.author_id = author_id
        self.translations = translations
        self.page = 0
        self.message = None
        self.build_layout()

    @property
    def total_pages(self) -> int:
        return max(1, -(-len(self.songs) // self.PER_PAGE))

    def build_layout(self):
        t = self.translations
        start = self.page * self.PER_PAGE
        end = start + self.PER_PAGE
        page_songs = self.songs[start:end]

        desc = ""
        track_entry_fmt = t.get("TRACK_ENTRY", "`{position}.` {track} by **{author}**")
        for i, s in enumerate(page_songs, start=start + 1):
            track_link = f"[**{s['title']}**]({s['uri']})" if s["uri"] else f"**{s['title']}**"
            desc += (
                track_entry_fmt.replace("{position}", str(i))
                .replace("{track}", track_link)
                .replace("{author}", s["author"])
                + "\n"
            )

        footer_fmt = t.get("FOOTER", "Page {page}/{pages} • {count} song{plural}")
        footer = (
            footer_fmt.replace("{page}", str(self.page + 1))
            .replace("{pages}", str(self.total_pages))
            .replace("{count}", str(len(self.songs)))
            .replace("{plural}", "s" if len(self.songs) != 1 else "")
        )

        c = ui.Container(
            ui.TextDisplay(f"### {EMOJIS.SPOTIFY.FAVORITE} {t.get('TITLE', 'Liked Songs')}"),
            ui.Separator(),
            ui.TextDisplay(desc),
            ui.Separator(),
            ui.TextDisplay(f"-# {footer}"),
            accent_colour=COLORS.NEUTRAL,
        )

        row = ui.ActionRow(
            self._create_button(EMOJIS.PAGINATOR.LEFT, self.prev_page, ButtonStyle.secondary),
            self._create_button(
                f"{self.page + 1}/{self.total_pages}", self.page_indicator, ButtonStyle.secondary
            ),
            self._create_button(EMOJIS.PAGINATOR.RIGHT, self.next_page, ButtonStyle.secondary),
        )

        c.add_item(row)
        self.add_item(c)

    def _create_button(self, label_or_emoji, callback, style):
        emoji = None
        label = None

        if isinstance(label_or_emoji, (PartialEmoji, str)):
            if isinstance(label_or_emoji, str):
                custom_emoji = re.search(r"<(a?):(\w+):(\d+)>", label_or_emoji)
                if custom_emoji:
                    emoji = PartialEmoji.from_str(label_or_emoji)
                elif not label_or_emoji.isascii():
                    emoji = label_or_emoji
                else:
                    label = label_or_emoji
            else:
                emoji = label_or_emoji
        else:
            label = str(label_or_emoji)

        if emoji:
            btn = Button(emoji=emoji, style=style)
        else:
            btn = Button(label=label, style=style)

        btn.callback = callback
        return btn

    async def refresh(self, interaction: Interaction):
        if self.page >= self.total_pages:
            self.page = max(0, self.total_pages - 1)
        self.clear_items()
        self.build_layout()
        if interaction.response.is_done():
            await self.message.edit(view=self)
        else:
            await interaction.response.edit_message(view=self)

    async def interaction_check(self, interaction: Interaction) -> bool:
        if interaction.user.id != self.author_id:
            locale = await resolve_locale(
                interaction.client,
                user_id=interaction.user.id,
                guild_id=interaction.guild.id if interaction.guild else None,
            )
            msg = await tr("cogs.music.likedsongs.cannot_interact", locale=locale)
            c = ui.Container(
                ui.TextDisplay(f"{EMOJIS.CONTEXT.DENY} {interaction.user.mention}: {msg}"),
                accent_colour=COLORS.DENY,
            )
            v = ui.LayoutView()
            v.add_item(c)
            await interaction.response.send_message(view=v, ephemeral=True)
            return False
        return True

    async def prev_page(self, interaction: Interaction):
        if self.page > 0:
            self.page -= 1
        await self.refresh(interaction)

    async def page_indicator(self, interaction: Interaction):
        await interaction.response.defer()

    async def next_page(self, interaction: Interaction):
        if self.page < self.total_pages - 1:
            self.page += 1
        await self.refresh(interaction)
