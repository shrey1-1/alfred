# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

from cogs.music.modules._header import *
from cogs.music.panel import MusicPanelView, PanelSetupWizard


class PanelMixin(MixinMeta):
    async def _ensure_panel_table(self) -> None:
        await self.bot.db.execute(
            """CREATE TABLE IF NOT EXISTS public.music_panels (
                guild_id   BIGINT PRIMARY KEY,
                channel_id BIGINT NOT NULL,
                message_id BIGINT NOT NULL,
                level      TEXT NOT NULL DEFAULT 'advanced',
                created_by BIGINT,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )"""
        )

    async def _restore_music_panels(self) -> None:
        """Re-register persistent master panels so their buttons keep working
        after a restart."""
        await self.bot.wait_until_ready()
        try:
            await self._ensure_panel_table()
        except Exception:
            log.exception("[music-panel] could not ensure music_panels table")
            return

        try:
            rows = await self.bot.db.fetch(
                "SELECT guild_id, channel_id, message_id, level FROM public.music_panels"
            )
        except Exception:
            log.exception("[music-panel] could not load master panels")
            return

        restored = 0
        for row in rows:
            # Only this cluster's guilds will receive interactions for the panel.
            if not self.bot.get_guild(row["guild_id"]):
                continue
            try:
                view = MusicPanelView(
                    self,
                    level=row["level"] or "advanced",
                    guild_id=row["guild_id"],
                    channel_id=row["channel_id"],
                )
                self.bot.add_view(view, message_id=row["message_id"])
                restored += 1
            except Exception:
                log.exception("[music-panel] failed to restore panel for guild %s", row["guild_id"])

        if restored:
            log.info(
                "[music-panel] restored %d master panel(s) on cluster %s",
                restored,
                self.bot.cluster_id,
            )

    async def get_master_panel(self, guild_id: int):
        """Return the master-panel row for a guild, or None."""
        try:
            return await self.bot.db.fetchrow(
                "SELECT guild_id, channel_id, message_id, level FROM public.music_panels WHERE guild_id = $1",
                guild_id,
            )
        except Exception:
            return None

    async def refresh_panel(self, guild_id: int) -> None:
        """Redraw a guild's master panel in place to reflect the live player
        state (now-playing card + queue). No-op if the guild has no panel."""
        row = await self.get_master_panel(guild_id)
        if not row:
            return
        channel = self.bot.get_channel(row["channel_id"])
        if channel is None:
            return
        view = MusicPanelView(
            self,
            level=row["level"] or "advanced",
            guild_id=guild_id,
            channel_id=row["channel_id"],
        )
        try:
            await channel.get_partial_message(row["message_id"]).edit(view=view)
        except discord.NotFound:
            # Panel message was deleted — drop the stale row.
            with suppress(Exception):
                await self.bot.db.execute(
                    "DELETE FROM public.music_panels WHERE guild_id = $1", guild_id
                )
        except discord.HTTPException:
            pass

    @commands.guild_only()
    @group(
        name="panel",
        description="Create a music control panel.",
        invoke_without_command=True,
    )
    async def panel(self, ctx: Context):
        await ctx.send_help(ctx.command)

    @panel.command(
        name="setup",
        description="Guided setup for a music control panel (personal or server).",
    )
    async def panel_setup(self, ctx: Context):
        wizard = PanelSetupWizard(self, ctx)
        wizard.message = await ctx.send(view=wizard)

    @staticmethod
    def _norm_level(level: str | None) -> str:
        word = (level or "").strip().lower()
        if word in ("simple", "s", "basic", "user", "user-friendly", "userfriendly"):
            return "simple"
        return "advanced"

    @panel.command(
        name="personal",
        description="Summon a personal music panel that only you can control.",
        aliases=["me", "self"],
        brief="advanced",
    )
    async def panel_personal(self, ctx: Context, level: str = None):
        view = MusicPanelView(
            self,
            level=self._norm_level(level),
            guild_id=ctx.guild.id,
            channel_id=ctx.channel.id,
            invoker_id=ctx.author.id,
        )
        view.message = await ctx.send(view=view)

    @panel.command(
        name="server",
        description="Post a shared music panel for the whole server (requires Manage Server).",
        aliases=["master"],
        brief="advanced",
    )
    async def panel_server(self, ctx: Context, level: str = None):
        if not (
            ctx.author.guild_permissions.manage_guild or ctx.author.guild_permissions.administrator
        ):
            return await ctx.warn(
                "You need the **Manage Server** permission to create a server panel."
            )

        here = ctx.channel.permissions_for(ctx.guild.me)
        if not (here.view_channel and here.send_messages):
            return await ctx.warn(
                f"I don't have permission to send messages in {ctx.channel.mention}."
            )

        await self._ensure_panel_table()
        level_norm = self._norm_level(level)

        existing = await self.bot.db.fetchrow(
            "SELECT channel_id, message_id FROM public.music_panels WHERE guild_id = $1",
            ctx.guild.id,
        )
        if existing:
            old_channel = ctx.guild.get_channel(existing["channel_id"])
            if old_channel:
                try:
                    old_msg = await old_channel.fetch_message(existing["message_id"])
                    await old_msg.delete()
                except Exception:
                    pass

        view = MusicPanelView(
            self,
            level=level_norm,
            guild_id=ctx.guild.id,
            channel_id=ctx.channel.id,
        )
        try:
            panel_msg = await ctx.send(view=view)
        except discord.Forbidden:
            return await ctx.warn(
                f"I don't have permission to send messages in {ctx.channel.mention}."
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
            ctx.guild.id,
            ctx.channel.id,
            panel_msg.id,
            level_norm,
            ctx.author.id,
        )
        try:
            self.bot.add_view(view, message_id=panel_msg.id)
        except Exception:
            log.exception(
                "[music-panel] failed to register persistent view for guild %s", ctx.guild.id
            )

    @panel.command(
        name="remove",
        description="Remove this server's master music panel.",
        aliases=["delete"],
    )
    async def panel_remove(self, ctx: Context):
        if not (
            ctx.author.guild_permissions.manage_guild or ctx.author.guild_permissions.administrator
        ):
            return await ctx.warn(
                "You need the **Manage Server** permission to remove the master panel."
            )

        await self._ensure_panel_table()
        row = await self.bot.db.fetchrow(
            "SELECT channel_id, message_id FROM public.music_panels WHERE guild_id = $1",
            ctx.guild.id,
        )
        if not row:
            return await ctx.warn("This server has no master panel set up.")

        channel = ctx.guild.get_channel(row["channel_id"])
        if channel:
            try:
                msg = await channel.fetch_message(row["message_id"])
                await msg.delete()
            except Exception:
                pass

        await self.bot.db.execute(
            "DELETE FROM public.music_panels WHERE guild_id = $1", ctx.guild.id
        )

        c = ui.Container(
            ui.TextDisplay(f"{EMOJIS.CONTEXT.APPROVE} {ctx.author.mention}: Master panel removed."),
            accent_colour=COLORS.APPROVE,
        )
        v = ui.LayoutView()
        v.add_item(c)
        await ctx.send(view=v)
