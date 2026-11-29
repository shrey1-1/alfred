# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

from cogs.setup.modules._header import *
from cogs.setup.listeners.goodbye import invalidate_goodbye_cache


class GoodbyeMixin(MixinMeta):
    @hybrid_group(
        name="goodbye",
        description="Configure goodbye messages for leaving members.",
        aliases=["leave", "bye"],
    )
    async def goodbye(
        self,
        ctx: Context,
    ) -> None:
        await ctx.send_help(ctx.command)

    @goodbye.command(
        name="set",
        description="Set the goodbye channel.",
        brief="#goodbye",
    )
    @FakePerms("administrator")
    async def goodbye_set(
        self,
        ctx: Context,
        channel: discord.TextChannel,
    ) -> None:
        await ctx.bot.db.execute(
            """INSERT INTO public.goodbye_settings (guild_id, channel_id, is_enabled)
            VALUES ($1, $2, TRUE) ON CONFLICT (guild_id)
            DO UPDATE SET channel_id = EXCLUDED.channel_id, is_enabled = TRUE, updated_at = NOW()""",
            ctx.guild.id,
            channel.id,
        )
        invalidate_goodbye_cache(ctx.guild.id)
        await ctx.approve(await ctx.tr("config.goodbye.channel_set", channel=channel.mention))

    @goodbye.command(
        name="remove",
        description="Disable and remove all goodbye settings.",
    )
    @FakePerms("administrator")
    async def goodbye_remove(
        self,
        ctx: Context,
    ) -> None:
        await ctx.bot.db.execute(
            "DELETE FROM public.goodbye_settings WHERE guild_id = $1",
            ctx.guild.id,
        )
        invalidate_goodbye_cache(ctx.guild.id)
        await ctx.approve(await ctx.tr("config.goodbye.settings_removed"))

    @goodbye.group(
        name="message",
        description="Manage the goodbye message.",
        invoke_without_command=True,
        brief="{embed}$v{content: Goodbye, {user.mention}!}",
    )
    @FakePerms("administrator")
    async def goodbye_message(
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
                        return await ctx.error(await ctx.tr("config.goodbye.link_buttons_only"))
            await ctx.bot.db.execute(
                """INSERT INTO public.goodbye_settings (guild_id, embed_code, is_enabled)
                VALUES ($1, $2, TRUE) ON CONFLICT (guild_id)
                DO UPDATE SET embed_code = EXCLUDED.embed_code, is_enabled = TRUE, updated_at = NOW()""",
                ctx.guild.id,
                code,
            )
            invalidate_goodbye_cache(ctx.guild.id)
            await ctx.approve(await ctx.tr("config.goodbye.message_updated"))
        except Exception as e:
            await ctx.error(await ctx.tr("config.goodbye.invalid_embed", error=e))

    @goodbye_message.command(
        name="view",
        description="Preview the goodbye message.",
    )
    @FakePerms("administrator")
    async def goodbye_message_view(
        self,
        ctx: Context,
    ) -> None:
        row = await ctx.bot.db.fetchrow(
            "SELECT embed_code FROM public.goodbye_settings WHERE guild_id = $1",
            ctx.guild.id,
        )
        if not row or not row["embed_code"]:
            return await ctx.neutral(await ctx.tr("config.goodbye.no_message"))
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
            await ctx.error(await ctx.tr("config.goodbye.preview_failed", error=e))

    @goodbye_message.command(
        name="clear",
        description="Clear the goodbye message.",
    )
    @FakePerms("administrator")
    async def goodbye_message_clear(
        self,
        ctx: Context,
    ) -> None:
        updated = await ctx.bot.db.fetchval(
            "UPDATE public.goodbye_settings SET embed_code = NULL, updated_at = NOW() WHERE guild_id = $1 RETURNING guild_id",
            ctx.guild.id,
        )
        if not updated:
            return await ctx.neutral(await ctx.tr("config.goodbye.no_settings"))
        invalidate_goodbye_cache(ctx.guild.id)
        await ctx.approve(await ctx.tr("config.goodbye.message_cleared"))

    @goodbye.command(
        name="settings",
        description="View current goodbye settings.",
    )
    @FakePerms("administrator")
    async def goodbye_settings_cmd(
        self,
        ctx: Context,
    ) -> None:
        row = await ctx.bot.db.fetchrow(
            "SELECT channel_id, embed_code, is_enabled FROM public.goodbye_settings WHERE guild_id = $1",
            ctx.guild.id,
        )
        if not row:
            return await ctx.neutral(await ctx.tr("config.goodbye.no_settings"))
        ch = ctx.guild.get_channel(row["channel_id"]) if row["channel_id"] else None
        not_set = await ctx.tr("config.goodbye.value_not_set")
        yes = await ctx.tr("config.goodbye.value_yes")
        no = await ctx.tr("config.goodbye.value_no")
        set_v = await ctx.tr("config.goodbye.value_set")
        channel_label = await ctx.tr("config.goodbye.label_channel")
        enabled_label = await ctx.tr("config.goodbye.label_enabled")
        message_label = await ctx.tr("config.goodbye.label_message")
        desc = (
            f"**{channel_label}** {ch.mention if ch else not_set}\n"
            f"**{enabled_label}** {yes if row['is_enabled'] else no}\n"
            f"**{message_label}** {set_v if row['embed_code'] else not_set}"
        )
        embed = discord.Embed(description=desc, color=ctx.color)
        embed.set_author(
            name=await ctx.tr("config.goodbye.settings_title"), icon_url=ctx.guild.icon
        )
        await ctx.send(embed=embed)

    @goodbye.command(
        name="test",
        description="Test the goodbye message in the configured channel.",
    )
    @FakePerms("administrator")
    async def goodbye_test(
        self,
        ctx: Context,
        channel: discord.TextChannel = None,
    ) -> None:
        row = await ctx.bot.db.fetchrow(
            "SELECT channel_id, embed_code FROM public.goodbye_settings WHERE guild_id = $1",
            ctx.guild.id,
        )
        if not row or not row["embed_code"]:
            return await ctx.neutral(await ctx.tr("config.goodbye.no_message"))
        channel = channel or (
            ctx.guild.get_channel(row["channel_id"]) if row["channel_id"] else None
        )
        if not channel:
            return await ctx.neutral(await ctx.tr("config.goodbye.channel_not_found"))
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
                await channel.send(content=content, embeds=response.embeds, view=view)
            elif content or view:
                await channel.send(content, view=view)
            await ctx.approve(await ctx.tr("config.goodbye.test_sent", channel=channel.mention))
        except Exception as e:
            await ctx.error(await ctx.tr("config.goodbye.test_failed", error=e))
