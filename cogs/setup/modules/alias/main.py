# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

from cogs.setup.modules._header import *


class AliasMixin(MixinMeta):
    @group(
        name="alias",
        description="Manage command aliases.",
        invoke_without_command=True,
    )
    async def alias(
        self,
        ctx: Context,
    ) -> None:
        await ctx.send_help(ctx.command)

    @alias.command(
        name="add",
        brief="deport ban",
        description="Create a shortcut that invokes another command.",
    )
    @FakePerms("manage_guild")
    async def alias_add(
        self,
        ctx: Context,
        shortcut: str,
        *,
        command: str,
    ) -> None:
        shortcut = shortcut.lower()
        if await self.bot.db.fetchval(
            "SELECT 1 FROM public.aliases WHERE guild_id = $1 AND alias = $2",
            ctx.guild.id,
            shortcut,
        ):
            return await ctx.warn(await ctx.tr("config.alias.exists", shortcut=shortcut))
        from bot.slug.compat import enforce_limit

        err = await enforce_limit(
            self.bot,
            ctx,
            "alias",
            "SELECT COUNT(*) FROM public.aliases WHERE guild_id = $1",
            ctx.guild.id,
        )
        if err:
            return await ctx.error(err)
        await self.bot.db.execute(
            "INSERT INTO public.aliases (guild_id, alias, command) VALUES ($1, $2, $3)",
            ctx.guild.id,
            shortcut,
            command,
        )
        await ctx.approve(await ctx.tr("config.alias.added", shortcut=shortcut, command=command))

    @alias.command(
        name="remove",
        brief="deport",
        description="Delete an existing alias.",
    )
    @FakePerms("manage_guild")
    async def alias_remove(
        self,
        ctx: Context,
        *,
        shortcut: str,
    ) -> None:
        shortcut = shortcut.lower()
        result = await self.bot.db.execute(
            "DELETE FROM public.aliases WHERE guild_id = $1 AND alias = $2",
            ctx.guild.id,
            shortcut,
        )
        if result == "DELETE 0":
            return await ctx.warn(await ctx.tr("config.alias.not_found", shortcut=shortcut))
        await ctx.approve(await ctx.tr("config.alias.removed", shortcut=shortcut))

    @alias.command(
        name="view",
        brief="deport",
        description="See what command a shortcut invokes.",
    )
    @FakePerms("manage_guild")
    async def alias_view(
        self,
        ctx: Context,
        *,
        shortcut: str,
    ) -> None:
        shortcut = shortcut.lower()
        row = await self.bot.db.fetchrow(
            "SELECT command FROM public.aliases WHERE guild_id = $1 AND alias = $2",
            ctx.guild.id,
            shortcut,
        )
        if not row:
            return await ctx.warn(await ctx.tr("config.alias.not_found", shortcut=shortcut))
        await ctx.neutral(
            await ctx.tr("config.alias.view", shortcut=shortcut, command=row["command"])
        )

    @alias.command(
        name="list",
        description="List all command aliases in this server.",
    )
    @FakePerms("manage_guild")
    async def alias_list(
        self,
        ctx: Context,
    ) -> None:
        rows = await self.bot.db.fetch(
            "SELECT alias, command FROM public.aliases WHERE guild_id = $1 ORDER BY alias",
            ctx.guild.id,
        )
        if not rows:
            return await ctx.neutral(await ctx.tr("config.alias.list_empty"))
        lines = [f"`{i + 1}` **{row['alias']}** → `{row['command']}`" for i, row in enumerate(rows)]
        title = await ctx.tr("config.alias.list_title")
        embeds = []
        for chunk in discord.utils.as_chunks(lines, 10):
            embeds.append(
                discord.Embed(
                    title=title,
                    description="\n".join(chunk),
                    color=COLORS.NEUTRAL,
                )
            )
        await Paginator(ctx, entries=embeds).start()

    @alias.command(
        name="reset",
        description="Remove all command aliases from this server.",
    )
    @FakePerms("manage_guild")
    async def alias_reset(
        self,
        ctx: Context,
    ) -> None:
        count = (
            await self.bot.db.fetchval(
                "SELECT COUNT(*) FROM public.aliases WHERE guild_id = $1", ctx.guild.id
            )
            or 0
        )
        if not count:
            return await ctx.warn(await ctx.tr("config.alias.reset_empty"))
        await self.bot.db.execute("DELETE FROM public.aliases WHERE guild_id = $1", ctx.guild.id)
        await ctx.approve(await ctx.tr("config.alias.reset_success", count=count))
