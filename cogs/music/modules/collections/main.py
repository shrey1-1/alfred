# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

from cogs.music.modules._header import *


class CollectionsMixin(MixinMeta):
    @group(
        name="liked",
        description="View and manage your liked songs.",
        aliases=["favorites", "likes"],
        invoke_without_command=True,
    )
    async def liked(self, ctx: Context):
        await ctx.send_help(ctx.command)

    @liked.command(name="list", description="View all your liked songs.", aliases=["view"])
    async def liked_list(self, ctx: Context):
        songs = await self.bot.db.fetch(
            """
            SELECT title, author, uri, duration_ms, added_at
            FROM public.user_liked_songs
            WHERE user_id = $1
            ORDER BY added_at DESC
            """,
            ctx.author.id,
        )
        if not songs:
            msg = await ctx.tr("cogs.music.liked.no_songs")
            return await ctx.warn(msg)

        t: dict = {}
        view = LikedSongsView(songs, ctx.author.id, t)
        view.message = await ctx.send(view=view)

    @liked.command(name="play", description="Play all your liked songs")
    async def liked_play(self, ctx: Context):
        if not await self.check_voice(ctx):
            return

        songs = await self.bot.db.fetch(
            """SELECT title, uri, author FROM public.user_liked_songs WHERE user_id = $1 ORDER BY added_at DESC""",
            ctx.author.id,
        )
        if not songs:
            msg = await ctx.tr("cogs.music.liked.no_songs")
            return await ctx.warn(msg)

        player = await self.get_player(ctx)
        if not player:
            player = await ctx.author.voice.channel.connect(cls=SlugPlayer, self_deaf=True)
            player.text_channel = ctx.channel
            await self.apply_247(player)

        player.text_channel = ctx.channel
        player.touch()
        was_playing = player.is_playing

        loaded = 0
        for s in songs:
            for q in (s["uri"], f"ytmsearch:{s['title']} {s['author']}"):
                if not q:
                    continue
                try:
                    res = await player.enqueue(q, source=None)
                except Exception:
                    res = None
                if res and res.added:
                    loaded += res.added
                    break

        msg = await ctx.tr(
            "cogs.music.liked.queued", count=loaded, plural=("s" if loaded != 1 else "")
        )
        c = ui.Container(
            ui.TextDisplay(f"{EMOJIS.CONTEXT.APPROVE} {ctx.author.mention}: {msg}"),
            accent_colour=COLORS.APPROVE,
        )
        v = ui.LayoutView()
        v.add_item(c)
        await ctx.send(view=v)

        if not was_playing and not player.queue.is_empty:
            await player.skip(force=True)

    @liked.command(name="remove", description="Remove a song from your liked songs.", brief="1")
    @app_commands.describe(position="Position of the song to remove")
    async def liked_remove(self, ctx: Context, position: int):
        songs = await self.bot.db.fetch(
            """SELECT id, title FROM public.user_liked_songs WHERE user_id = $1 ORDER BY added_at DESC""",
            ctx.author.id,
        )
        if not songs:
            msg = await ctx.tr("cogs.music.liked.no_songs")
            return await ctx.warn(msg)

        if position < 1 or position > len(songs):
            msg = await ctx.tr("cogs.music.liked.invalid_position", max=len(songs))
            return await ctx.warn(msg)

        song = songs[position - 1]
        await self.bot.db.execute(
            "DELETE FROM public.user_liked_songs WHERE id = $1",
            song["id"],
        )

        msg = await ctx.tr("cogs.music.liked.removed", song=song["title"])
        c = ui.Container(
            ui.TextDisplay(f"{EMOJIS.CONTEXT.APPROVE} {ctx.author.mention}: {msg}"),
            accent_colour=COLORS.APPROVE,
        )
        v = ui.LayoutView()
        v.add_item(c)
        await ctx.send(view=v)

    @group(
        name="playlist",
        description="Manage your playlists.",
        invoke_without_command=True,
    )
    async def playlist(self, ctx: Context):
        await ctx.send_help(ctx.command)

    @playlist.command(name="create", description="Create a new playlist.", brief="My Favorites")
    @app_commands.describe(name="Name of the playlist")
    async def playlist_create(self, ctx: Context, *, name: str):
        count = await self.bot.db.fetchval(
            "SELECT COUNT(*) FROM public.user_playlists WHERE user_id = $1", ctx.author.id
        )
        if count >= 25:
            msg = await ctx.tr("cogs.music.playlist.max_playlists")
            c = ui.Container(
                ui.TextDisplay(f"{EMOJIS.CONTEXT.WARN} {ctx.author.mention}: {msg}"),
                accent_colour=COLORS.WARN,
            )
            v = ui.LayoutView()
            v.add_item(c)
            return await ctx.send(view=v)
        try:
            await self.bot.db.execute(
                "INSERT INTO public.user_playlists (user_id, name) VALUES ($1, $2)",
                ctx.author.id,
                name,
            )
            msg = await ctx.tr("cogs.music.playlist.created", name=name)
            c = ui.Container(
                ui.TextDisplay(f"{EMOJIS.CONTEXT.APPROVE} {ctx.author.mention}: {msg}"),
                accent_colour=COLORS.APPROVE,
            )
            v = ui.LayoutView()
            v.add_item(c)
            await ctx.send(view=v)
        except Exception:
            msg = await ctx.tr("cogs.music.playlist.already_exists", name=name)
            c = ui.Container(
                ui.TextDisplay(f"{EMOJIS.CONTEXT.WARN} {ctx.author.mention}: {msg}"),
                accent_colour=COLORS.WARN,
            )
            v = ui.LayoutView()
            v.add_item(c)
            await ctx.send(view=v)

    @playlist.command(name="delete", description="Delete a playlist.", brief="My Favorites")
    @app_commands.describe(name="Name of the playlist")
    async def playlist_delete(self, ctx: Context, *, name: str):
        result = await self.bot.db.execute(
            "DELETE FROM public.user_playlists WHERE user_id = $1 AND LOWER(name) = LOWER($2)",
            ctx.author.id,
            name,
        )
        if "DELETE 0" in str(result):
            msg = await ctx.tr("cogs.music.playlist.not_found", name=name)
            c = ui.Container(
                ui.TextDisplay(f"{EMOJIS.CONTEXT.WARN} {ctx.author.mention}: {msg}"),
                accent_colour=COLORS.WARN,
            )
            v = ui.LayoutView()
            v.add_item(c)
            return await ctx.send(view=v)
        msg = await ctx.tr("cogs.music.playlist.deleted", name=name)
        c = ui.Container(
            ui.TextDisplay(f"{EMOJIS.CONTEXT.APPROVE} {ctx.author.mention}: {msg}"),
            accent_colour=COLORS.APPROVE,
        )
        v = ui.LayoutView()
        v.add_item(c)
        await ctx.send(view=v)

    @playlist.command(
        name="list",
        description="List all your playlists.",
    )
    async def playlist_list(self, ctx: Context):
        playlists = await self.bot.db.fetch(
            """SELECT p.name, COUNT(t.id) as count FROM public.user_playlists p LEFT JOIN public.playlist_tracks t ON t.playlist_id = p.id WHERE p.user_id = $1 GROUP BY p.id, p.name ORDER BY p.name""",
            ctx.author.id,
        )
        if not playlists:
            msg = await ctx.tr("cogs.music.playlist.no_playlists")
            c = ui.Container(
                ui.TextDisplay(f"{EMOJIS.CONTEXT.WARN} {ctx.author.mention}: {msg}"),
                accent_colour=COLORS.WARN,
            )
            v = ui.LayoutView()
            v.add_item(c)
            return await ctx.send(view=v)

        title = await ctx.tr("cogs.music.playlist.your_playlists")
        desc = ""
        for p in playlists:
            desc += f"**{p['name']}** — {p['count']} tracks\n"

        c = ui.Container(
            ui.TextDisplay(f"### {title}"),
            ui.Separator(),
            ui.TextDisplay(desc),
            accent_colour=COLORS.NEUTRAL,
        )
        v = ui.LayoutView()
        v.add_item(c)
        await ctx.send(view=v)

    @playlist.command(name="view", description="View tracks in a playlist.", brief="My Favorites")
    @app_commands.describe(name="Name of the playlist")
    async def playlist_view(self, ctx: Context, *, name: str):
        pl = await self.bot.db.fetchrow(
            "SELECT id, name FROM public.user_playlists WHERE user_id = $1 AND LOWER(name) = LOWER($2)",
            ctx.author.id,
            name,
        )
        if not pl:
            return await ctx.warn(await ctx.tr("cogs.music.playlist.not_found", name=name))

        tracks = await self.bot.db.fetch(
            "SELECT title, author FROM public.playlist_tracks WHERE playlist_id = $1 ORDER BY id",
            pl["id"],
        )
        if not tracks:
            return await ctx.warn(await ctx.tr("cogs.music.playlist.no_tracks", name=pl["name"]))

        per_page = 10
        total = len(tracks)
        embeds: list[Embed] = []
        for page_idx, start in enumerate(range(0, total, per_page)):
            chunk = tracks[start : start + per_page]
            description = "\n".join(
                f"`{start + i + 1}.` **{t['title']}** by {t['author']}" for i, t in enumerate(chunk)
            )
            embed = Embed(
                title=await ctx.tr("cogs.music.playlist.embed_title", name=pl["name"]),
                description=description,
                color=COLORS.NEUTRAL,
            )
            embed.set_footer(text=await ctx.tr("cogs.music.playlist.embed_footer", count=total))
            embeds.append(embed)

        paginator = Paginator(ctx, entries=embeds)
        await paginator.start()

    @playlist.command(name="play", description="Play a playlist", brief="My Favorites")
    @app_commands.describe(name="Name of the playlist")
    async def playlist_play(self, ctx: Context, *, name: str):
        if not await self.check_voice(ctx):
            return

        pl = await self.bot.db.fetchrow(
            "SELECT id, name FROM public.user_playlists WHERE user_id = $1 AND LOWER(name) = LOWER($2)",
            ctx.author.id,
            name,
        )
        if not pl:
            msg = await ctx.tr("cogs.music.playlist.not_found", name=name)
            c = ui.Container(
                ui.TextDisplay(f"{EMOJIS.CONTEXT.WARN} {ctx.author.mention}: {msg}"),
                accent_colour=COLORS.WARN,
            )
            v = ui.LayoutView()
            v.add_item(c)
            return await ctx.send(view=v)

        tracks = await self.bot.db.fetch(
            "SELECT title, uri, author FROM public.playlist_tracks WHERE playlist_id = $1 ORDER BY id",
            pl["id"],
        )
        if not tracks:
            msg = await ctx.tr("cogs.music.playlist.no_tracks", name=pl["name"])
            c = ui.Container(
                ui.TextDisplay(f"{EMOJIS.CONTEXT.WARN} {ctx.author.mention}: {msg}"),
                accent_colour=COLORS.WARN,
            )
            v = ui.LayoutView()
            v.add_item(c)
            return await ctx.send(view=v)

        player = await self.get_player(ctx)
        if not player:
            player = await ctx.author.voice.channel.connect(cls=SlugPlayer, self_deaf=True)
            player.text_channel = ctx.channel
            await self.apply_247(player)

        player.text_channel = ctx.channel
        player.touch()
        was_playing = player.is_playing

        loaded = 0
        for t_data in tracks:
            for q in (t_data["uri"], f"ytmsearch:{t_data['title']} {t_data['author']}"):
                if not q:
                    continue
                try:
                    res = await player.enqueue(q, source=None)
                except Exception:
                    res = None
                if res and res.added:
                    loaded += res.added
                    break

        msg = await ctx.tr("cogs.music.playlist.playing", name=pl["name"], count=loaded)
        c = ui.Container(
            ui.TextDisplay(f"{EMOJIS.CONTEXT.APPROVE} {ctx.author.mention}: {msg}"),
            accent_colour=COLORS.APPROVE,
        )
        v = ui.LayoutView()
        v.add_item(c)
        await ctx.send(view=v)

        if not was_playing and not player.queue.is_empty:
            await player.skip(force=True)

    @playlist.command(
        name="add",
        description="Add a track (or full Spotify / YouTube Music playlist) to one of your playlists. Defaults to the currently playing track.",
        brief="My Favorites https://open.spotify.com/playlist/...",
        aliases=["save"],
    )
    async def playlist_add(
        self,
        ctx: Context,
        *,
        args: str = None,
    ):
        if not args:
            return await ctx.warn(await ctx.tr("cogs.music.playlist.specify_name"))

        playlists = await self.bot.db.fetch(
            "SELECT id, name FROM public.user_playlists WHERE user_id = $1 ORDER BY LENGTH(name) DESC",
            ctx.author.id,
        )
        if not playlists:
            return await ctx.warn(await ctx.tr("cogs.music.playlist.create_first"))

        args_norm = args.strip()
        lower = args_norm.lower()
        pl = None
        for p in playlists:
            name_lower = p["name"].lower()
            if lower == name_lower or lower.startswith(name_lower + " "):
                pl = p
                break
        if not pl:
            return await ctx.warn(await ctx.tr("cogs.music.playlist.no_match", query=args_norm))

        query = args_norm[len(pl["name"]) :].strip() or None

        def _row(t: Track) -> tuple:
            return (
                pl["id"],
                (t.title or "Unknown")[:512],
                (t.uri or "")[:2048],
                (t.author or "Unknown")[:512],
                int(t.length or 0),
            )

        async def _insert_rows(rows: list[tuple]) -> None:
            await self.bot.db.executemany(
                "INSERT INTO public.playlist_tracks (playlist_id, title, uri, author, duration_ms) VALUES ($1, $2, $3, $4, $5)",
                rows,
            )

        if query is None:
            player = await self.get_player(ctx)
            current = getattr(player, "current", None) if player else None
            if not current:
                return await ctx.warn(await ctx.tr("cogs.music.playlist.nothing_playing"))
            await _insert_rows([_row(current)])
            summary = await ctx.tr(
                "cogs.music.playlist.added_single", track=current.title, playlist=pl["name"]
            )
            loader_msg = None
        else:
            nodes = [n for n in self.bot.flux.nodes.values() if n.status is NodeStatus.CONNECTED]
            if not nodes:
                return await ctx.warn(await ctx.tr("cogs.music.playlist.no_nodes"))
            node = nodes[0]

            is_url = query.startswith(("http://", "https://"))
            loader_label = "playlist" if is_url else "track"
            fetching_msg = await ctx.tr("cogs.music.playlist.fetching", type=loader_label)
            loader_container = ui.Container(
                ui.TextDisplay(f"{EMOJIS.CONTEXT.LOADING} {ctx.author.mention}: {fetching_msg}"),
                accent_colour=COLORS.NEUTRAL,
            )
            loader_view = ui.LayoutView()
            loader_view.add_item(loader_container)
            loader_msg = await ctx.send(view=loader_view)

            search = query if is_url else f"ytmsearch:{query}"

            try:
                results = await node.search(search, source=None)
            except Exception as exc:
                log.warning("playlist add search failed for %r: %s", search, exc)
                results = None

            if not results and is_url and "spotify.com" in query:
                try:
                    results = await node.search(f"spsearch:{query}", source=None)
                except Exception:
                    results = None

            if not results:
                with suppress(Exception):
                    await loader_msg.delete()
                return await ctx.warn(await ctx.tr("cogs.music.playlist.no_results", query=query))

            if isinstance(results, Playlist):
                tracks = list(results.tracks)
                label = f"**{len(tracks)}** tracks from **{results.name}**"
            else:
                tracks = list(results)[:1]
                label = f"**{tracks[0].title}**" if tracks else ""

            if not tracks:
                with suppress(Exception):
                    await loader_msg.delete()
                return await ctx.warn(await ctx.tr("cogs.music.playlist.no_playable", query=query))

            await _insert_rows([_row(t) for t in tracks])
            summary = await ctx.tr(
                "cogs.music.playlist.added_multiple", label=label, playlist=pl["name"]
            )

        if loader_msg:
            with suppress(Exception):
                await loader_msg.delete()

        c = ui.Container(
            ui.TextDisplay(f"{EMOJIS.CONTEXT.APPROVE} {ctx.author.mention}: {summary}"),
            accent_colour=COLORS.APPROVE,
        )
        v = ui.LayoutView()
        v.add_item(c)
        await ctx.send(view=v)

    @playlist.command(
        name="remove", description="Remove a track from a playlist by position", brief="7"
    )
    @app_commands.describe(name="Name of the playlist", position="Track position to remove")
    async def playlist_remove(self, ctx: Context, name: str, position: int):
        pl = await self.bot.db.fetchrow(
            "SELECT id, name FROM public.user_playlists WHERE user_id = $1 AND LOWER(name) = LOWER($2)",
            ctx.author.id,
            name,
        )
        if not pl:
            msg = await ctx.tr("cogs.music.playlist.not_found", name=name)
            c = ui.Container(
                ui.TextDisplay(f"{EMOJIS.CONTEXT.WARN} {ctx.author.mention}: {msg}"),
                accent_colour=COLORS.WARN,
            )
            v = ui.LayoutView()
            v.add_item(c)
            return await ctx.send(view=v)

        tracks = await self.bot.db.fetch(
            "SELECT id FROM public.playlist_tracks WHERE playlist_id = $1 ORDER BY id",
            pl["id"],
        )
        if position < 1 or position > len(tracks):
            msg = await ctx.tr("cogs.music.playlist.invalid_position", max=len(tracks))
            c = ui.Container(
                ui.TextDisplay(f"{EMOJIS.CONTEXT.WARN} {ctx.author.mention}: {msg}"),
                accent_colour=COLORS.WARN,
            )
            v = ui.LayoutView()
            v.add_item(c)
            return await ctx.send(view=v)

        track_id = tracks[position - 1]["id"]
        await self.bot.db.execute("DELETE FROM public.playlist_tracks WHERE id = $1", track_id)
        msg = await ctx.tr("cogs.music.playlist.removed", position=position, name=pl["name"])
        c = ui.Container(
            ui.TextDisplay(f"{EMOJIS.CONTEXT.APPROVE} {ctx.author.mention}: {msg}"),
            accent_colour=COLORS.APPROVE,
        )
        v = ui.LayoutView()
        v.add_item(c)
        await ctx.send(view=v)
