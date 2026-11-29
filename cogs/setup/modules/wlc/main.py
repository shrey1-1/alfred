# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

from cogs.setup.modules._header import *
from bot.slug.compat import (
    get_guild_tier,
    get_limit,
    TIER_NAMES,
)


class WelcomeMixin(MixinMeta):
    @hybrid_group(
        name="welcome",
        description="Configure greet messages for new members.",
        aliases=["greet", "wlc"],
        invoke_without_command=True,
    )
    async def welcome(
        self,
        ctx: Context,
    ) -> None:
        await ctx.send_help(ctx.command)

    @welcome.command(
        name="setup",
        description="Add or replace a greet message for a channel. Omit the message to use the default sticker.",
        brief="#welcome {embed}$v{description: hi {user.mention}}",
    )
    @FakePerms("administrator")
    async def welcome_setup(
        self,
        ctx: Context,
        channel: discord.TextChannel,
        *,
        code: str = None,
    ) -> None:
        if code:
            from bot.slug.parser.TagScript.converters.converter import EmbedConverter

            try:
                response = await EmbedConverter().convert(ctx, code)
            except Exception as e:
                return await ctx.error(await ctx.tr("config.wlc.invalid_embed", error=e))
            if response.view:
                for child in response.view.children:
                    if not (
                        isinstance(child, discord.ui.Button)
                        and child.style == discord.ButtonStyle.link
                    ):
                        return await ctx.error(await ctx.tr("config.wlc.link_buttons_only"))

        existing = await ctx.bot.db.fetchval(
            "SELECT 1 FROM public.welcome_settings WHERE guild_id = $1 AND channel_id = $2",
            ctx.guild.id,
            channel.id,
        )
        if not existing:
            limit = await get_limit(ctx.bot, ctx, "welcome")
            if limit is not None:
                count = (
                    await ctx.bot.db.fetchval(
                        "SELECT COUNT(*) FROM public.welcome_settings WHERE guild_id = $1",
                        ctx.guild.id,
                    )
                    or 0
                )
                if count >= limit:
                    tier_id = await get_guild_tier(
                        ctx.bot,
                        ctx.guild.id if ctx.guild else None,
                    )
                    tier_label = TIER_NAMES.get(tier_id, "Free")
                    return await ctx.warn(
                        await ctx.tr("config.wlc.limit_reached", tier=tier_label, limit=limit)
                    )

        await ctx.bot.db.execute(
            """
            INSERT INTO public.welcome_settings (guild_id, channel_id, embed_code)
            VALUES ($1, $2, $3)
            ON CONFLICT (guild_id, channel_id) DO UPDATE
                SET embed_code = EXCLUDED.embed_code, updated_at = NOW()
            """,
            ctx.guild.id,
            channel.id,
            code,
        )
        await ctx.approve(
            await ctx.tr(
                "config.wlc.updated" if existing else "config.wlc.added", channel=channel.mention
            )
        )

    @welcome.command(
        name="default",
        description="Toggle sending a random default wave sticker when no custom greet message is set.",
        brief="#welcome enable",
    )
    @FakePerms("administrator")
    async def welcome_default(
        self,
        ctx: Context,
        channel: discord.TextChannel,
        toggle: bool,
    ) -> None:
        await ctx.bot.db.execute(
            """
            INSERT INTO public.welcome_settings (guild_id, channel_id, default_sticker)
            VALUES ($1, $2, $3)
            ON CONFLICT (guild_id, channel_id) DO UPDATE
                SET default_sticker = EXCLUDED.default_sticker, updated_at = NOW()
            """,
            ctx.guild.id,
            channel.id,
            toggle,
        )
        await ctx.approve(
            await ctx.tr(
                "config.wlc.default_enabled" if toggle else "config.wlc.default_disabled",
                channel=channel.mention,
            )
        )

    @welcome.command(
        name="unset",
        aliases=["remove", "delete"],
        description="Remove the greet message for a specific channel.",
        brief="#welcome",
    )
    @FakePerms("administrator")
    async def welcome_unset(
        self,
        ctx: Context,
        channel: discord.TextChannel,
    ) -> None:
        deleted = await ctx.bot.db.fetchval(
            "DELETE FROM public.welcome_settings WHERE guild_id = $1 AND channel_id = $2 RETURNING channel_id",
            ctx.guild.id,
            channel.id,
        )
        if not deleted:
            return await ctx.warn(
                await ctx.tr("config.wlc.none_for_channel", channel=channel.mention)
            )
        await ctx.approve(await ctx.tr("config.wlc.removed", channel=channel.mention))

    @welcome.command(
        name="clear",
        description="Remove every greet message configured in this server.",
    )
    @FakePerms("administrator")
    async def welcome_clear(
        self,
        ctx: Context,
    ) -> None:
        cleared = await ctx.bot.db.fetchval(
            "WITH d AS (DELETE FROM public.welcome_settings WHERE guild_id = $1 RETURNING 1) SELECT COUNT(*) FROM d",
            ctx.guild.id,
        )
        if not cleared:
            return await ctx.neutral(await ctx.tr("config.wlc.list_empty"))
        await ctx.approve(await ctx.tr("config.wlc.cleared", count=cleared))

    @welcome.command(
        name="list",
        description="List every channel that has a greet message configured.",
    )
    @FakePerms("administrator")
    async def welcome_list(
        self,
        ctx: Context,
    ) -> None:
        rows = await ctx.bot.db.fetch(
            "SELECT channel_id FROM public.welcome_settings WHERE guild_id = $1 ORDER BY updated_at",
            ctx.guild.id,
        )
        if not rows:
            return await ctx.neutral(await ctx.tr("config.wlc.list_empty"))

        is_donator = await ctx.bot.db.fetchval(
            "SELECT 1 FROM public.guild_donor WHERE guild_id = $1",
            ctx.guild.id,
        )
        limit = 5 if is_donator else 3

        deleted_label = await ctx.tr("config.wlc.deleted_label")
        lines = []
        for r in rows:
            cid = r["channel_id"]
            ch = ctx.guild.get_channel(cid)
            lines.append(f"- {ch.mention if ch else f'`#{cid}` ({deleted_label})'}")

        slots_text = await ctx.tr("config.wlc.slots_used", used=len(rows), total=limit)
        embed = discord.Embed(
            description="\n".join(lines) + f"\n\n{slots_text}",
            color=COLORS.NEUTRAL,
        )
        embed.set_author(
            name=await ctx.tr("config.wlc.list_author", guild=ctx.guild.name),
            icon_url=ctx.guild.icon,
        )
        await ctx.send(embed=embed)

    @welcome.command(
        name="view",
        description="Preview the greet message configured for a channel.",
        brief="#welcome",
    )
    @FakePerms("administrator")
    async def welcome_view(
        self,
        ctx: Context,
        channel: discord.TextChannel,
    ) -> None:
        code = await ctx.bot.db.fetchval(
            "SELECT embed_code FROM public.welcome_settings WHERE guild_id = $1 AND channel_id = $2",
            ctx.guild.id,
            channel.id,
        )
        if not code:
            return await ctx.neutral(
                await ctx.tr("config.wlc.none_for_channel", channel=channel.mention)
            )

        class _Ctx:
            def __init__(s, m, ch):
                s.author = m
                s.guild = m.guild
                s.channel = ch
                s.bot = m.guild.me._state._get_client()

        try:
            script = ActionExecutor._replace_placeholders(code, _Ctx(ctx.author, channel))
            response = EmbedParser().parse(script)
        except Exception as e:
            return await ctx.error(await ctx.tr("config.wlc.render_failed", error=e))

        view = response.layout_view or response.view
        content = None if (response.layout_view and not response.embeds) else response.content
        if response.embeds:
            await ctx.send(content=content, embeds=response.embeds, view=view)
        elif content or view:
            await ctx.send(content, view=view)
        else:
            await ctx.warn(await ctx.tr("config.wlc.no_output"))
