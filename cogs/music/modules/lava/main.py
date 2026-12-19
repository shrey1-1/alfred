# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

from typing import TYPE_CHECKING

from cogs.music.modules._header import *

if TYPE_CHECKING:
    from cogs.music.music import Music


def _is_connected(node: "fluxwave.Node") -> bool:
    return node.status is NodeStatus.CONNECTED


class LavaMixin(MixinMeta):
    @group(
        name="lavalink",
        aliases=["lava", "node"],
        description="View Lavalink node statistics and information.",
        invoke_without_command=True,
    )
    async def lava(self, ctx: Context):
        await ctx.send_help(ctx.command)

    @lava.command(
        name="stats",
        description="View detailed statistics for all connected Lavalink nodes.",
        brief="Slug Node 1",
    )
    async def lavalink_stats(self, ctx: Context, *, identifier: str = None):
        nodes = list(self.bot.flux.nodes.values())
        if not nodes:
            return await ctx.warn(await ctx.tr("cogs.music.lavalink.no_nodes_connected"))

        _SOURCE_DISPLAY = {
            "youtube": "YouTube",
            "youtubemusic": "YouTube Music",
            "applemusic": "Apple Music",
            "amazonmusic": "Amazon Music",
            "jiosaavn": "JioSaavn",
            "jiosavanji": "JioSaavn",
            "pornhub": "PornHub",
            "soundcloud": "SoundCloud",
            "bandcamp": "Bandcamp",
            "spotify": "Spotify",
            "deezer": "Deezer",
            "yandexmusic": "Yandex Music",
            "vkmusic": "VK Music",
            "tidal": "Tidal",
            "flowery-tts": "Flowery TTS",
            "twitch": "Twitch",
            "vimeo": "Vimeo",
            "http": "HTTP",
            "local": "Local",
            "nico": "Niconico",
        }

        async def _build_node_container(node: fluxwave.Node):
            s = node.stats
            if not s:
                return ui.Container(
                    ui.TextDisplay(await ctx.tr("cogs.music.lavalink.no_stats_available")),
                    accent_colour=COLORS.WARN,
                )

            info = node.info
            if info is None:
                try:
                    info = await node.fetch_info()
                except Exception as exc:
                    log.warning("failed to fetch /v4/info for %s: %s", node.identifier, exc)
                    info = None

            sources: set[str] = set()
            if info is not None:
                for sm in info.source_managers:
                    sm_lower = sm.lower()
                    sources.add(_SOURCE_DISPLAY.get(sm_lower, sm.replace("-", " ").title()))
                for plugin in info.plugins:
                    if "filter" in (plugin.name or "").lower():
                        sources.add("Audio Filters")

            sources_list = sorted(sources)
            sources_text = ", ".join(sources_list) if sources_list else "Unavailable"

            used_mb = round((s.memory.used or 0) / 1024 / 1024, 1)
            allocated_mb = round((s.memory.allocated or 0) / 1024 / 1024, 1)
            free_mb = round((s.memory.free or 0) / 1024 / 1024, 1)
            reservable_mb = round((s.memory.reservable or 0) / 1024 / 1024, 1)

            uptime = str(timedelta(milliseconds=s.uptime)).split(".")[0]

            active_players = s.playing_players or 0
            total_players = s.players or 0

            cpu_process = round((s.cpu.lavalink_load or 0) * 100, 1)
            cpu_system = round((s.cpu.system_load or 0) * 100, 1)

            c = ui.Container(
                ui.TextDisplay(f"### {EMOJIS.CONTEXT.PING} Node: **{node.identifier}**"),
                ui.Separator(),
                ui.TextDisplay(
                    f"**Uptime:** `{uptime}` | **Players:** `{active_players}/{total_players}`"
                ),
                ui.TextDisplay(f"**Heap:** `{used_mb}/{allocated_mb} MB` (Free: `{free_mb} MB`)"),
                ui.TextDisplay(f"**Reservable:** `{reservable_mb} MB`"),
                ui.TextDisplay(
                    f"**CPU Load:** Lavalink: `{cpu_process}%` | System: `{cpu_system}%`"
                ),
                ui.Separator(),
                ui.TextDisplay(f"**Supported Sources:** ({len(sources_list)})\n{sources_text}"),
                accent_colour=COLORS.NEUTRAL,
            )
            return c

        class NodeSelect(Select):
            def __init__(self, cog: "Music", all_nodes: list[fluxwave.Node], placeholder: str):
                self.cog = cog
                self.all_nodes = all_nodes
                options = [
                    discord.SelectOption(
                        label=node.identifier,
                        value=node.identifier,
                        emoji="🟢" if _is_connected(node) else "🔴",
                    )
                    for node in all_nodes
                ]
                super().__init__(placeholder=placeholder, options=options)

            async def callback(self, interaction: Interaction):
                node = next((n for n in self.all_nodes if n.identifier == self.values[0]), None)
                if not node:
                    return await interaction.response.send_message(
                        await ctx.tr("cogs.music.lavalink.node_not_found"), ephemeral=True
                    )

                c = await _build_node_container(node)
                view = ui.LayoutView()
                view.add_item(c)
                view.add_item(
                    ui.ActionRow(NodeSelect(self.cog, self.all_nodes, _select_placeholder))
                )
                await interaction.response.edit_message(view=view)

        _select_placeholder = await ctx.tr("cogs.music.lavalink.select_node_placeholder")

        if identifier:
            target_node = next(
                (n for n in nodes if n.identifier.lower() == identifier.lower()), None
            )
            if not target_node:
                return await ctx.warn(
                    await ctx.tr(
                        "cogs.music.lavalink.node_identifier_not_found", identifier=identifier
                    )
                )

            c = await _build_node_container(target_node)
            view = ui.LayoutView()
            view.add_item(c)
            view.add_item(ui.ActionRow(NodeSelect(self, nodes, _select_placeholder)))
            return await ctx.send(view=view)

        c = ui.Container(
            ui.TextDisplay(
                f"### {EMOJIS.CONTEXT.PING} {await ctx.tr('cogs.music.lavalink.stats_title')}"
            ),
            ui.Separator(),
            ui.TextDisplay(
                f"Total Nodes: **{len(nodes)}** ({sum(1 for n in nodes if _is_connected(n))} online)"
            ),
            ui.TextDisplay(await ctx.tr("cogs.music.lavalink.select_node_for_stats")),
            accent_colour=COLORS.NEUTRAL,
        )

        view = ui.LayoutView()
        view.add_item(c)
        view.add_item(ui.ActionRow(NodeSelect(self, nodes, _select_placeholder)))
        await ctx.send(view=view)

    @lava.command(name="list", description="List all configured Lavalink nodes and their status.")
    async def lavalink_list(self, ctx: Context):
        nodes = list(self.bot.flux.nodes.values())
        if not nodes:
            return await ctx.warn(await ctx.tr("cogs.music.lavalink.no_nodes_connected"))

        desc = ""
        for node in nodes:
            status = "🟢" if _is_connected(node) else "🔴"
            players = node.stats.playing_players if node.stats else 0
            desc += f"{status} **{node.identifier}** — `{players}` players\n"

        c = ui.Container(
            ui.TextDisplay(
                f"### {EMOJIS.CONTEXT.PING} {await ctx.tr('cogs.music.lavalink.list_title')}"
            ),
            ui.Separator(),
            ui.TextDisplay(desc),
            accent_colour=COLORS.NEUTRAL,
        )
        v = ui.LayoutView()
        v.add_item(c)
        await ctx.send(view=v)
