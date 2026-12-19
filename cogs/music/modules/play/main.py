# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

from cogs.music.modules._header import *
from bot.slug.compat import tr, resolve_locale


class PlayMixin(MixinMeta):
    @hybrid_command(
        name="play",
        aliases=["p"],
        description="Play any type of music from any platform.",
        brief="Phantom By EsdeeKid",
    )
    @app_commands.describe(
        query="The song or link to play",
        upnext="Play this track next",
        position="Insert at specific queue position",
        source="Music source to search from",
    )
    @app_commands.choices(source=SOURCE_CHOICES)
    async def play(
        self,
        ctx: Context,
        *,
        query: str,
        upnext: bool = False,
        position: int = None,
        source: app_commands.Choice[str] = None,
    ):
        if not await self.check_voice(ctx):
            return

        source_override = None
        if not ctx.interaction:
            try:
                query, flags = await PlayFlags().find(ctx, query)
            except Exception:
                flags = None

            if flags:
                if flags.upnext:
                    upnext = True
                if flags.position is not None:
                    position = flags.position
                if flags.source:
                    src_lower = flags.source.lower()
                    matched = None
                    for key in SOURCE_PREFIXES:
                        if key.startswith(src_lower) or src_lower in key:
                            matched = key
                            break
                    if matched:
                        source_override = SOURCE_PREFIXES[matched]
        else:
            if source is not None:
                src_val = source.value if isinstance(source, app_commands.Choice) else source
                source_override = SOURCE_PREFIXES.get(src_val)

        if ctx.interaction:
            await ctx.defer()
            search_text = await ctx.tr("cogs.music.play.searching", query=query)
            msg_obj = await ctx.interaction.followup.send(
                embed=Embed(
                    description=f"{EMOJIS.CONTEXT.LOADING} {search_text}", color=COLORS.NEUTRAL
                ),
                wait=True,
            )
        else:
            msg_obj = await ctx.send(
                embed=Embed(
                    description=f"{EMOJIS.CONTEXT.LOADING} {await ctx.tr('cogs.music.play.searching', query=query)}",
                    color=COLORS.NEUTRAL,
                )
            )

        player = await self.get_player(ctx)
        if not player:
            try:
                # Alfred: a plain VoiceClient here is TTS (cogs/voice/tts.py); music takes
                # over once it's idle, rather than cutting someone off mid-sentence.
                vc = ctx.guild.voice_client
                if isinstance(vc, discord.VoiceClient) and not vc.is_playing():
                    await vc.disconnect(force=True)
                player = await ctx.author.voice.channel.connect(cls=SlugPlayer, self_deaf=True)
                player.text_channel = ctx.channel
                await self.apply_247(player)
            except Exception as e:
                err_text = await ctx.tr("cogs.music.play.connect_failed", error=str(e))
                c_err = ui.Container(
                    ui.TextDisplay(f"{EMOJIS.CONTEXT.DENY} {ctx.author.mention}: {err_text}"),
                    accent_colour=COLORS.DENY,
                )
                view_err = ui.LayoutView()
                view_err.add_item(c_err)
                return await msg_obj.edit(embed=None, view=view_err)

        player.text_channel = ctx.channel
        player.last_requester = ctx.author.id
        player.touch()

        if query.startswith(("http://", "https://")):
            search = query
            if "spotify.com" in query:
                search = await resolve_spotify(query.split("?")[0].split("&")[0])
            elif "apple.com" in query:
                search = query.split("?")[0]
            candidates = [search]
        else:
            prefix = source_override or await self.get_search_prefix(ctx.author.id)
            candidates = [f"{prefix}{query}", f"ytmsearch:{query}"]

        try:
            was_playing = player.is_playing

            result = None
            for cand in candidates:
                try:
                    if upnext:
                        result = await player.play_next(cand, source=None)
                    else:
                        result = await player.enqueue(cand, source=None)
                except Exception as e:
                    log.error("Search failed for %s: %s", cand, e)
                    result = None
                if result and result.added:
                    break

            if not result or not result.added:
                not_found = await ctx.tr("cogs.music.play.no_results", query=query)
                c_nf = ui.Container(
                    ui.TextDisplay(f"{EMOJIS.CONTEXT.DENY} {ctx.author.mention}: {not_found}"),
                    accent_colour=COLORS.DENY,
                )
                view_nf = ui.LayoutView()
                view_nf.add_item(c_nf)
                with suppress(discord.NotFound):
                    await msg_obj.edit(embed=None, view=view_nf)
                return

            pos = (position - 1) if position is not None else 0
            if position is not None and not upnext:
                start = max(0, len(player.queue) - result.added)
                pos = max(0, min(position - 1, start))
                for offset in range(result.added):
                    with suppress(Exception):
                        player.queue.move(start + offset, pos + offset)

            if result.playlist is not None:
                msg_text = await ctx.tr(
                    "cogs.music.play.playlist_added",
                    count=result.added,
                    playlist_name=result.playlist.name,
                )
            else:
                track = result.first_track
                if upnext:
                    msg_text = await ctx.tr("cogs.music.play.added_upnext", title=track.title)
                elif position is not None:
                    msg_text = await ctx.tr(
                        "cogs.music.play.added_at_position", title=track.title, position=pos + 1
                    )
                else:
                    msg_text = await ctx.tr("cogs.music.play.added_to_queue", title=track.title)

            c_msg = ui.Container(
                ui.TextDisplay(f"{EMOJIS.CONTEXT.APPROVE} {ctx.author.mention}: {msg_text}"),
                accent_colour=COLORS.APPROVE,
            )
            v_msg = ui.LayoutView()
            v_msg.add_item(c_msg)
            await msg_obj.edit(embed=None, view=v_msg)

            if not was_playing:
                await player.skip(force=True)
            else:
                await self.refresh_panel(ctx.guild.id)

        except Exception as e:
            err_text = await ctx.tr("cogs.music.play.playback_error", error=str(e))
            c_err = ui.Container(
                ui.TextDisplay(f"{EMOJIS.CONTEXT.DENY} {ctx.author.mention}: {err_text}"),
                accent_colour=COLORS.DENY,
            )
            view_err = ui.LayoutView()
            view_err.add_item(c_err)
            with suppress(discord.NotFound):
                await msg_obj.edit(embed=None, view=view_err)

    play.flags_cls = PlayFlags
    play.callback.flags_cls = PlayFlags

    async def _lavalink_search(self, query: str, prefix: str = "ytmsearch:") -> list:
        node = next(
            (n for n in self.bot.flux.nodes.values() if n.status is NodeStatus.CONNECTED), None
        )
        if not node:
            return []

        search = f"{prefix}{query}" if not query.startswith(("http://", "https://")) else query
        try:
            result = await node.search(search, source=None)
        except Exception:
            return []
        if isinstance(result, Playlist):
            return list(result.tracks)[:10]
        return list(result)[:10]

    @play.autocomplete("query")
    async def play_autocomplete(
        self, interaction: Interaction, current: str
    ) -> list[app_commands.Choice[str]]:
        if not current or len(current) < 2:
            return []

        prefix = await self.get_search_prefix(interaction.user.id)
        tracks = await self._lavalink_search(current, prefix)

        choices = []
        for t in tracks:
            title = t.title or "Unknown"
            author = (t.author or "Unknown").replace(" - Topic", "").strip()
            duration = format_ms(t.length) if t.length else ""

            name = f"{title} – {author}"
            if duration:
                name += f" [{duration}]"
            if len(name) > 100:
                name = name[:97] + "..."

            value = t.uri or f"{title} {author}"
            if len(value) > 100:
                value = value[:100]

            choices.append(app_commands.Choice(name=name, value=value))

        return choices[:10]

    async def get_filters_translations(self, _ctx: object = None) -> dict:
        if _ctx is not None and hasattr(_ctx, "tr"):
            return {
                "LABEL": await _ctx.tr("cogs.music.play.filters_label"),
                "BASS_BOOST": await _ctx.tr("cogs.music.play.filter_bass_boost"),
                "NIGHTCORE": await _ctx.tr("cogs.music.play.filter_nightcore"),
                "VAPORWAVE": await _ctx.tr("cogs.music.play.filter_vaporwave"),
                "POP": await _ctx.tr("cogs.music.play.filter_pop"),
                "SOFT": await _ctx.tr("cogs.music.play.filter_soft"),
                "TREBLE_BOOST": await _ctx.tr("cogs.music.play.filter_treble_boost"),
                "KARAOKE": await _ctx.tr("cogs.music.play.filter_karaoke"),
                "8D": await _ctx.tr("cogs.music.play.filter_8d"),
                "TREMOLO": await _ctx.tr("cogs.music.play.filter_tremolo"),
                "VIBRATO": await _ctx.tr("cogs.music.play.filter_vibrato"),
                "RESET": await _ctx.tr("cogs.music.play.filter_reset"),
            }
        return {
            "LABEL": "Audio Filters",
            "BASS_BOOST": "Bass Boost",
            "NIGHTCORE": "Nightcore",
            "VAPORWAVE": "Vaporwave",
            "POP": "Pop",
            "SOFT": "Soft",
            "TREBLE_BOOST": "Treble Boost",
            "KARAOKE": "Karaoke",
            "8D": "8D",
            "TREMOLO": "Tremolo",
            "VIBRATO": "Vibrato",
            "RESET": "Reset Filters",
        }

    @command(
        name="source",
        description="Set your preferred music source.",
        brief="youtube music",
    )
    @app_commands.describe(source="The music source to use")
    @app_commands.choices(source=SOURCE_CHOICES)
    async def source(self, ctx: Context, source: str = None):
        if not ctx.interaction and not source:
            current = await self.get_user_source(ctx.author.id)

            placeholder_text = await ctx.tr("cogs.music.play.source_select_placeholder")

            class SourceSelect(Select):
                def __init__(self, cog):
                    self._cog = cog
                    options = [
                        SelectOption(label=c.name, value=c.value, default=(c.value == current))
                        for c in SOURCE_CHOICES[:25]
                    ]
                    super().__init__(
                        placeholder=placeholder_text, options=options, min_values=1, max_values=1
                    )

                async def callback(self, interaction: Interaction):
                    selected = self.values[0]
                    await self._cog.bot.db.execute(
                        """INSERT INTO public.music_source (user_id, source) VALUES ($1, $2)
                           ON CONFLICT (user_id) DO UPDATE SET source = EXCLUDED.source""",
                        interaction.user.id,
                        selected,
                    )
                    locale = await resolve_locale(
                        self._cog.bot,
                        user_id=interaction.user.id,
                        guild_id=interaction.guild.id if interaction.guild else None,
                    )
                    msg = await tr(
                        "cogs.music.play.source_set", locale=locale, source=selected.title()
                    )

                    c = ui.Container(
                        ui.TextDisplay(
                            f"{EMOJIS.CONTEXT.APPROVE} {interaction.user.mention}: {msg}"
                        ),
                        accent_colour=COLORS.APPROVE,
                    )
                    view = ui.LayoutView()
                    view.add_item(c)
                    await interaction.response.edit_message(view=view)

            current_msg = await ctx.tr("cogs.music.play.source_current", current=current.title())
            c = ui.Container(
                ui.TextDisplay(f"{EMOJIS.CONTEXT.NEUTRAL} {ctx.author.mention}: {current_msg}"),
                ui.ActionRow(SourceSelect(self)),
                accent_colour=COLORS.NEUTRAL,
            )
            view = ui.LayoutView(timeout=60)
            view.add_item(c)
            await ctx.send(view=view)
            return

        await self.bot.db.execute(
            """INSERT INTO public.music_source (user_id, source) VALUES ($1, $2)
               ON CONFLICT (user_id) DO UPDATE SET source = EXCLUDED.source""",
            ctx.author.id,
            source,
        )
        msg = await ctx.tr("cogs.music.play.source_set", source=source.title())
        c = ui.Container(
            ui.TextDisplay(f"{EMOJIS.CONTEXT.APPROVE} {ctx.author.mention}: {msg}"),
            accent_colour=COLORS.APPROVE,
        )
        view = ui.LayoutView()
        view.add_item(c)
        await ctx.send(view=view)
