# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

from cogs.music.modules._header import *
from bot.slug.compat import has_guild_tier, TIER_PREMIUM


class ControlsMixin(MixinMeta):
    @command(
        name="247",
        description="Toggle 24/7 mode — bot stays in VC indefinitely.",
        aliases=["twentyfourseven"],
    )
    @has_guild_tier(TIER_PREMIUM)
    async def twentyfourseven(self, ctx: Context):
        if not ctx.author.guild_permissions.administrator:
            msg = await ctx.tr("cogs.music.controls.admin_required")
            c = ui.Container(
                ui.TextDisplay(f"{EMOJIS.CONTEXT.WARN} {ctx.author.mention}: {msg}"),
                accent_colour=COLORS.WARN,
            )
            v = ui.LayoutView()
            v.add_item(c)
            return await ctx.send(view=v)

        current = await self.is_247(ctx.guild.id)
        new_state = not current

        await self.bot.db.execute(
            """INSERT INTO public.guild_247 (guild_id, enabled, enabled_by) VALUES ($1, $2, $3) ON CONFLICT (guild_id) DO UPDATE SET enabled = EXCLUDED.enabled, enabled_by = EXCLUDED.enabled_by, enabled_at = NOW()""",
            ctx.guild.id,
            new_state,
            ctx.author.id,
        )

        player = await self.get_player(ctx)
        if player:
            await self.apply_247(player)

        msg = (
            await ctx.tr("cogs.music.controls.247_enabled")
            if new_state
            else await ctx.tr("cogs.music.controls.247_disabled")
        )
        c = ui.Container(
            ui.TextDisplay(f"{EMOJIS.CONTEXT.APPROVE} {ctx.author.mention}: {msg}"),
            accent_colour=COLORS.APPROVE,
        )
        v = ui.LayoutView()
        v.add_item(c)
        await ctx.send(view=v)

    @command(name="pause", description="Pause the current track.")
    async def pause(self, ctx: Context):
        if not await self.check_voice(ctx):
            return
        player = await self.get_player(ctx)
        if not player or not player.is_playing:
            msg = await ctx.tr("cogs.music.controls.already_paused")
            c = ui.Container(
                ui.TextDisplay(f"{EMOJIS.CONTEXT.WARN} {ctx.author.mention}: {msg}"),
                accent_colour=COLORS.WARN,
            )
            v = ui.LayoutView()
            v.add_item(c)
            return await ctx.send(view=v)
        try:
            await player.pause(True)
        except (aiohttp.ClientOSError, aiohttp.ClientConnectorError):
            msg = await ctx.tr("cogs.music.controls.lavalink_error")
            c = ui.Container(
                ui.TextDisplay(f"{EMOJIS.CONTEXT.WARN} {ctx.author.mention}: {msg}"),
                accent_colour=COLORS.WARN,
            )
            v = ui.LayoutView()
            v.add_item(c)
            return await ctx.send(view=v)
        msg = await ctx.tr("cogs.music.controls.paused")
        c = ui.Container(
            ui.TextDisplay(f"{EMOJIS.CONTEXT.APPROVE} {ctx.author.mention}: {msg}"),
            accent_colour=COLORS.APPROVE,
        )
        v = ui.LayoutView()
        v.add_item(c)
        await ctx.send(view=v)

    @command(name="loop", description="Loop the current track or queue.", brief="track")
    @app_commands.describe(mode="The loop mode (off, track, queue)")
    @app_commands.choices(
        mode=[
            app_commands.Choice(name="Off", value="off"),
            app_commands.Choice(name="Track", value="track"),
            app_commands.Choice(name="Queue", value="queue"),
        ]
    )
    async def loop_command(self, ctx: Context, mode: str = None):
        if not await self.check_voice(ctx):
            return

        player: SlugPlayer = ctx.guild.voice_client
        if not player or not player.is_connected:
            return

        if mode:
            player.loop_mode = mode.lower()
        else:
            modes = ["off", "track", "queue"]
            current_idx = modes.index(player.loop_mode) if player.loop_mode in modes else 0
            new_idx = (current_idx + 1) % len(modes)
            player.loop_mode = modes[new_idx]

        status = player.loop_mode.capitalize()
        msg = await ctx.tr("cogs.music.controls.loop_set", status=status)

        c = ui.Container(
            ui.TextDisplay(f"{EMOJIS.CONTEXT.APPROVE} {ctx.author.mention}: {msg}"),
            accent_colour=COLORS.APPROVE,
        )
        v = ui.LayoutView()
        v.add_item(c)
        await ctx.send(view=v)

        try:
            if player.np_message:
                view = discord.ui.View.from_message(player.np_message)
                if isinstance(view, NowPlayingView):
                    await view.refresh(None)
        except:
            pass

    @command(name="resume", description="Resume the current track.")
    async def resume(self, ctx: Context):
        if not await self.check_voice(ctx):
            return
        player = await self.get_player(ctx)
        if not player or not player.is_paused:
            msg = await ctx.tr("cogs.music.controls.not_paused")
            c = ui.Container(
                ui.TextDisplay(f"{EMOJIS.CONTEXT.WARN} {ctx.author.mention}: {msg}"),
                accent_colour=COLORS.WARN,
            )
            v = ui.LayoutView()
            v.add_item(c)
            return await ctx.send(view=v)
        try:
            await player.pause(False)
        except (aiohttp.ClientOSError, aiohttp.ClientConnectorError):
            msg = await ctx.tr("cogs.music.controls.lavalink_error")
            c = ui.Container(
                ui.TextDisplay(f"{EMOJIS.CONTEXT.WARN} {ctx.author.mention}: {msg}"),
                accent_colour=COLORS.WARN,
            )
            v = ui.LayoutView()
            v.add_item(c)
            return await ctx.send(view=v)
        player.touch()
        msg = await ctx.tr("cogs.music.controls.resumed")
        c = ui.Container(
            ui.TextDisplay(f"{EMOJIS.CONTEXT.APPROVE} {ctx.author.mention}: {msg}"),
            accent_colour=COLORS.APPROVE,
        )
        v = ui.LayoutView()
        v.add_item(c)
        await ctx.send(view=v)

    @command(name="skip", description="Skip the current track.")
    async def skip(self, ctx: Context):
        if not await self.check_voice(ctx):
            return
        player = await self.get_player(ctx)
        if not player or not player.is_playing:
            msg = await ctx.tr("cogs.music.controls.nothing_to_skip")
            c = ui.Container(
                ui.TextDisplay(f"{EMOJIS.CONTEXT.WARN} {ctx.author.mention}: {msg}"),
                accent_colour=COLORS.WARN,
            )
            v = ui.LayoutView()
            v.add_item(c)
            return await ctx.send(view=v)
        old_track = player.current
        player.touch()
        await player.skip(force=True)
        msg = await ctx.tr("cogs.music.controls.skipped", track=old_track.title)
        c = ui.Container(
            ui.TextDisplay(f"{EMOJIS.CONTEXT.APPROVE} {ctx.author.mention}: {msg}"),
            accent_colour=COLORS.APPROVE,
        )
        v = ui.LayoutView()
        v.add_item(c)
        await ctx.send(view=v)

    @command(name="stop", description="Stop playback and leave channel.")
    async def stop(self, ctx: Context):
        if not await self.check_voice(ctx):
            return
        player = await self.get_player(ctx)
        if player:
            player.queue.reset()
            player.loop_mode = "off"
            await player.disconnect()
            msg = await ctx.tr("cogs.music.controls.stopped")
            c = ui.Container(
                ui.TextDisplay(f"{EMOJIS.CONTEXT.APPROVE} {ctx.author.mention}: {msg}"),
                accent_colour=COLORS.APPROVE,
            )
            v = ui.LayoutView()
            v.add_item(c)
            await ctx.send(view=v)

    @command(
        name="disconnect",
        aliases=["dc"],
        description="Disconnect the bot from the voice channel.",
    )
    async def disconnect(self, ctx: Context):
        if not ctx.author.voice:
            msg = await ctx.tr("cogs.music.base.voice_required")
            c = ui.Container(
                ui.TextDisplay(f"{EMOJIS.CONTEXT.WARN} {ctx.author.mention}: {msg}"),
                accent_colour=COLORS.WARN,
            )
            v = ui.LayoutView()
            v.add_item(c)
            return await ctx.send(view=v)

        vc = ctx.guild.voice_client
        if not vc:
            msg = await ctx.tr("cogs.music.controls.not_connected")
            c = ui.Container(
                ui.TextDisplay(f"{EMOJIS.CONTEXT.WARN} {ctx.author.mention}: {msg}"),
                accent_colour=COLORS.WARN,
            )
            v = ui.LayoutView()
            v.add_item(c)
            return await ctx.send(view=v)

        if vc.channel != ctx.author.voice.channel:
            msg = await ctx.tr("cogs.music.base.wrong_channel", channel=vc.channel.mention)
            c = ui.Container(
                ui.TextDisplay(f"{EMOJIS.CONTEXT.WARN} {ctx.author.mention}: {msg}"),
                accent_colour=COLORS.WARN,
            )
            v = ui.LayoutView()
            v.add_item(c)
            return await ctx.send(view=v)

        player = await self.get_player(ctx)
        if player:
            player.queue.reset()
            player.loop_mode = "off"
            await player.disconnect()
        else:
            await vc.disconnect(force=True)

        msg = await ctx.tr("cogs.music.controls.stopped")
        c = ui.Container(
            ui.TextDisplay(f"{EMOJIS.CONTEXT.APPROVE} {ctx.author.mention}: {msg}"),
            accent_colour=COLORS.APPROVE,
        )
        v = ui.LayoutView()
        v.add_item(c)
        await ctx.send(view=v)

    @command(name="volume", description="Set the volume.", brief="50")
    async def volume(self, ctx: Context, level: int):
        if not await self.check_voice(ctx):
            return
        if not 0 <= level <= 100:
            msg = await ctx.tr("cogs.music.controls.invalid_volume")
            c = ui.Container(
                ui.TextDisplay(f"{EMOJIS.CONTEXT.WARN} {ctx.author.mention}: {msg}"),
                accent_colour=COLORS.WARN,
            )
            v = ui.LayoutView()
            v.add_item(c)
            return await ctx.send(view=v)
        player = await self.get_player(ctx)
        if player:
            try:
                await player.set_volume(level)
            except (aiohttp.ClientOSError, aiohttp.ClientConnectorError):
                msg = await ctx.tr("cogs.music.controls.lavalink_error")
                c = ui.Container(
                    ui.TextDisplay(f"{EMOJIS.CONTEXT.WARN} {ctx.author.mention}: {msg}"),
                    accent_colour=COLORS.WARN,
                )
                v = ui.LayoutView()
                v.add_item(c)
                return await ctx.send(view=v)
            msg = await ctx.tr("cogs.music.controls.volume_set", level=level)
            c = ui.Container(
                ui.TextDisplay(f"{EMOJIS.CONTEXT.APPROVE} {ctx.author.mention}: {msg}"),
                accent_colour=COLORS.APPROVE,
            )
            v = ui.LayoutView()
            v.add_item(c)
            await ctx.send(view=v)

    @command(
        name="autoplay",
        description="Toggle autoplay — similar songs play automatically when the queue ends.",
    )
    async def autoplay(self, ctx: Context):
        if not await self.check_voice(ctx):
            return
        player = await self.get_player(ctx)
        if not player:
            return
        new_state = not player.autoplay_enabled
        player.set_autoplay(new_state)
        if new_state:
            msg = await ctx.tr("cogs.music.controls.autoplay_enabled")
            c = ui.Container(
                ui.TextDisplay(f"{EMOJIS.CONTEXT.APPROVE} {ctx.author.mention}: {msg}"),
                accent_colour=COLORS.APPROVE,
            )
        else:
            msg = await ctx.tr("cogs.music.controls.autoplay_disabled")
            c = ui.Container(
                ui.TextDisplay(f"{EMOJIS.CONTEXT.WARN} {ctx.author.mention}: {msg}"),
                accent_colour=COLORS.WARN,
            )
        v = ui.LayoutView()
        v.add_item(c)
        await ctx.send(view=v)

    @command(name="shuffle", description="Shuffle the queue.")
    async def shuffle(self, ctx: Context):
        if not await self.check_voice(ctx):
            return
        player = await self.get_player(ctx)
        if not player or player.queue.is_empty:
            msg = await ctx.tr("cogs.music.controls.queue_empty")
            c = ui.Container(
                ui.TextDisplay(f"{EMOJIS.CONTEXT.WARN} {ctx.author.mention}: {msg}"),
                accent_colour=COLORS.WARN,
            )
            v = ui.LayoutView()
            v.add_item(c)
            return await ctx.send(view=v)
        count = len(player.queue)
        player.queue.shuffle()
        msg = await ctx.tr("cogs.music.controls.shuffled", count=count)
        c = ui.Container(
            ui.TextDisplay(f"{EMOJIS.CONTEXT.APPROVE} {ctx.author.mention}: {msg}"),
            accent_colour=COLORS.APPROVE,
        )
        v = ui.LayoutView()
        v.add_item(c)
        await ctx.send(view=v)

    @group(
        name="queue",
        description="Show or manage the music queue.",
        invoke_without_command=True,
    )
    async def queue(self, ctx: Context):
        player = await self.get_player(ctx)
        if not player or (player.queue.is_empty and not player.current):
            msg = await ctx.tr("cogs.music.controls.queue_empty")
            return await ctx.warn(msg)
        translations = await self.get_ui_translations(ctx)
        view = QueueView(player, ctx.author.id, translations)
        view.message = await ctx.send(view=view)

    @queue.command(name="clear", description="Clear the music queue.")
    async def queue_clear(self, ctx: Context):
        if not await self.check_voice(ctx):
            return
        player = await self.get_player(ctx)
        if not player or player.queue.is_empty:
            msg = await ctx.tr("cogs.music.controls.queue_empty")
            return await ctx.warn(msg)

        player.queue.clear()

        msg = await ctx.tr("cogs.music.controls.queue_cleared")
        c = ui.Container(
            ui.TextDisplay(f"{EMOJIS.CONTEXT.APPROVE} {ctx.author.mention}: {msg}"),
            accent_colour=COLORS.APPROVE,
        )
        v = ui.LayoutView()
        v.add_item(c)
        await ctx.send(view=v)

    @command(
        name="current",
        description="Show detailed info about the current track.",
    )
    async def nowplaying(self, ctx: Context):
        player = await self.get_player(ctx)
        if not player or not player.current:
            msg = await ctx.tr("cogs.music.controls.nothing_playing")
            c = ui.Container(
                ui.TextDisplay(f"{EMOJIS.CONTEXT.WARN} {ctx.author.mention}: {msg}"),
                accent_colour=COLORS.WARN,
            )
            v = ui.LayoutView()
            v.add_item(c)
            return await ctx.send(view=v)

        view = NowPlayingView(self, player, player.current)
        view.message = await ctx.send(view=view)
