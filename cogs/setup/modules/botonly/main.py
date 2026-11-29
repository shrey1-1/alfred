# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

from cogs.setup.modules._header import *


class BotOnlyMixin(MixinMeta):
    @group(
        name="botonly",
        description="Restrict channels to bots only.",
        invoke_without_command=True,
    )
    async def botonly(
        self,
        ctx: Context,
    ) -> None:
        await ctx.send_help(ctx.command)

    @botonly.command(
        name="add",
        description="Make a channel bot-only, deleting human messages.",
        brief="#bot-commands",
    )
    @FakePerms("manage_channels")
    async def botonly_add(
        self,
        ctx: Context,
        channel: discord.TextChannel,
    ) -> None:
        await ctx.bot.db.execute(
            "INSERT INTO public.botonly_channels (guild_id, channel_id) VALUES ($1, $2) ON CONFLICT DO NOTHING",
            ctx.guild.id,
            channel.id,
        )
        await ctx.approve(await ctx.tr("config.botonly.added", channel=channel.mention))

    @botonly.command(
        name="remove",
        description="Remove bot-only restriction from a channel.",
        brief="#bot-commands",
    )
    @FakePerms("manage_channels")
    async def botonly_remove(
        self,
        ctx: Context,
        channel: discord.TextChannel,
    ) -> None:
        result = await ctx.bot.db.execute(
            "DELETE FROM public.botonly_channels WHERE guild_id = $1 AND channel_id = $2",
            ctx.guild.id,
            channel.id,
        )
        if result == "DELETE 0":
            return await ctx.error(await ctx.tr("config.botonly.not_set", channel=channel.mention))
        await ctx.approve(await ctx.tr("config.botonly.removed", channel=channel.mention))

    @botonly.command(
        name="list",
        description="View all bot-only channels in this server.",
    )
    async def botonly_list(
        self,
        ctx: Context,
    ) -> None:
        rows = await ctx.bot.db.fetch(
            "SELECT channel_id FROM public.botonly_channels WHERE guild_id = $1",
            ctx.guild.id,
        )
        if not rows:
            return await ctx.error(await ctx.tr("config.botonly.list_empty"))
        entries = []
        for r in rows:
            ch = ctx.guild.get_channel(r["channel_id"])
            entries.append(ch.mention if ch else f"`{r['channel_id']}`")
        title = await ctx.tr("config.botonly.list_title")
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
