# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

from cogs.setup.modules._header import *


class BoostMixin(MixinMeta):
    @hybrid_group(
        name="boost",
        description="Configure boost notification messages.",
        aliases=["boostmsg"],
    )
    async def boost(
        self,
        ctx: Context,
    ) -> None:
        await ctx.send_help(ctx.command)

    @boost.command(
        name="set",
        description="Set the boost notification channel.",
        brief="#boosts",
    )
    @FakePerms("administrator")
    async def boost_set(
        self,
        ctx: Context,
        channel: discord.TextChannel,
    ) -> None:
        await ctx.bot.db.execute(
            """INSERT INTO public.boost_settings (guild_id, channel_id, is_enabled)
            VALUES ($1, $2, TRUE) ON CONFLICT (guild_id)
            DO UPDATE SET channel_id = EXCLUDED.channel_id, is_enabled = TRUE, updated_at = NOW()""",
            ctx.guild.id,
            channel.id,
        )
        await ctx.approve(await ctx.tr("config.boost.channel_set", channel=channel.mention))

    @boost.command(
        name="remove",
        description="Disable and remove all boost settings.",
    )
    @FakePerms("administrator")
    async def boost_remove(
        self,
        ctx: Context,
    ) -> None:
        await ctx.bot.db.execute(
            "DELETE FROM public.boost_settings WHERE guild_id = $1",
            ctx.guild.id,
        )
        await ctx.approve(await ctx.tr("config.boost.settings_removed"))

    @boost.group(
        name="message",
        description="Manage the boost notification message.",
        invoke_without_command=True,
        brief="{embed}$v{content: Thanks for boosting, {user.mention}!}",
    )
    @FakePerms("administrator")
    async def boost_message(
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
                        return await ctx.error(await ctx.tr("config.boost.link_buttons_only"))
            await ctx.bot.db.execute(
                """INSERT INTO public.boost_settings (guild_id, embed_code, is_enabled)
                VALUES ($1, $2, TRUE) ON CONFLICT (guild_id)
                DO UPDATE SET embed_code = EXCLUDED.embed_code, is_enabled = TRUE, updated_at = NOW()""",
                ctx.guild.id,
                code,
            )
            await ctx.approve(await ctx.tr("config.boost.message_updated"))
        except Exception as e:
            await ctx.error(await ctx.tr("config.boost.invalid_embed", error=e))

    @boost_message.command(
        name="view",
        description="Preview the boost message.",
    )
    @FakePerms("administrator")
    async def boost_message_view(
        self,
        ctx: Context,
    ) -> None:
        row = await ctx.bot.db.fetchrow(
            "SELECT embed_code FROM public.boost_settings WHERE guild_id = $1",
            ctx.guild.id,
        )
        if not row or not row["embed_code"]:
            return await ctx.neutral(await ctx.tr("config.boost.no_message"))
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
            await ctx.error(await ctx.tr("config.boost.preview_failed", error=e))

    @boost_message.command(
        name="clear",
        description="Clear the boost message.",
    )
    @FakePerms("administrator")
    async def boost_message_clear(
        self,
        ctx: Context,
    ) -> None:
        updated = await ctx.bot.db.fetchval(
            "UPDATE public.boost_settings SET embed_code = NULL, updated_at = NOW() WHERE guild_id = $1 RETURNING guild_id",
            ctx.guild.id,
        )
        if not updated:
            return await ctx.neutral(await ctx.tr("config.boost.no_settings"))
        await ctx.approve(await ctx.tr("config.boost.message_cleared"))

    @boost.command(
        name="settings",
        description="View current boost settings.",
    )
    @FakePerms("administrator")
    async def boost_settings_cmd(
        self,
        ctx: Context,
    ) -> None:
        row = await ctx.bot.db.fetchrow(
            "SELECT channel_id, embed_code, is_enabled FROM public.boost_settings WHERE guild_id = $1",
            ctx.guild.id,
        )
        if not row:
            return await ctx.neutral(await ctx.tr("config.boost.no_settings"))
        ch = ctx.guild.get_channel(row["channel_id"]) if row["channel_id"] else None
        not_set = await ctx.tr("config.boost.value_not_set")
        yes = await ctx.tr("config.boost.value_yes")
        no = await ctx.tr("config.boost.value_no")
        set_v = await ctx.tr("config.boost.value_set")
        channel_label = await ctx.tr("config.boost.label_channel")
        enabled_label = await ctx.tr("config.boost.label_enabled")
        message_label = await ctx.tr("config.boost.label_message")
        desc = (
            f"**{channel_label}** {ch.mention if ch else not_set}\n"
            f"**{enabled_label}** {yes if row['is_enabled'] else no}\n"
            f"**{message_label}** {set_v if row['embed_code'] else not_set}"
        )
        embed = discord.Embed(description=desc, color=ctx.color)
        embed.set_author(name=await ctx.tr("config.boost.settings_title"), icon_url=ctx.guild.icon)
        await ctx.send(embed=embed)

    @boost.command(
        name="test",
        description="Test the boost message in the configured channel.",
    )
    @FakePerms("administrator")
    async def boost_test(
        self,
        ctx: Context,
        channel: discord.TextChannel = None,
    ) -> None:
        row = await ctx.bot.db.fetchrow(
            "SELECT channel_id, embed_code FROM public.boost_settings WHERE guild_id = $1",
            ctx.guild.id,
        )
        if not row or not row["embed_code"]:
            return await ctx.neutral(await ctx.tr("config.boost.no_message"))
        channel = channel or (
            ctx.guild.get_channel(row["channel_id"]) if row["channel_id"] else None
        )
        if not channel:
            return await ctx.neutral(await ctx.tr("config.boost.channel_not_found"))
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
            await ctx.approve(await ctx.tr("config.boost.test_sent", channel=channel.mention))
        except Exception as e:
            await ctx.error(await ctx.tr("config.boost.test_failed", error=e))
