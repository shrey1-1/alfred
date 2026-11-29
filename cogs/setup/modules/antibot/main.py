# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

from cogs.setup.modules._header import *


class AntiBotMixin(MixinMeta):
    @group(
        name="antibot",
        aliases=["nobot", "nobots"],
        description="Block all bots (except slug) from talking in a channel.",
        invoke_without_command=True,
    )
    async def antibot(
        self,
        ctx: Context,
    ) -> None:
        await ctx.send_help(ctx.command)

    @antibot.command(
        name="enable",
        aliases=["on", "add"],
        description="Enable antibot in a channel.",
        brief="#general",
    )
    @FakePerms("manage_channels")
    async def antibot_enable(
        self,
        ctx: Context,
        channel: discord.TextChannel = None,
    ) -> None:
        await self._antibot_ensure_loaded()
        channel = channel or ctx.channel

        if not ctx.guild.me.guild_permissions.manage_roles:
            return await ctx.warn(await ctx.tr("config.antibot.need_manage_roles"))

        if channel.id in self._antibot_channels:
            return await ctx.warn(
                await ctx.tr("config.antibot.already_enabled", channel=channel.mention)
            )

        await self.bot.db.execute(
            "INSERT INTO public.antibot_channels (guild_id, channel_id) VALUES ($1, $2) ON CONFLICT DO NOTHING",
            ctx.guild.id,
            channel.id,
        )
        self._antibot_channels.add(channel.id)

        exclude = self._antibot_whitelist.get(ctx.guild.id, set())
        count = self._antibot_lock_all(channel, exclude=exclude)
        await ctx.approve(
            await ctx.tr("config.antibot.enabled", channel=channel.mention, count=count)
        )

    @antibot.command(
        name="disable",
        aliases=["off", "remove"],
        description="Disable antibot in a channel and restore bot permissions.",
        brief="#general",
    )
    @FakePerms("manage_channels")
    async def antibot_disable(
        self,
        ctx: Context,
        channel: discord.TextChannel = None,
    ) -> None:
        await self._antibot_ensure_loaded()
        channel = channel or ctx.channel

        if channel.id not in self._antibot_channels:
            return await ctx.warn(
                await ctx.tr("config.antibot.not_enabled", channel=channel.mention)
            )

        await self.bot.db.execute(
            "DELETE FROM public.antibot_channels WHERE guild_id = $1 AND channel_id = $2",
            ctx.guild.id,
            channel.id,
        )
        self._antibot_channels.discard(channel.id)

        count = self._antibot_unlock_all(channel)
        await ctx.approve(
            await ctx.tr("config.antibot.disabled", channel=channel.mention, count=count)
        )

    @antibot.command(
        name="reset",
        aliases=["clear", "wipe"],
        description="Disable antibot in every channel and clear the whitelist.",
        brief="",
    )
    @FakePerms("manage_channels")
    async def antibot_reset(
        self,
        ctx: Context,
    ) -> None:
        await self._antibot_ensure_loaded()

        rows = await self.bot.db.fetch(
            "SELECT channel_id FROM public.antibot_channels WHERE guild_id = $1",
            ctx.guild.id,
        )
        if not rows:
            return await ctx.warn(await ctx.tr("config.antibot.nothing_to_reset"))

        for r in rows:
            channel = ctx.guild.get_channel(r["channel_id"])
            self._antibot_channels.discard(r["channel_id"])
            if channel is not None:
                self._antibot_unlock_all(channel)

        await self.bot.db.execute(
            "DELETE FROM public.antibot_channels WHERE guild_id = $1", ctx.guild.id
        )
        await self.bot.db.execute(
            "DELETE FROM public.antibot_whitelist WHERE guild_id = $1", ctx.guild.id
        )
        self._antibot_whitelist.pop(ctx.guild.id, None)

        await ctx.approve(await ctx.tr("config.antibot.reset", count=len(rows)))

    @antibot.command(
        name="list",
        aliases=["channels", "show"],
        description="List channels with antibot enabled.",
        brief="",
    )
    async def antibot_list(
        self,
        ctx: Context,
    ) -> None:
        await self._antibot_ensure_loaded()
        rows = await self.bot.db.fetch(
            "SELECT channel_id FROM public.antibot_channels WHERE guild_id = $1",
            ctx.guild.id,
        )
        if not rows:
            return await ctx.error(await ctx.tr("config.antibot.list_empty"))

        entries = []
        for r in rows:
            ch = ctx.guild.get_channel(r["channel_id"])
            entries.append(ch.mention if ch else f"`{r['channel_id']}`")

        title = await ctx.tr("config.antibot.list_title")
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

    @antibot.group(
        name="whitelist",
        aliases=["wl", "allow"],
        description="Allow specific bots to talk in antibot channels.",
        brief="@SomeBot",
        invoke_without_command=True,
    )
    @FakePerms("manage_channels")
    async def antibot_whitelist(
        self,
        ctx: Context,
        bot: discord.Member = None,
    ) -> None:
        if bot is not None:
            await ctx.invoke(self.antibot_whitelist_add, bot=bot)
        else:
            await ctx.invoke(self.antibot_whitelist_list)

    @antibot_whitelist.command(
        name="add",
        aliases=["allow"],
        description="Whitelist a bot so it can talk in antibot channels.",
        brief="@SomeBot",
    )
    @FakePerms("manage_channels")
    async def antibot_whitelist_add(
        self,
        ctx: Context,
        bot: discord.Member,
    ) -> None:
        await self._antibot_ensure_loaded()
        if not bot.bot:
            return await ctx.warn(await ctx.tr("config.antibot.not_a_bot", member=bot.mention))

        existing = self._antibot_whitelist.setdefault(ctx.guild.id, set())
        if bot.id in existing:
            return await ctx.warn(
                await ctx.tr("config.antibot.already_whitelisted", member=bot.mention)
            )

        await self.bot.db.execute(
            "INSERT INTO public.antibot_whitelist (guild_id, bot_id) VALUES ($1, $2) ON CONFLICT DO NOTHING",
            ctx.guild.id,
            bot.id,
        )
        existing.add(bot.id)

        for channel_id in self._antibot_channels:
            channel = ctx.guild.get_channel(channel_id)
            if channel is not None:
                self._antibot_queue.put_nowait(("unlock", channel, bot))

        await ctx.approve(await ctx.tr("config.antibot.whitelisted", member=bot.mention))

    @antibot_whitelist.command(
        name="remove",
        aliases=["delete", "del"],
        description="Remove a bot from the antibot whitelist.",
        brief="@SomeBot",
    )
    @FakePerms("manage_channels")
    async def antibot_whitelist_remove(
        self,
        ctx: Context,
        bot: discord.Member,
    ) -> None:
        await self._antibot_ensure_loaded()
        existing = self._antibot_whitelist.get(ctx.guild.id, set())
        if bot.id not in existing:
            return await ctx.warn(
                await ctx.tr("config.antibot.not_whitelisted", member=bot.mention)
            )

        await self.bot.db.execute(
            "DELETE FROM public.antibot_whitelist WHERE guild_id = $1 AND bot_id = $2",
            ctx.guild.id,
            bot.id,
        )
        existing.discard(bot.id)

        for channel_id in self._antibot_channels:
            channel = ctx.guild.get_channel(channel_id)
            if channel is not None:
                self._antibot_queue.put_nowait(("lock", channel, bot))

        await ctx.approve(await ctx.tr("config.antibot.unwhitelisted", member=bot.mention))

    @antibot_whitelist.command(
        name="list",
        aliases=["show"],
        description="List whitelisted bots.",
        brief="",
    )
    async def antibot_whitelist_list(
        self,
        ctx: Context,
    ) -> None:
        await self._antibot_ensure_loaded()
        bot_ids = self._antibot_whitelist.get(ctx.guild.id, set())
        if not bot_ids:
            return await ctx.error(await ctx.tr("config.antibot.whitelist_empty"))

        entries = [f"<@{bid}> (`{bid}`)" for bid in bot_ids]
        title = await ctx.tr("config.antibot.whitelist_title")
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
