# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

from cogs.setup.modules._header import *


class BumpMixin(MixinMeta):
    @group(
        name="bump",
        description="Configure Disboard bump reminders and notifications.",
        invoke_without_command=True,
    )
    async def bump(
        self,
        ctx: Context,
    ) -> None:
        await ctx.send_help(ctx.command)

    @bump.command(
        name="set",
        description="Set the bump reminder channel.",
        brief="#bumps",
    )
    @FakePerms("administrator")
    async def bump_set(
        self,
        ctx: Context,
        channel: discord.TextChannel,
    ) -> None:
        await ctx.bot.db.execute(
            """INSERT INTO public.bump_settings (guild_id, channel_id)
            VALUES ($1, $2) ON CONFLICT (guild_id)
            DO UPDATE SET channel_id = EXCLUDED.channel_id, updated_at = NOW()""",
            ctx.guild.id,
            channel.id,
        )
        await ctx.approve(await ctx.tr("config.bump.channel_set", channel=channel.mention))

    @bump.command(
        name="remove",
        description="Disable and remove all bump settings.",
    )
    @FakePerms("administrator")
    async def bump_remove(
        self,
        ctx: Context,
    ) -> None:
        await ctx.bot.db.execute(
            "DELETE FROM public.bump_settings WHERE guild_id = $1",
            ctx.guild.id,
        )
        await ctx.approve(await ctx.tr("config.bump.settings_removed"))

    @bump.group(
        name="channel",
        description="Manage the channel where bump reminders are sent.",
        invoke_without_command=True,
    )
    @FakePerms("administrator")
    async def bump_channel(
        self,
        ctx: Context,
    ) -> None:
        await ctx.send_help(ctx.command)

    @bump_channel.command(
        name="remove",
        description="Remove the bump reminder channel.",
    )
    @FakePerms("administrator")
    async def bump_channel_remove(
        self,
        ctx: Context,
    ) -> None:
        await ctx.bot.db.execute(
            "UPDATE public.bump_settings SET channel_id = NULL WHERE guild_id = $1",
            ctx.guild.id,
        )
        await ctx.approve(await ctx.tr("config.bump.channel_removed"))

    @bump.group(
        name="message",
        description="Manage the bump reminder message.",
        invoke_without_command=True,
        brief="{embed}$v{content: Time to bump the server!}",
    )
    @FakePerms("administrator")
    async def bump_message(
        self,
        ctx: Context,
        *,
        code: str,
    ) -> None:
        try:
            from bot.slug.parser.TagScript.converters.converter import EmbedConverter

            await EmbedConverter().convert(ctx, code)
            await ctx.bot.db.execute(
                """INSERT INTO public.bump_settings (guild_id, embed_code)
                VALUES ($1, $2) ON CONFLICT (guild_id)
                DO UPDATE SET embed_code = EXCLUDED.embed_code, updated_at = NOW()""",
                ctx.guild.id,
                code,
            )
            await ctx.approve(await ctx.tr("config.bump.message_updated"))
        except Exception as e:
            await ctx.error(await ctx.tr("config.bump.invalid_embed", error=e))

    @bump_message.command(
        name="view",
        description="Preview the bump reminder message.",
    )
    @FakePerms("administrator")
    async def bump_message_view(
        self,
        ctx: Context,
    ) -> None:
        row = await ctx.bot.db.fetchrow(
            "SELECT embed_code FROM public.bump_settings WHERE guild_id = $1",
            ctx.guild.id,
        )
        if not row or not row["embed_code"]:
            return await ctx.neutral(await ctx.tr("config.bump.message_none"))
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
            await ctx.error(await ctx.tr("config.bump.preview_failed", error=e))

    @bump_message.command(
        name="clear",
        description="Clear the bump reminder message.",
    )
    @FakePerms("administrator")
    async def bump_message_clear(
        self,
        ctx: Context,
    ) -> None:
        await ctx.bot.db.execute(
            "UPDATE public.bump_settings SET embed_code = NULL WHERE guild_id = $1",
            ctx.guild.id,
        )
        await ctx.approve(await ctx.tr("config.bump.message_cleared"))

    @bump.group(
        name="thank",
        description="Manage the thank-you message sent after a bump.",
        invoke_without_command=True,
        brief="{embed}$v{content: Thanks for bumping, {user.mention}!}",
    )
    @FakePerms("administrator")
    async def bump_thank(
        self,
        ctx: Context,
        *,
        code: str,
    ) -> None:
        try:
            from bot.slug.parser.TagScript.converters.converter import EmbedConverter

            await EmbedConverter().convert(ctx, code)
            await ctx.bot.db.execute(
                """INSERT INTO public.bump_settings (guild_id, thank_code)
                VALUES ($1, $2) ON CONFLICT (guild_id)
                DO UPDATE SET thank_code = EXCLUDED.thank_code, updated_at = NOW()""",
                ctx.guild.id,
                code,
            )
            await ctx.approve(await ctx.tr("config.bump.thank_updated"))
        except Exception as e:
            await ctx.error(await ctx.tr("config.bump.invalid_embed", error=e))

    @bump_thank.command(
        name="view",
        description="Preview the bump thank-you message.",
    )
    @FakePerms("administrator")
    async def bump_thank_view(
        self,
        ctx: Context,
    ) -> None:
        row = await ctx.bot.db.fetchrow(
            "SELECT thank_code FROM public.bump_settings WHERE guild_id = $1",
            ctx.guild.id,
        )
        if not row or not row["thank_code"]:
            return await ctx.neutral(await ctx.tr("config.bump.thank_none"))
        try:

            class _Ctx:
                def __init__(s, m):
                    s.author = m
                    s.guild = m.guild
                    s.channel = None
                    s.bot = m.guild.me._state._get_client()

            script = ActionExecutor._replace_placeholders(row["thank_code"], _Ctx(ctx.author))
            response = EmbedParser().parse(script)
            view = response.layout_view or response.view
            content = None if (response.layout_view and not response.embeds) else response.content
            if response.embeds:
                await ctx.send(content=content, embeds=response.embeds, view=view)
            elif content or view:
                await ctx.send(content, view=view)
        except Exception as e:
            await ctx.error(await ctx.tr("config.bump.preview_failed", error=e))

    @bump_thank.command(
        name="clear",
        description="Clear the bump thank-you message.",
    )
    @FakePerms("administrator")
    async def bump_thank_clear(
        self,
        ctx: Context,
    ) -> None:
        await ctx.bot.db.execute(
            "UPDATE public.bump_settings SET thank_code = NULL WHERE guild_id = $1",
            ctx.guild.id,
        )
        await ctx.approve(await ctx.tr("config.bump.thank_cleared"))

    @bump.group(
        name="role",
        description="Manage the role assigned to members who bump.",
        invoke_without_command=True,
    )
    @FakePerms("administrator")
    async def bump_role(
        self,
        ctx: Context,
        role: Optional[discord.Role] = None,
    ) -> None:
        if role is None:
            return await ctx.send_help(ctx.command)
        await ctx.bot.db.execute(
            """INSERT INTO public.bump_settings (guild_id, role_id)
            VALUES ($1, $2) ON CONFLICT (guild_id)
            DO UPDATE SET role_id = EXCLUDED.role_id, updated_at = NOW()""",
            ctx.guild.id,
            role.id,
        )
        await ctx.approve(await ctx.tr("config.bump.role_set", role=role.mention))

    @bump_role.command(
        name="remove",
        description="Remove the bump role.",
    )
    @FakePerms("administrator")
    async def bump_role_remove(
        self,
        ctx: Context,
    ) -> None:
        await ctx.bot.db.execute(
            "UPDATE public.bump_settings SET role_id = NULL WHERE guild_id = $1",
            ctx.guild.id,
        )
        await ctx.approve(await ctx.tr("config.bump.role_removed"))
