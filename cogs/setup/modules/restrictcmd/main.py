# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

from typing import Optional, Union

from cogs.setup.modules._header import *


class RestrictCmdMixin(MixinMeta):
    @group(
        name="restrictcommand",
        description="Only allows people with a certain role to use a command.",
        brief="ban @Ban",
        aliases=["restrictcmd"],
        invoke_without_command=True,
    )
    @FakePerms("manage_guild")
    async def restrictcommand(
        self,
        ctx: Context,
        command: str,
        *,
        role: discord.Role,
    ) -> None:
        cmd = ctx.bot.get_command(command)
        if not cmd:
            return await ctx.error(await ctx.tr("config.restrictcmd.not_found", command=command))
        await ctx.bot.db.execute(
            "INSERT INTO public.restricted_commands (guild_id, command_name, role_id) VALUES ($1, $2, $3) ON CONFLICT DO NOTHING",
            ctx.guild.id,
            cmd.qualified_name,
            role.id,
        )
        try:
            await ctx.bot.redis.delete(f"guild_restricted_cmd:{ctx.guild.id}:{cmd.qualified_name}")
        except Exception:
            pass
        await ctx.approve(
            await ctx.tr("config.restrictcmd.added", command=cmd.qualified_name, role=role.mention)
        )

    @restrictcommand.command(
        name="add",
        description="Allows the specified role exclusive permission to use a command.",
        brief="ban @Ban",
        aliases=["create"],
    )
    @FakePerms("manage_guild")
    async def restrictcommand_add(
        self,
        ctx: Context,
        command: str,
        *,
        role: discord.Role,
    ) -> None:
        cmd = ctx.bot.get_command(command)
        if not cmd:
            return await ctx.error(await ctx.tr("config.restrictcmd.not_found", command=command))
        await ctx.bot.db.execute(
            "INSERT INTO public.restricted_commands (guild_id, command_name, role_id) VALUES ($1, $2, $3) ON CONFLICT DO NOTHING",
            ctx.guild.id,
            cmd.qualified_name,
            role.id,
        )
        try:
            await ctx.bot.redis.delete(f"guild_restricted_cmd:{ctx.guild.id}:{cmd.qualified_name}")
        except Exception:
            pass
        await ctx.approve(
            await ctx.tr("config.restrictcmd.added", command=cmd.qualified_name, role=role.mention)
        )

    @restrictcommand.command(
        name="remove",
        description="Removes the specified role's exclusive permission to use a command.",
        brief="ban @Ban",
        aliases=["delete"],
    )
    @FakePerms("manage_guild")
    async def restrictcommand_remove(
        self,
        ctx: Context,
        command: str,
        *,
        role: discord.Role,
    ) -> None:
        cmd = ctx.bot.get_command(command)
        name = cmd.qualified_name if cmd else command
        result = await ctx.bot.db.execute(
            "DELETE FROM public.restricted_commands WHERE guild_id = $1 AND command_name = $2 AND role_id = $3",
            ctx.guild.id,
            name,
            role.id,
        )
        if result == "DELETE 0":
            return await ctx.error(
                await ctx.tr("config.restrictcmd.not_restricted", command=name, role=role.mention)
            )
        try:
            await ctx.bot.redis.delete(f"guild_restricted_cmd:{ctx.guild.id}:{name}")
        except Exception:
            pass
        await ctx.approve(
            await ctx.tr("config.restrictcmd.removed", command=name, role=role.mention)
        )

    @restrictcommand.command(
        name="reset",
        description="Removes every restricted command in this server.",
    )
    @FakePerms("manage_guild")
    async def restrictcommand_reset(
        self,
        ctx: Context,
    ) -> None:
        rows = await ctx.bot.db.fetch(
            "SELECT DISTINCT command_name FROM public.restricted_commands WHERE guild_id = $1",
            ctx.guild.id,
        )
        await ctx.bot.db.execute(
            "DELETE FROM public.restricted_commands WHERE guild_id = $1",
            ctx.guild.id,
        )
        try:
            for row in rows:
                await ctx.bot.redis.delete(
                    f"guild_restricted_cmd:{ctx.guild.id}:{row['command_name']}"
                )
        except Exception:
            pass
        await ctx.approve(await ctx.tr("config.restrictcmd.reset"))

    @restrictcommand.command(
        name="list", description="View a list of every restricted command.", brief="ban"
    )
    @FakePerms("manage_guild")
    async def restrictcommand_list(
        self,
        ctx: Context,
        *,
        option: Optional[str] = None,
    ) -> None:
        if option:
            cmd = ctx.bot.get_command(option)
            if cmd:
                rows = await ctx.bot.db.fetch(
                    "SELECT role_id FROM public.restricted_commands WHERE guild_id = $1 AND command_name = $2",
                    ctx.guild.id,
                    cmd.qualified_name,
                )
                if not rows:
                    return await ctx.neutral(
                        await ctx.tr(
                            "config.restrictcmd.command_list_empty", command=cmd.qualified_name
                        )
                    )
                entries = []
                for r in rows:
                    role = ctx.guild.get_role(r["role_id"])
                    entries.append(role.mention if role else f"`{r['role_id']}`")
                title = await ctx.tr(
                    "config.restrictcmd.command_list_title", command=cmd.qualified_name
                )
            else:
                converter = discord.utils.find(
                    lambda r: r.name.lower() == option.lower() or str(r.id) == option,
                    ctx.guild.roles,
                )
                role_obj = converter
                if not role_obj:
                    try:
                        role_obj = await commands.RoleConverter().convert(ctx, option)
                    except Exception:
                        role_obj = None
                if not role_obj:
                    return await ctx.error(
                        await ctx.tr("config.restrictcmd.invalid_filter", value=option)
                    )
                rows = await ctx.bot.db.fetch(
                    "SELECT command_name FROM public.restricted_commands WHERE guild_id = $1 AND role_id = $2",
                    ctx.guild.id,
                    role_obj.id,
                )
                if not rows:
                    return await ctx.neutral(
                        await ctx.tr("config.restrictcmd.role_list_empty", role=role_obj.mention)
                    )
                entries = [f"`{r['command_name']}`" for r in rows]
                title = await ctx.tr("config.restrictcmd.role_list_title", role=role_obj.name)
        else:
            rows = await ctx.bot.db.fetch(
                "SELECT command_name, role_id FROM public.restricted_commands WHERE guild_id = $1 ORDER BY command_name",
                ctx.guild.id,
            )
            if not rows:
                return await ctx.neutral(await ctx.tr("config.restrictcmd.list_empty"))
            seen: dict[str, list[str]] = {}
            for r in rows:
                role = ctx.guild.get_role(r["role_id"])
                role_str = role.mention if role else f"`{r['role_id']}`"
                seen.setdefault(r["command_name"], []).append(role_str)
            entries = [f"`{cmd}` — {', '.join(roles)}" for cmd, roles in seen.items()]
            title = await ctx.tr("config.restrictcmd.list_title")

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
