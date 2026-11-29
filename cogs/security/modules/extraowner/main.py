# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

from cogs.security.modules._header import *
from bot.slug.compat import CompositeMetaClass, MixinMeta


class ExtraOwnerMixin(MixinMeta):
    @group(
        name="extraowner",
        aliases=["eo"],
        description="Manage the extra owner for this server.",
        brief="",
        invoke_without_command=True,
    )
    async def extraowner(
        self,
        ctx: Context,
    ) -> None:
        await ctx.send_help(ctx.command)

    @extraowner.command(
        name="set",
        description="Set a member as the extra owner of this server.",
        brief="member",
    )
    async def extraowner_set(
        self,
        ctx: Context,
        member: discord.Member,
    ) -> None:
        if ctx.author.id != ctx.guild.owner_id:
            return await ctx.warn("Only the guild owner can manage the extra owner.")

        if member.bot:
            return await ctx.warn("You cannot set a bot as the extra owner.")

        if member.id == ctx.guild.owner_id:
            return await ctx.warn("The guild owner is already the owner of this server.")

        await self.bot.db.execute(
            """
            INSERT INTO public.extra_owners (guild_id, user_id)
            VALUES ($1, $2)
            ON CONFLICT (guild_id) DO UPDATE SET user_id = EXCLUDED.user_id
            """,
            ctx.guild.id,
            member.id,
        )
        await ctx.approve(f"{member.mention} has been set as the extra owner of this server.")

    @extraowner.command(
        name="remove",
        description="Remove the extra owner from this server.",
        brief="",
    )
    async def extraowner_remove(
        self,
        ctx: Context,
    ) -> None:
        if ctx.author.id != ctx.guild.owner_id:
            return await ctx.warn("Only the guild owner can manage the extra owner.")

        existing = await self.bot.db.fetchval(
            "SELECT user_id FROM public.extra_owners WHERE guild_id = $1",
            ctx.guild.id,
        )
        if not existing:
            return await ctx.warn("There is no extra owner set for this server.")

        await self.bot.db.execute(
            "DELETE FROM public.extra_owners WHERE guild_id = $1",
            ctx.guild.id,
        )
        await ctx.approve("The extra owner has been removed.")

    @extraowner.command(
        name="info",
        description="Show the current extra owner of this server.",
        brief="",
    )
    async def extraowner_info(
        self,
        ctx: Context,
    ) -> None:
        user_id = await self.bot.db.fetchval(
            "SELECT user_id FROM public.extra_owners WHERE guild_id = $1",
            ctx.guild.id,
        )

        embed = Embed(color=COLORS.NEUTRAL)
        embed.set_author(name="Extra Owner", icon_url=ctx.guild.icon)

        if user_id:
            embed.description = f"Extra Owner: <@{user_id}> (`{user_id}`)"
        else:
            embed.description = "Extra Owner: None set"

        await ctx.send(embed=embed)
