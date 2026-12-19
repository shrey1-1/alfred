# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

import os
import tempfile
from typing import Literal, Optional

import edge_tts

import asyncio

import discord
from discord import ButtonStyle, Embed, app_commands, ui
from discord.ext.commands import BucketType, Cog, cooldown, group

from bot.slug.compat import COLORS, EMOJIS, Context, FakePerms, MixinMeta, log


edge_tts.communicate.WSS_URL = (
    "wss://api.msedgeservices.com/tts/cognitiveservices/websocket/v1"
    f"?Ocp-Apim-Subscription-Key={edge_tts.constants.TRUSTED_CLIENT_TOKEN}"
)


MAX_TTS_CHARS = 500
DEFAULT_VOICE = "en-US-AriaNeural"
DEFAULT_RATE = 150
MIN_RATE = 50
MAX_RATE = 300
PICKER_PAGE_SIZE = 25


def _rate_to_edge_string(rate: int) -> str:
    pct = int(round((rate - DEFAULT_RATE) / DEFAULT_RATE * 100))
    return f"{'+' if pct >= 0 else ''}{pct}%"


async def _list_voices_async() -> list[dict]:
    raw = await edge_tts.list_voices()
    out: list[dict] = []
    for v in raw:
        short_name = v.get("ShortName") or ""
        if not short_name:
            continue
        locale = v.get("Locale") or ""
        gender = v.get("Gender") or ""
        friendly = v.get("FriendlyName") or short_name
        clean = short_name.replace("Neural", "")
        display_name = clean.split("-")[-1] if "-" in clean else clean
        out.append(
            {
                "id": short_name,
                "name": display_name,
                "languages": [locale] if locale else [],
                "gender": gender,
                "friendly": friendly,
            }
        )
    out.sort(key=lambda v: (v["languages"][0] if v["languages"] else "", v["name"]))
    return out


async def _synthesize_async(
    text: str,
    voice_id: Optional[str],
    rate: int,
    output_path: str,
) -> None:
    voice = voice_id or DEFAULT_VOICE
    rate_str = _rate_to_edge_string(rate)
    communicate = edge_tts.Communicate(text, voice, rate=rate_str)
    await communicate.save(output_path)


def _tts_check_speaker(member: discord.Member) -> discord.VoiceChannel:
    """Alfred: TTS speaks for the member, so it needs what speaking needs. A muted or
    timed-out member must not get around that through the bot."""
    voice = member.voice
    channel = voice.channel if voice else None
    if channel is None:
        raise RuntimeError("Join a voice channel first.")
    if voice.mute or voice.suppress or member.is_timed_out():
        raise RuntimeError("You can't speak in voice right now, so neither can TTS for you.")
    if not channel.permissions_for(member).speak:
        raise RuntimeError(f"You don't have **Speak** in {channel.mention}.")
    return channel


def _voice_label(voice: dict) -> str:
    locale = voice["languages"][0] if voice["languages"] else ""
    gender = voice.get("gender") or ""
    parts = [voice["name"]]
    if locale:
        parts.append(f"({locale})")
    if gender:
        parts.append(f"· {gender}")
    return " ".join(parts)[:100]


