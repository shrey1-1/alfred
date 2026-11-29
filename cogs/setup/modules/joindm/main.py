# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

from cogs.setup.modules._header import *


class JoinDMMixin(MixinMeta):
    @group(
        name="joindm",
        description="Send a DM to members when they join the server.",
        aliases=["welcomedm"],
        invoke_without_command=True,
    )
    async def joindm(
        self,
        ctx: Context,
    ) -> None:
        await ctx.send_help(ctx.command)

    @joindm.command(
        name="enable",
        description="Enable join DMs for this server.",
    )
    @FakePerms("administrator")
    async def joindm_enable(
        self,
        ctx: Context,
    ) -> None:
        await ctx.bot.db.execute(
            """INSERT INTO public.joindm_settings (guild_id, is_enabled)
            VALUES ($1, TRUE) ON CONFLICT (guild_id)
            DO UPDATE SET is_enabled = TRUE, updated_at = NOW()""",
            ctx.guild.id,
        )
        await ctx.approve(await ctx.tr("config.joindm.enabled"))

    @joindm.command(
        name="disable",
        description="Disable join DMs for this server.",
    )
    @FakePerms("administrator")
    async def joindm_disable(
        self,
        ctx: Context,
    ) -> None:
        await ctx.bot.db.execute(
            """INSERT INTO public.joindm_settings (guild_id, is_enabled)
            VALUES ($1, FALSE) ON CONFLICT (guild_id)
            DO UPDATE SET is_enabled = FALSE, updated_at = NOW()""",
            ctx.guild.id,
        )
        await ctx.approve(await ctx.tr("config.joindm.disabled"))

    @joindm.group(
        name="message",
        description="Manage the join DM message.",
        invoke_without_command=True,
        brief="{embed}$v{content: Welcome to {server.name}, {user.mention}!}",
    )
    @FakePerms("administrator")
    async def joindm_message(
        self,
        ctx: Context,
        *,
        code: str,
    ) -> None:
        try:
            from bot.slug.parser.TagScript.converters.converter import EmbedConverter

            response = await EmbedConverter().convert(ctx, code)
            if response.view:
                for child in response.view.children:
                    if not (
                        isinstance(child, discord.ui.Button)
                        and child.style == discord.ButtonStyle.link
                    ):
                        return await ctx.error(await ctx.tr("config.joindm.link_buttons_only"))
            await ctx.bot.db.execute(
                """INSERT INTO public.joindm_settings (guild_id, embed_code, is_enabled)
                VALUES ($1, $2, TRUE) ON CONFLICT (guild_id)
                DO UPDATE SET embed_code = EXCLUDED.embed_code, is_enabled = TRUE, updated_at = NOW()""",
                ctx.guild.id,
                code,
            )
            await ctx.approve(await ctx.tr("config.joindm.message_updated"))
        except Exception as e:
            await ctx.error(await ctx.tr("config.joindm.invalid_embed", error=e))

    @joindm_message.command(
        name="view",
        description="Preview the join DM message.",
    )
    @FakePerms("administrator")
    async def joindm_message_view(
        self,
        ctx: Context,
    ) -> None:
        row = await ctx.bot.db.fetchrow(
            "SELECT embed_code FROM public.joindm_settings WHERE guild_id = $1",
            ctx.guild.id,
        )
        if not row or not row["embed_code"]:
            return await ctx.neutral(await ctx.tr("config.joindm.no_message"))
        try:

            class _Ctx:
                def __init__(s, m):
                    s.author = m
                    s.guild = m.guild
                    s.channel = None
                    s.bot = m.guild.me._state._get_client()

            script = ActionExecutor._replace_placeholders(row["embed_code"], _Ctx(ctx.author))
            response = EmbedParser().parse(script)
            view = response.layout_view or response.view
            content = None if (response.layout_view and not response.embeds) else response.content
            if response.embeds:
                await ctx.send(content=content, embeds=response.embeds, view=view)
            elif content or view:
                await ctx.send(content, view=view)
        except Exception as e:
            await ctx.error(await ctx.tr("config.joindm.preview_failed", error=e))

    @joindm_message.command(
        name="clear",
        description="Clear the join DM message.",
    )
    @FakePerms("administrator")
    async def joindm_message_clear(
        self,
        ctx: Context,
    ) -> None:
        updated = await ctx.bot.db.fetchval(
            "UPDATE public.joindm_settings SET embed_code = NULL, updated_at = NOW() WHERE guild_id = $1 RETURNING guild_id",
            ctx.guild.id,
        )
        if not updated:
            return await ctx.neutral(await ctx.tr("config.joindm.no_settings"))
        await ctx.approve(await ctx.tr("config.joindm.message_cleared"))
