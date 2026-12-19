# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

from cogs.music.modules._header import *
from bot.slug.compat import has_guild_tier, TIER_PREMIUM


class FiltersMixin(MixinMeta):
    async def _filter_player(self, ctx: Context):
        # Alfred: same gate as the other playback controls: only listeners in the bot's VC.
        if not await self.check_voice(ctx):
            return None
        return await self.get_player(ctx)

    @group(
        name="audiofilter",
        description="Apply various audio filters to the music.",
        brief="bass 10",
        invoke_without_command=True,
    )
    @has_guild_tier(TIER_PREMIUM)
    async def filter_group(self, ctx: Context):
        await ctx.send_help(ctx.command)

    @filter_group.command(name="reset", description="Reset all audio filters.")
    async def filter_reset(self, ctx: Context):
        player = await self._filter_player(ctx)
        if not player:
            return
        await self._patch_lavalink(player, {"filters": {}})
        player.current_filter = "None"
        await ctx.send(
            f"{EMOJIS.CONTEXT.APPROVE} {ctx.author.mention}: {await ctx.tr('cogs.music.filters.reset')}"
        )

    @filter_group.command(
        name="bass", description="Apply bass boost filter.", aliases=["bassboost", "bb"], brief="50"
    )
    @app_commands.describe(percentage="The percentage of bass boost (0-100)")
    async def filter_bass(self, ctx: Context, percentage: int = 100):
        player = await self._filter_player(ctx)
        if not player:
            return

        if percentage == 0:
            await self._patch_lavalink(player, {"filters": {}})
            player.current_filter = "None"
            return await ctx.send(
                f"{EMOJIS.CONTEXT.APPROVE} {ctx.author.mention}: {await ctx.tr('cogs.music.filters.reset')}"
            )

        gain = max((percentage / 100) * 0.25, 0.05)
        bands = [
            {"band": 0, "gain": gain},
            {"band": 1, "gain": gain * 0.8},
            {"band": 2, "gain": gain * 0.6},
        ]

        if await self._patch_lavalink(player, {"filters": {"equalizer": bands}}):
            player.current_filter = "bass"
            await ctx.send(
                f"{EMOJIS.CONTEXT.APPROVE} {ctx.author.mention}: {await ctx.tr('cogs.music.filters.bass_set', percentage=percentage)}"
            )
        else:
            await ctx.send(
                f"{EMOJIS.CONTEXT.DENY} {ctx.author.mention}: {await ctx.tr('cogs.music.filters.failed')}"
            )

    @filter_group.command(name="nightcore", description="Apply nightcore filter.")
    async def filter_nightcore(self, ctx: Context):
        player = await self._filter_player(ctx)
        if not player:
            return
        if await self._patch_lavalink(
            player, {"filters": {"timescale": {"speed": 1.25, "pitch": 1.25}}}
        ):
            player.current_filter = "nightcore"
            await ctx.send(
                f"{EMOJIS.CONTEXT.APPROVE} {ctx.author.mention}: {await ctx.tr('cogs.music.filters.nightcore_applied')}"
            )

    @filter_group.command(name="vaporwave", description="Apply vaporwave filter.")
    async def filter_vaporwave(self, ctx: Context):
        player = await self._filter_player(ctx)
        if not player:
            return
        if await self._patch_lavalink(
            player, {"filters": {"timescale": {"speed": 0.85, "pitch": 0.8}}}
        ):
            player.current_filter = "vaporwave"
            await ctx.send(
                f"{EMOJIS.CONTEXT.APPROVE} {ctx.author.mention}: {await ctx.tr('cogs.music.filters.vaporwave_applied')}"
            )

    @filter_group.command(name="pop", description="Apply pop filter.", brief="")
    async def filter_pop(self, ctx: Context):
        player = await self._filter_player(ctx)
        if not player:
            return
        bands = [
            {"band": 0, "gain": -0.1},
            {"band": 1, "gain": 0.05},
            {"band": 2, "gain": 0.1},
            {"band": 3, "gain": 0.15},
        ]
        if await self._patch_lavalink(player, {"filters": {"equalizer": bands}}):
            player.current_filter = "pop"
            await ctx.send(
                f"{EMOJIS.CONTEXT.APPROVE} {ctx.author.mention}: {await ctx.tr('cogs.music.filters.pop_applied')}"
            )

    @filter_group.command(name="soft", description="Apply soft filter.")
    async def filter_soft(self, ctx: Context):
        player = await self._filter_player(ctx)
        if not player:
            return
        if await self._patch_lavalink(player, {"filters": {"lowPass": {"smoothing": 20.0}}}):
            player.current_filter = "soft"
            await ctx.send(
                f"{EMOJIS.CONTEXT.APPROVE} {ctx.author.mention}: {await ctx.tr('cogs.music.filters.soft_applied')}"
            )

    @filter_group.command(
        name="treble", description="Apply treble boost filter.", aliases=["trebleboost", "tb"]
    )
    async def filter_treble(self, ctx: Context):
        player = await self._filter_player(ctx)
        if not player:
            return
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
        if await self._patch_lavalink(player, {"filters": {"equalizer": bands}}):
            player.current_filter = "treble"
            await ctx.send(
                f"{EMOJIS.CONTEXT.APPROVE} {ctx.author.mention}: {await ctx.tr('cogs.music.filters.treble_applied')}"
            )

    @filter_group.command(name="karaoke", description="Apply karaoke filter.")
    async def filter_karaoke(self, ctx: Context):
        player = await self._filter_player(ctx)
        if not player:
            return
        payload = {
            "filters": {
                "karaoke": {
                    "level": 1.0,
                    "monoLevel": 1.0,
                    "filterBand": 220.0,
                    "filterWidth": 100.0,
                }
            }
        }
        if await self._patch_lavalink(player, payload):
            player.current_filter = "karaoke"
            await ctx.send(
                f"{EMOJIS.CONTEXT.APPROVE} {ctx.author.mention}: {await ctx.tr('cogs.music.filters.karaoke_applied')}"
            )

    @filter_group.command(name="8d", description="Apply 8D audio filter.")
    async def filter_8d(self, ctx: Context):
        player = await self._filter_player(ctx)
        if not player:
            return
        if await self._patch_lavalink(player, {"filters": {"rotation": {"rotationHz": 0.2}}}):
            player.current_filter = "8d"
            await ctx.send(
                f"{EMOJIS.CONTEXT.APPROVE} {ctx.author.mention}: {await ctx.tr('cogs.music.filters.8d_applied')}"
            )

    @filter_group.command(name="tremolo", description="Apply tremolo filter.")
    async def filter_tremolo(self, ctx: Context):
        player = await self._filter_player(ctx)
        if not player:
            return
        if await self._patch_lavalink(
            player, {"filters": {"tremolo": {"frequency": 2.0, "depth": 0.5}}}
        ):
            player.current_filter = "tremolo"
            await ctx.send(
                f"{EMOJIS.CONTEXT.APPROVE} {ctx.author.mention}: {await ctx.tr('cogs.music.filters.tremolo_applied')}"
            )

    @filter_group.command(name="vibrato", description="Apply vibrato filter.")
    async def filter_vibrato(self, ctx: Context):
        player = await self._filter_player(ctx)
        if not player:
            return
        if await self._patch_lavalink(
            player, {"filters": {"vibrato": {"frequency": 2.0, "depth": 0.5}}}
        ):
            player.current_filter = "vibrato"
            await ctx.send(
                f"{EMOJIS.CONTEXT.APPROVE} {ctx.author.mention}: {await ctx.tr('cogs.music.filters.vibrato_applied')}"
            )
