# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

from cogs.setup.modules._header import *


class AutoroleMixin(MixinMeta):
    @hybrid_group(
        name="autorole",
        description="set up automatic role assign on member join.",
        invoke_without_command=True,
    )
    async def autorole(
        self,
        ctx: Context,
    ):
        await ctx.send_help(ctx.command)

    async def _autorole_addable(
        self,
        ctx: Context,
        role: discord.Role,
    ) -> bool:
        if role.is_default():
            await ctx.warn("You can't use `@everyone` as an autorole.")
            return False
        if role.permissions.administrator:
            await ctx.warn(
                f"{role.mention} has the **Administrator** permission, so it can't be set as an autorole."
            )
            return False
        if ctx.author.id != ctx.guild.owner_id and role >= ctx.author.top_role:
            await ctx.warn(
                f"{role.mention} is higher than or equal to your top role, so you can't set it."
            )
            return False
        return True

    @autorole.group(
        name="all",
        description="set up automatic role assign for all members.",
        invoke_without_command=True,
    )
    @FakePerms("manage_guild")
    async def autorole_all(
        self,
        ctx: Context,
    ):
        await ctx.send_help(ctx.command)

    @autorole_all.command(
        name="add",
        description="add an autorole for all members, assigned on join.",
        brief="@Member",
    )
    @FakePerms("manage_guild")
    async def autorole_all_add(
        self,
        ctx: Context,
        role: discord.Role,
    ):
        if not await self._autorole_addable(ctx, role):
            return
        await self.bot.db.execute(
            """INSERT INTO public.autorole (guild_id, role_id, type)
               VALUES ($1, $2, 'all') ON CONFLICT DO NOTHING""",
            ctx.guild.id,
            role.id,
        )
        await ctx.approve(await ctx.tr("config.autorole.all_added", role=role.mention))

    @autorole_all.command(
        name="remove",
        description="remove an autorole for all members.",
        brief="@Member",
    )
    @FakePerms("manage_guild")
    async def autorole_all_remove(
        self,
        ctx: Context,
        role: discord.Role,
    ):
        result = await self.bot.db.execute(
            "DELETE FROM public.autorole WHERE guild_id = $1 AND role_id = $2 AND type = 'all'",
            ctx.guild.id,
            role.id,
        )
        if result == "DELETE 0":
            return await ctx.error(await ctx.tr("config.autorole.all_not_set", role=role.mention))
        await ctx.approve(await ctx.tr("config.autorole.all_removed", role=role.mention))

    @autorole_all.command(
        name="clear",
        description="clear every autorole for all members in this guild.",
    )
    @FakePerms("manage_guild")
    async def autorole_all_clear(
        self,
        ctx: Context,
    ):
        await self.bot.db.execute(
            "DELETE FROM public.autorole WHERE guild_id = $1 AND type = 'all'",
            ctx.guild.id,
        )
        await ctx.approve(await ctx.tr("config.autorole.all_cleared"))

    @autorole_all.command(
        name="list",
        description="view a list of every autorole for all members.",
    )
    @FakePerms("manage_guild")
    async def autorole_all_list(
        self,
        ctx: Context,
    ):
        rows = await self.bot.db.fetch(
            "SELECT role_id FROM public.autorole WHERE guild_id = $1 AND type = 'all'",
            ctx.guild.id,
        )
        if not rows:
            return await ctx.error(await ctx.tr("config.autorole.all_list_empty"))

        entries = [f"<@&{r['role_id']}>" for r in rows]
        title = await ctx.tr("config.autorole.all_list_title")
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

    @autorole.group(
        name="bots",
        description="set up automatic role assign for bots.",
        invoke_without_command=True,
    )
    async def autorole_bots(
        self,
        ctx: Context,
    ):
        await ctx.send_help(ctx.command)

    @autorole_bots.command(
        name="add",
        description="add an autorole for bots, assigned on join.",
        brief="@Bots",
    )
    @FakePerms("manage_guild")
    async def autorole_bots_add(
        self,
        ctx: Context,
        role: discord.Role,
    ):
        if not await self._autorole_addable(ctx, role):
            return
        await self.bot.db.execute(
            """INSERT INTO public.autorole (guild_id, role_id, type)
               VALUES ($1, $2, 'bots') ON CONFLICT DO NOTHING""",
            ctx.guild.id,
            role.id,
        )
        await ctx.approve(await ctx.tr("config.autorole.bots_added", role=role.mention))

    @autorole_bots.command(
        name="remove",
        description="remove an autorole for bots.",
        brief="@Bots",
    )
    @FakePerms("manage_guild")
    async def autorole_bots_remove(
        self,
        ctx: Context,
        role: discord.Role,
    ):
        result = await self.bot.db.execute(
            "DELETE FROM public.autorole WHERE guild_id = $1 AND role_id = $2 AND type = 'bots'",
            ctx.guild.id,
            role.id,
        )
        if result == "DELETE 0":
            return await ctx.error(await ctx.tr("config.autorole.bots_not_set", role=role.mention))
        await ctx.approve(await ctx.tr("config.autorole.bots_removed", role=role.mention))

    @autorole_bots.command(
        name="clear",
        description="clear every autorole for bots in this guild.",
    )
    @FakePerms("manage_guild")
    async def autorole_bots_clear(
        self,
        ctx: Context,
    ):
        await self.bot.db.execute(
            "DELETE FROM public.autorole WHERE guild_id = $1 AND type = 'bots'",
            ctx.guild.id,
        )
        await ctx.approve(await ctx.tr("config.autorole.bots_cleared"))

    @autorole_bots.command(
        name="list",
        description="view a list of every autorole for bots.",
    )
    @FakePerms("manage_guild")
    async def autorole_bots_list(
        self,
        ctx: Context,
    ):
        rows = await self.bot.db.fetch(
            "SELECT role_id FROM public.autorole WHERE guild_id = $1 AND type = 'bots'",
            ctx.guild.id,
        )
        if not rows:
            return await ctx.error(await ctx.tr("config.autorole.bots_list_empty"))

        entries = [f"<@&{r['role_id']}>" for r in rows]
        title = await ctx.tr("config.autorole.bots_list_title")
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

    @autorole.group(
        name="humans",
        description="set up automatic role assign for humans.",
        invoke_without_command=True,
    )
    async def autorole_humans(
        self,
        ctx: Context,
    ):
        await ctx.send_help(ctx.command)

    @autorole_humans.command(
        name="add",
        description="add an autorole for humans, assigned on join.",
        brief="@Members",
    )
    @FakePerms("manage_guild")
    async def autorole_humans_add(
        self,
        ctx: Context,
        role: discord.Role,
    ):
        if not await self._autorole_addable(ctx, role):
            return
        await self.bot.db.execute(
            """INSERT INTO public.autorole (guild_id, role_id, type)
               VALUES ($1, $2, 'humans') ON CONFLICT DO NOTHING""",
            ctx.guild.id,
            role.id,
        )
        await ctx.approve(await ctx.tr("config.autorole.humans_added", role=role.mention))

    @autorole_humans.command(
        name="remove",
        description="remove an autorole for humans.",
        brief="@Members",
    )
    @FakePerms("manage_guild")
    async def autorole_humans_remove(
        self,
        ctx: Context,
        role: discord.Role,
    ):
        result = await self.bot.db.execute(
            "DELETE FROM public.autorole WHERE guild_id = $1 AND role_id = $2 AND type = 'humans'",
            ctx.guild.id,
            role.id,
        )
        if result == "DELETE 0":
            return await ctx.error(
                await ctx.tr("config.autorole.humans_not_set", role=role.mention)
            )
        await ctx.approve(await ctx.tr("config.autorole.humans_removed", role=role.mention))

    @autorole_humans.command(
        name="clear",
        description="clear every autorole for humans in this guild.",
    )
    @FakePerms("manage_guild")
    async def autorole_humans_clear(
        self,
        ctx: Context,
    ):
        await self.bot.db.execute(
            "DELETE FROM public.autorole WHERE guild_id = $1 AND type = 'humans'",
            ctx.guild.id,
        )
        await ctx.approve(await ctx.tr("config.autorole.humans_cleared"))

    @autorole_humans.command(
        name="list",
        description="view a list of every autorole for humans.",
    )
    @FakePerms("manage_guild")
    async def autorole_humans_list(
        self,
        ctx: Context,
    ):
        rows = await self.bot.db.fetch(
            "SELECT role_id FROM public.autorole WHERE guild_id = $1 AND type = 'humans'",
            ctx.guild.id,
        )
        if not rows:
            return await ctx.error(await ctx.tr("config.autorole.humans_list_empty"))

        entries = [f"<@&{r['role_id']}>" for r in rows]
        title = await ctx.tr("config.autorole.humans_list_title")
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
