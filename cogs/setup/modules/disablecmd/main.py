# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

from cogs.setup.modules._header import *


class DisableCmdMixin(MixinMeta):
    @group(
        name="disable",
        description="Manage disabled commands and modules in this server.",
        invoke_without_command=True,
    )
    @FakePerms("administrator")
    async def disable(self, ctx: Context) -> None:
        await ctx.send_help(ctx.command)

    @disable.group(
        name="commands",
        description="Manage disabled commands in this server.",
        aliases=["command", "cmd"],
        invoke_without_command=True,
    )
    @FakePerms("administrator")
    async def disable_commands(self, ctx: Context) -> None:
        rows = await ctx.bot.db.fetch(
            "SELECT command_name FROM public.guild_disabled_commands WHERE guild_id = $1 ORDER BY command_name",
            ctx.guild.id,
        )
        if not rows:
            return await ctx.neutral(await ctx.tr("config.disablecmd.list_empty"))
        entries = [f"`{r['command_name']}`" for r in rows]
        title = await ctx.tr("config.disablecmd.list_title")
        embeds = []
        for chunk in discord.utils.as_chunks(entries, 15):
            embed = discord.Embed(
                title=title,
                description="\n".join(chunk),
                color=ctx.color,
            )
            embeds.append(embed)
        paginator = Paginator(ctx, entries=embeds, per_page=1, counter=False)
        await paginator.start()

    @disable_commands.command(
        name="add",
        description="Disable a command in this server.",
        aliases=["create"],
    )
    @FakePerms("administrator")
    async def disable_commands_add(
        self,
        ctx: Context,
        *,
        command: str,
    ) -> None:
        cmd = ctx.bot.get_command(command)
        if not cmd:
            return await ctx.error(await ctx.tr("config.disablecmd.not_found", command=command))
        await ctx.bot.db.execute(
            "INSERT INTO public.guild_disabled_commands (guild_id, command_name, disabled_by) VALUES ($1, $2, $3) ON CONFLICT DO NOTHING",
            ctx.guild.id,
            cmd.qualified_name,
            ctx.author.id,
        )
        try:
            await ctx.bot.redis.delete(f"guild_disabled_cmd:{ctx.guild.id}:{cmd.qualified_name}")
        except Exception:
            pass
        await ctx.approve(await ctx.tr("config.disablecmd.disabled", command=cmd.qualified_name))

    @disable_commands.command(
        name="remove",
        description="Re-enable a previously disabled command.",
        aliases=["delete", "enable"],
    )
    @FakePerms("administrator")
    async def disable_commands_remove(
        self,
        ctx: Context,
        *,
        command: str,
    ) -> None:
        cmd = ctx.bot.get_command(command)
        name = cmd.qualified_name if cmd else command
        result = await ctx.bot.db.execute(
            "DELETE FROM public.guild_disabled_commands WHERE guild_id = $1 AND command_name = $2",
            ctx.guild.id,
            name,
        )
        if result == "DELETE 0":
            return await ctx.error(await ctx.tr("config.disablecmd.not_disabled", command=name))
        try:
            await ctx.bot.redis.delete(f"guild_disabled_cmd:{ctx.guild.id}:{name}")
        except Exception:
            pass
        await ctx.approve(await ctx.tr("config.disablecmd.enabled", command=name))

    @disable.group(
        name="modules",
        description="Manage disabled modules in this server.",
        aliases=["module", "cog"],
        invoke_without_command=True,
    )
    @FakePerms("administrator")
    async def disable_modules(self, ctx: Context) -> None:
        rows = await ctx.bot.db.fetch(
            "SELECT module_name FROM public.disabled_modules WHERE guild_id = $1 ORDER BY module_name",
            ctx.guild.id,
        )
        if not rows:
            return await ctx.neutral(await ctx.tr("config.disablecmd.modules_list_empty"))
        entries = [f"`{r['module_name']}`" for r in rows]
        title = await ctx.tr("config.disablecmd.modules_list_title")
        embeds = []
        for chunk in discord.utils.as_chunks(entries, 15):
            embed = discord.Embed(
                title=title,
                description="\n".join(chunk),
                color=ctx.color,
            )
            embeds.append(embed)
        paginator = Paginator(ctx, entries=embeds, per_page=1, counter=False)
        await paginator.start()

    @disable_modules.command(
        name="add",
        description="Disable an entire module in this server.",
        aliases=["create"],
    )
    @FakePerms("administrator")
    async def disable_modules_add(
        self,
        ctx: Context,
        *,
        module: str,
    ) -> None:
        cog = ctx.bot.get_cog(module)
        if not cog:
            return await ctx.error(
                await ctx.tr("config.disablecmd.module_not_found", module=module)
            )
        await ctx.bot.db.execute(
            "INSERT INTO public.disabled_modules (guild_id, module_name) VALUES ($1, $2) ON CONFLICT DO NOTHING",
            ctx.guild.id,
            cog.qualified_name,
        )
        await ctx.approve(
            await ctx.tr("config.disablecmd.module_disabled", module=cog.qualified_name)
        )

    @disable_modules.command(
        name="remove",
        description="Re-enable a previously disabled module.",
        aliases=["delete", "enable"],
    )
    @FakePerms("administrator")
    async def disable_modules_remove(
        self,
        ctx: Context,
        *,
        module: str,
    ) -> None:
        cog = ctx.bot.get_cog(module)
        name = cog.qualified_name if cog else module
        result = await ctx.bot.db.execute(
            "DELETE FROM public.disabled_modules WHERE guild_id = $1 AND module_name = $2",
            ctx.guild.id,
            name,
        )
        if result == "DELETE 0":
            return await ctx.error(
                await ctx.tr("config.disablecmd.module_not_disabled", module=name)
            )
        await ctx.approve(await ctx.tr("config.disablecmd.module_enabled", module=name))
