# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

from cogs.setup.modules._header import *


class StickymessageMixin(MixinMeta):
    @group(
        name="stickymessage",
        description="Manage sticky messages for channels.",
        aliases=["sticky"],
        invoke_without_command=True,
    )
    async def stickymessage(
        self,
        ctx: Context,
    ) -> None:
        await ctx.send_help(ctx.command)

    @stickymessage.command(
        name="add",
        description="Set a sticky message for a channel.",
        brief="#announcements Welcome to the server!",
    )
    @FakePerms("manage_guild")
    async def stickymessage_add(
        self,
        ctx: Context,
        channel: discord.TextChannel,
        *,
        message: str,
    ) -> None:
        from bot.slug.compat import enforce_limit

        already = await ctx.bot.db.fetchval(
            "SELECT 1 FROM public.stickymessage WHERE guild_id = $1 AND channel_id = $2",
            ctx.guild.id,
            channel.id,
        )
        if not already:
            err = await enforce_limit(
                self.bot,
                ctx,
                "sticky_channel",
                "SELECT COUNT(*) FROM public.stickymessage WHERE guild_id = $1 AND channel_id = $2",
                ctx.guild.id,
                channel.id,
            )
            if err:
                return await ctx.error(err)
            err2 = await enforce_limit(
                self.bot,
                ctx,
                "sticky_server",
                "SELECT COUNT(*) FROM public.stickymessage WHERE guild_id = $1",
                ctx.guild.id,
            )
            if err2:
                return await ctx.error(err2)
        await ctx.bot.db.execute(
            """INSERT INTO public.stickymessage (guild_id, channel_id, message)
            VALUES ($1, $2, $3) ON CONFLICT (guild_id, channel_id)
            DO UPDATE SET message = EXCLUDED.message, updated_at = NOW()""",
            ctx.guild.id,
            channel.id,
            message,
        )
        await ctx.approve(await ctx.tr("config.stickymessage.set", channel=channel.mention))

    @stickymessage.command(
        name="remove",
        description="Remove the sticky message from a channel.",
        brief="#announcements",
    )
    @FakePerms("manage_guild")
    async def stickymessage_remove(
        self,
        ctx: Context,
        channel: discord.TextChannel,
    ) -> None:
        result = await ctx.bot.db.execute(
            "DELETE FROM public.stickymessage WHERE guild_id = $1 AND channel_id = $2",
            ctx.guild.id,
            channel.id,
        )
        if result == "DELETE 0":
            return await ctx.error(
                await ctx.tr("config.stickymessage.not_set", channel=channel.mention)
            )
        await ctx.approve(await ctx.tr("config.stickymessage.removed", channel=channel.mention))

    @stickymessage.command(
        name="list",
        description="View all sticky messages in this server.",
    )
    @FakePerms("manage_guild")
    async def stickymessage_list(
        self,
        ctx: Context,
    ) -> None:
        rows = await ctx.bot.db.fetch(
            "SELECT channel_id, message FROM public.stickymessage WHERE guild_id = $1",
            ctx.guild.id,
        )
        if not rows:
            return await ctx.error(await ctx.tr("config.stickymessage.list_empty"))
        entries = []
        for r in rows:
            ch = ctx.guild.get_channel(r["channel_id"])
            ch_str = ch.mention if ch else f"`{r['channel_id']}`"
            entries.append(
                f"{ch_str} — {r['message'][:60]}{'...' if len(r['message']) > 60 else ''}"
            )
        title = await ctx.tr("config.stickymessage.list_title")
        embeds = []
        for chunk in discord.utils.as_chunks(entries, 10):
            embed = discord.Embed(
                title=title,
                description="\n".join(chunk),
                color=ctx.color,
            )
            embeds.append(embed)
        paginator = Paginator(ctx, entries=embeds, per_page=1, counter=False)
        await paginator.start()
