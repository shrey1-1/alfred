# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

from cogs.setup.modules._header import *
from cogs.setup.modules.application._base import (
    BaseApplicationMixin,
    FORMS_LIMIT,
    RESUBMIT_MODES,
    resolve_field_type,
    load_config,
)


class ApplicationCommandsMixin(BaseApplicationMixin):
    @group(
        name="application",
        aliases=["app", "apps", "applications"],
        description="Set up member application forms.",
        invoke_without_command=True,
    )
    @FakePerms("manage_guild")
    async def application(self, ctx: Context) -> None:
        await ctx.send_help(ctx.command)

    @application.command(
        name="create",
        description="Create a new application form.",
        brief="staff",
    )
    @FakePerms("manage_guild")
    async def application_create(self, ctx: Context, *, name: str) -> None:
        name = name.strip().replace(" ", "_")[:80]
        if not name:
            return await ctx.warn(await ctx.tr("config.application.create.invalid_name"))
        if await self._app_form(ctx.guild.id, name):
            return await ctx.warn(await ctx.tr("config.application.create.exists", name=name))
        count = await self.bot.db.fetchval(
            "SELECT COUNT(*) FROM applications.forms WHERE guild_id = $1", ctx.guild.id
        )
        if count >= FORMS_LIMIT:
            return await ctx.warn(
                await ctx.tr("config.application.create.limit", limit=FORMS_LIMIT)
            )
        await self.bot.db.execute(
            "INSERT INTO applications.forms (guild_id, name, title) VALUES ($1, $2, $3)",
            ctx.guild.id,
            name,
            name,
        )
        await ctx.approve(await ctx.tr("config.application.create.success", name=name))

    @application.command(
        name="delete",
        aliases=["remove"],
        description="Delete an application form.",
        brief="staff",
    )
    @FakePerms("manage_guild")
    async def application_delete(self, ctx: Context, *, name: str) -> None:
        form = await self._app_form(ctx.guild.id, name)
        if not form:
            return await ctx.warn(await ctx.tr("config.application.not_found", name=name))
        await self.bot.db.execute(
            "DELETE FROM applications.forms WHERE id = $1",
            form["id"],
        )
        await ctx.approve(await ctx.tr("config.application.delete.success", name=form["name"]))

    @application.command(
        name="list",
        description="List all application forms.",
    )
    @FakePerms("manage_guild")
    async def application_list(self, ctx: Context) -> None:
        forms = await self._app_forms(ctx.guild.id)
        if not forms:
            return await ctx.warn(await ctx.tr("config.application.list.empty"))
        lines = []
        for form in forms:
            status = "" if form["enabled"] else await ctx.tr("config.application.list.disabled_tag")
            channel = (
                ctx.guild.get_channel(form["review_channel_id"])
                if form["review_channel_id"]
                else None
            )
            role = ctx.guild.get_role(form["role_id"]) if form["role_id"] else None
            lines.append(
                await ctx.tr(
                    "config.application.list.entry",
                    name=form["name"],
                    status=status,
                    channel=channel.mention if channel else "—",
                    role=role.mention if role else "—",
                    mode=form["resubmit_mode"],
                )
            )
        embed = discord.Embed(
            title=await ctx.tr("config.application.list.title"),
            description="\n".join(lines),
            color=COLORS.NEUTRAL,
        )
        await ctx.send(embed=embed)