class VoicePickerView(ui.LayoutView):
    def __init__(self, cog, ctx: Context, voices: list[dict], prompt: str) -> None:
        super().__init__(timeout=120)
        self.cog = cog
        self.ctx = ctx
        self.voices = voices
        self.prompt = prompt
        self.page = 0
        self.message: Optional[discord.Message] = None
        self._build()

    @property
    def total_pages(self) -> int:
        return max(1, (len(self.voices) + PICKER_PAGE_SIZE - 1) // PICKER_PAGE_SIZE)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return interaction.user.id == self.ctx.author.id

    def _build(self) -> None:
        self.clear_items()
        start = self.page * PICKER_PAGE_SIZE
        chunk = self.voices[start : start + PICKER_PAGE_SIZE]

        container = ui.Container(accent_colour=COLORS.NEUTRAL)
        container.add_item(ui.TextDisplay(f"### {self.prompt}"))
        container.add_item(ui.Separator())

        if chunk:
            listing = "\n".join(
                f"`{start + i + 1}.` {_voice_label(v)}" for i, v in enumerate(chunk)
            )
        else:
            listing = "*No voices available.*"
        container.add_item(ui.TextDisplay(listing[:4000]))
        container.add_item(ui.Separator())

        select = ui.Select(
            placeholder=f"Page {self.page + 1}/{self.total_pages} — pick a voice",
            options=[
                discord.SelectOption(label=_voice_label(v), value=v["id"][:100]) for v in chunk
            ]
            or [discord.SelectOption(label="No voices available", value="-")],
            min_values=1,
            max_values=1,
            disabled=not chunk,
        )
        select.callback = self._on_pick
        container.add_item(ui.ActionRow(select))

        if self.total_pages > 1:
            prev_btn = ui.Button(label="Prev", style=ButtonStyle.secondary, disabled=self.page == 0)
            prev_btn.callback = self._on_prev
            next_btn = ui.Button(
                label="Next",
                style=ButtonStyle.secondary,
                disabled=self.page >= self.total_pages - 1,
            )
            next_btn.callback = self._on_next
            container.add_item(ui.ActionRow(prev_btn, next_btn))

        self.add_item(container)

    async def _on_prev(self, interaction: discord.Interaction) -> None:
        self.page = max(0, self.page - 1)
        self._build()
        await interaction.response.edit_message(view=self)

    async def _on_next(self, interaction: discord.Interaction) -> None:
        self.page = min(self.total_pages - 1, self.page + 1)
        self._build()
        await interaction.response.edit_message(view=self)

    def _render_result(self, text: str) -> None:
        self.clear_items()
        container = ui.Container(accent_colour=COLORS.APPROVE)
        container.add_item(ui.TextDisplay(text))
        self.add_item(container)

    async def _on_pick(self, interaction: discord.Interaction) -> None:
        if not interaction.guild:
            return await interaction.response.send_message(
                await self.ctx.tr("cogs.misc.tts.not_in_server"),
                ephemeral=True,
            )
        if not interaction.user.guild_permissions.manage_guild:
            return await interaction.response.send_message(
                await self.ctx.tr("cogs.misc.tts.need_manage_guild"),
                ephemeral=True,
            )
        picked_id = (interaction.data or {}).get("values", [""])[0]
        voice = next((v for v in self.voices if v["id"] == picked_id), None)
        if voice is None:
            return await interaction.response.send_message(
                await self.ctx.tr("cogs.misc.tts.voice_not_found", prefix=self.ctx.clean_prefix),
                ephemeral=True,
            )

        await self.cog.bot.db.execute(
            """
            INSERT INTO public.tts_settings (guild_id, voice_id)
            VALUES ($1, $2)
            ON CONFLICT (guild_id) DO UPDATE SET voice_id = EXCLUDED.voice_id
            """,
            interaction.guild.id,
            voice["id"],
        )
        languages = ", ".join(voice["languages"]) or "n/a"
        self._render_result(
            await self.ctx.tr("cogs.misc.tts.voice_set", name=voice["name"], languages=languages)
        )
        await interaction.response.edit_message(view=self)
        self.stop()


TTS_IDLE_TIMEOUT_S = 120


class TtsMixin(MixinMeta):
    """Text-to-speech in voice channels"""

    _tts_voices: list[dict] = []
    _tts_locks: dict[int, asyncio.Lock] = {}
    _tts_last_activity: dict[int, float] = {}
    _tts_idle_tasks: dict[int, asyncio.Task] = {}

    async def _tts_load_voices(self) -> None:
        try:
            self._tts_voices = await _list_voices_async()
            log.info("[tts] loaded %d edge-tts voices", len(self._tts_voices))
        except Exception as exc:
            log.error("[tts] failed to enumerate voices: %s", exc)
            self._tts_voices = []

    def _tts_lock_for(self, guild_id: int) -> asyncio.Lock:
        lock = self._tts_locks.get(guild_id)
        if lock is None:
            lock = asyncio.Lock()
            self._tts_locks[guild_id] = lock
        return lock

    async def _tts_get_settings(self, guild_id: int) -> dict:
        row = await self.bot.db.fetchrow(
            "SELECT channel_id, voice_id, rate, autojoin FROM public.tts_settings WHERE guild_id = $1",
            guild_id,
        )
        if row:
            return dict(row)
        return {"channel_id": None, "voice_id": None, "rate": DEFAULT_RATE, "autojoin": False}

    def _tts_resolve_voice(self, query: str) -> Optional[dict]:
        if not query:
            return None
        q = query.strip().lower()
        for v in self._tts_voices:
            if v["id"].lower() == q:
                return v
        for v in self._tts_voices:
            if v["name"].lower() == q:
                return v
        for v in self._tts_voices:
            if any(q == lang.lower() for lang in v["languages"]):
                return v
        for v in self._tts_voices:
            haystack = (v["name"] + " " + " ".join(v["languages"])).lower()
            if q in haystack:
                return v
        return None

    async def _tts_ensure_voice_client(
        self,
        guild: discord.Guild,
        channel: discord.VoiceChannel,
    ) -> discord.VoiceClient:
        existing = guild.voice_client
        if existing is not None and not isinstance(existing, discord.VoiceClient):
            raise RuntimeError("voice client is in use by another module (likely music).")
        if existing is not None:
            if existing.is_connected():
                if existing.channel and existing.channel.id != channel.id:
                    # Alfred: don't pull the bot away from people still using it.
                    if existing.is_playing() or any(not m.bot for m in existing.channel.members):
                        raise RuntimeError(
                            f"I'm in use in {existing.channel.mention}; try again when it's free."
                        )
                    await existing.move_to(channel)
                return existing
            try:
                await existing.disconnect(force=True)
            except Exception:
                pass
        perms = channel.permissions_for(guild.me) if guild.me else None
        if perms is not None and not perms.connect:
            raise RuntimeError(f"I don't have **Connect** in {channel.mention}.")
        try:
            await guild.change_voice_state(channel=None)
            await asyncio.sleep(0.5)
        except Exception:
            pass
        try:
            return await channel.connect(
                cls=discord.VoiceClient,
                self_deaf=True,
                timeout=20.0,
                reconnect=False,
            )
        except asyncio.TimeoutError:
            raise RuntimeError(
                "Voice handshake timed out — Discord didn't return the "
                "session/server updates. Try again in a few seconds."
            )

    def _tts_bump_activity(self, guild_id: int) -> None:
        import time as _time

        self._tts_last_activity[guild_id] = _time.monotonic()
        existing = self._tts_idle_tasks.get(guild_id)
        if existing is None or existing.done():
            self._tts_idle_tasks[guild_id] = asyncio.create_task(
                self._tts_idle_disconnect_loop(guild_id)
            )

    async def _tts_idle_disconnect_loop(self, guild_id: int) -> None:
        import time as _time

        try:
            while True:
                last = self._tts_last_activity.get(guild_id, 0.0)
                wait = TTS_IDLE_TIMEOUT_S - (_time.monotonic() - last)
                if wait <= 0:
                    break
                await asyncio.sleep(wait)
            guild = self.bot.get_guild(guild_id)
            vc = guild.voice_client if guild else None
            if isinstance(vc, discord.VoiceClient) and vc.is_connected():
                if not vc.is_playing():
                    try:
                        await vc.disconnect(force=False)
                        log.info("[tts] auto-disconnected from guild %s after idle", guild_id)
                    except Exception as exc:
                        log.warning("[tts] idle disconnect failed: %s", exc)
        finally:
            self._tts_idle_tasks.pop(guild_id, None)
            self._tts_last_activity.pop(guild_id, None)

    async def _tts_play(
        self,
        guild: discord.Guild,
        member: discord.Member,
        text: str,
        voice_id: Optional[str],
        rate: int,
    ) -> None:
        voice_channel = _tts_check_speaker(member)
        if voice_id and not any(v["id"] == voice_id for v in self._tts_voices):
            voice_id = None
        async with self._tts_lock_for(guild.id):
            with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as fh:
                tmp_path = fh.name
            try:
                await _synthesize_async(text, voice_id, rate, tmp_path)
                if not os.path.exists(tmp_path) or os.path.getsize(tmp_path) == 0:
                    raise RuntimeError("synthesis produced no audio.")

                vc = await self._tts_ensure_voice_client(guild, voice_channel)
                if vc.is_playing():
                    vc.stop()

                done = asyncio.Event()
                loop = asyncio.get_running_loop()

                def _after(error: Optional[Exception]) -> None:
                    if error:
                        log.error("[tts] playback error: %s", error)
                    loop.call_soon_threadsafe(done.set)

                vc.play(discord.FFmpegPCMAudio(tmp_path), after=_after)
                self._tts_bump_activity(guild.id)
                try:
                    await asyncio.wait_for(done.wait(), timeout=120)
                except asyncio.TimeoutError:
                    if vc.is_playing():
                        vc.stop()
                self._tts_bump_activity(guild.id)
            finally:
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass

    async def _tts_voice_autocomplete(
        self,
        interaction: discord.Interaction,
        current: str,
    ) -> list[app_commands.Choice[str]]:
        current_l = (current or "").lower()
        choices: list[app_commands.Choice[str]] = []
        for v in self._tts_voices:
            label = _voice_label(v)
            if current_l and current_l not in label.lower() and current_l not in v["id"].lower():
                continue
            choices.append(app_commands.Choice(name=label, value=v["id"][:100]))
            if len(choices) >= 25:
                break
        return choices

    @group(
        name="tts",
        description="Text-to-speech for voice channels.",
        invoke_without_command=True,
    )
    async def tts(self, ctx: Context) -> None:
        await ctx.send_help(ctx.command)

    @tts.command(
        name="say",
        description="Speak text in your voice channel.",
        brief="hello world",
    )
    @cooldown(1, 4, BucketType.user)
    async def tts_say(self, ctx: Context, *, text: str) -> None:
        if not ctx.guild:
            return await ctx.warn(await ctx.tr("cogs.misc.tts.guild_only"))
        if not ctx.author.voice or not ctx.author.voice.channel:
            return await ctx.warn(await ctx.tr("cogs.misc.tts.no_voice_channel"))

        text = text.strip()
        if not text:
            return await ctx.warn(await ctx.tr("cogs.misc.tts.no_text"))
        if len(text) > MAX_TTS_CHARS:
            return await ctx.warn(await ctx.tr("cogs.misc.tts.text_too_long", max=MAX_TTS_CHARS))

        settings = await self._tts_get_settings(ctx.guild.id)
        try:
            await self._tts_play(
                ctx.guild,
                ctx.author,
                text,
                settings["voice_id"],
                settings["rate"] or DEFAULT_RATE,
            )
        except RuntimeError as exc:
            return await ctx.warn(str(exc))
        except Exception as exc:
            log.exception("[tts] failed to play")
            return await ctx.error(await ctx.tr("cogs.misc.tts.play_error", exc=exc))
        try:
            await ctx.message.add_reaction("\N{SPEAKER WITH THREE SOUND WAVES}")
        except Exception:
            pass

    @tts.command(
        name="settings",
        description="Show the current TTS configuration.",
    )
    async def tts_settings(self, ctx: Context) -> None:
        if not ctx.guild:
            return await ctx.warn(await ctx.tr("cogs.misc.tts.guild_only"))
        s = await self._tts_get_settings(ctx.guild.id)
        channel = ctx.guild.get_channel(s["channel_id"]) if s["channel_id"] else None
        voice = self._tts_resolve_voice(s["voice_id"]) if s["voice_id"] else None

        em = Embed(color=COLORS.NEUTRAL)
        em.set_author(name=f"{ctx.guild.name} — TTS", icon_url=getattr(ctx.guild.icon, "url", None))
        em.add_field(
            name="Channel",
            value=channel.mention if channel else await ctx.tr("cogs.misc.tts.channel_not_set"),
            inline=True,
        )
        em.add_field(
            name="Voice",
            value=f"{voice['name']} (`{voice['id']}`)"
            if voice
            else await ctx.tr("cogs.misc.tts.voice_default"),
            inline=True,
        )
        em.add_field(name="Rate", value=f"`{s['rate'] or DEFAULT_RATE}` wpm", inline=True)
        em.add_field(
            name="Auto-read",
            value=f"{EMOJIS.CONTEXT.APPROVE}" if s["autojoin"] else f"{EMOJIS.CONTEXT.DENY}",
            inline=True,
        )
        await ctx.send(embed=em)

    @tts.command(
        name="channel",
        description="Set the channel the bot reads messages from.",
        brief="#tts",
    )
    @FakePerms("manage_guild")
    async def tts_channel(self, ctx: Context, channel: discord.TextChannel) -> None:
        await self.bot.db.execute(
            """
            INSERT INTO public.tts_settings (guild_id, channel_id)
            VALUES ($1, $2)
            ON CONFLICT (guild_id) DO UPDATE SET channel_id = EXCLUDED.channel_id
            """,
            ctx.guild.id,
            channel.id,
        )
        await ctx.approve(await ctx.tr("cogs.misc.tts.channel_set", channel=channel.mention))

    @tts.command(
        name="autojoin",
        description="Toggle whether the bot reads messages from the configured channel.",
        brief="true",
    )
    @FakePerms("manage_guild")
    async def tts_autojoin(self, ctx: Context, value: bool) -> None:
        await self.bot.db.execute(
            """
            INSERT INTO public.tts_settings (guild_id, autojoin)
            VALUES ($1, $2)
            ON CONFLICT (guild_id) DO UPDATE SET autojoin = EXCLUDED.autojoin
            """,
            ctx.guild.id,
            value,
        )
        await ctx.approve(
            await ctx.tr("cogs.misc.tts.autojoin_set", state="enabled" if value else "disabled")
        )

    @tts.command(
        name="rate",
        description="Set the speech rate in words per minute.",
        brief="120",
    )
    @FakePerms("manage_guild")
    async def tts_rate(self, ctx: Context, rate: int) -> None:
        if rate < MIN_RATE or rate > MAX_RATE:
            return await ctx.warn(
                await ctx.tr("cogs.misc.tts.rate_invalid", min=MIN_RATE, max=MAX_RATE)
            )
        await self.bot.db.execute(
            """
            INSERT INTO public.tts_settings (guild_id, rate)
            VALUES ($1, $2)
            ON CONFLICT (guild_id) DO UPDATE SET rate = EXCLUDED.rate
            """,
            ctx.guild.id,
            rate,
        )
        await ctx.approve(await ctx.tr("cogs.misc.tts.rate_set", rate=rate))

    @tts.command(
        name="voice",
        description="Set the TTS voice / language by name or id.",
        brief="hindi",
    )
    @app_commands.describe(language="The voice or language to use (autocompletes).")
    @app_commands.autocomplete(language=_tts_voice_autocomplete)
    @FakePerms("manage_guild")
    async def tts_voice(self, ctx: Context, *, language: str) -> None:
        voice = self._tts_resolve_voice(language)
        if not voice:
            return await ctx.warn(
                await ctx.tr(
                    "cogs.misc.tts.voice_not_matched", language=language, prefix=ctx.clean_prefix
                )
            )
        await self.bot.db.execute(
            """
            INSERT INTO public.tts_settings (guild_id, voice_id)
            VALUES ($1, $2)
            ON CONFLICT (guild_id) DO UPDATE SET voice_id = EXCLUDED.voice_id
            """,
            ctx.guild.id,
            voice["id"],
        )
        languages = ", ".join(voice["languages"]) or "n/a"
        await ctx.approve(
            await ctx.tr("cogs.misc.tts.voice_set", name=voice["name"], languages=languages)
        )

    @tts.command(
        name="pickvoice",
        description="Pick a TTS voice from a paginated dropdown.",
    )
    @FakePerms("manage_guild")
    async def tts_pickvoice(self, ctx: Context) -> None:
        if not self._tts_voices:
            return await ctx.warn(await ctx.tr("cogs.misc.tts.no_voices_available"))
        prompt = await ctx.tr("cogs.misc.tts.pick_voice_prompt")
        view = VoicePickerView(self, ctx, self._tts_voices, prompt)
        view.message = await ctx.send(view=view)

    @tts.command(
        name="reset",
        description="Reset a TTS setting (channel, voice, rate, autojoin, or all).",
        brief="channel",
    )
    @FakePerms("manage_guild")
    async def tts_reset(
        self,
        ctx: Context,
        field: Literal["channel", "voice", "rate", "autojoin", "all"],
    ) -> None:
        if field == "all":
            await self.bot.db.execute(
                "DELETE FROM public.tts_settings WHERE guild_id = $1",
                ctx.guild.id,
            )
            return await ctx.approve(await ctx.tr("cogs.misc.tts.reset_all"))

        column, default = {
            "channel": ("channel_id", None),
            "voice": ("voice_id", None),
            "rate": ("rate", DEFAULT_RATE),
            "autojoin": ("autojoin", False),
        }[field]

        await self.bot.db.execute(
            f"""
            INSERT INTO public.tts_settings (guild_id, {column})
            VALUES ($1, $2)
            ON CONFLICT (guild_id) DO UPDATE SET {column} = EXCLUDED.{column}
            """,
            ctx.guild.id,
            default,
        )
        await ctx.approve(await ctx.tr("cogs.misc.tts.reset_field", field=field))

    @Cog.listener("on_message")
    async def _tts_on_message(self, message: discord.Message) -> None:
        if message.author.bot or not message.guild or not message.content:
            return

        settings = await self._tts_get_settings(message.guild.id)
        if not settings["autojoin"] or not settings["channel_id"]:
            return
        if message.channel.id != settings["channel_id"]:
            return

        member = message.guild.get_member(message.author.id)
        if not member or not member.voice or not member.voice.channel:
            return

        text = message.clean_content.strip()
        if not text or len(text) > MAX_TTS_CHARS:
            return

        try:
            await self._tts_play(
                message.guild,
                member,
                text,
                settings["voice_id"],
                settings["rate"] or DEFAULT_RATE,
            )
        except Exception as exc:
            log.warning("[tts] auto-read failed in guild %s: %s", message.guild.id, exc)


class Tts(TtsMixin):
    """Alfred: slug ran TTS as a mixin of its misc cog; here it is a cog of its own."""

    def __init__(self, bot) -> None:
        self.bot = bot

    async def cog_load(self) -> None:
        await self._tts_load_voices()
