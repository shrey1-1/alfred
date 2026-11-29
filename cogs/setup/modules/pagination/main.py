# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

from typing import TYPE_CHECKING

import discord

from cogs.setup.modules._header import *

if TYPE_CHECKING:  # noqa
    from bot.slug import Slug


class PaginationView(discord.ui.View):
    def __init__(self, bot: "Slug"):
        super().__init__(timeout=None)
        self.bot = bot

        runtime_emojis = {
            "pagination:first": EMOJIS.AUDIO.PREVIOUS or "⏮️",
            "pagination:prev": EMOJIS.PAGINATOR.LEFT or "⬅️",
            "pagination:next": EMOJIS.PAGINATOR.RIGHT or "➡️",
            "pagination:last": EMOJIS.AUDIO.SKIP or "⏭️",
        }
        for child in self.children:
            if isinstance(child, discord.ui.Button) and child.custom_id in runtime_emojis:
                child.emoji = runtime_emojis[child.custom_id]

    @discord.ui.button(
        emoji=EMOJIS.AUDIO.PREVIOUS,
        style=discord.ButtonStyle.secondary,
        custom_id="pagination:first",
    )
    async def first_page(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button,
    ) -> None:
        await self._navigate(interaction, "first")

    @discord.ui.button(
        emoji=EMOJIS.PAGINATOR.LEFT or "⬅️",
        style=discord.ButtonStyle.secondary,
        custom_id="pagination:prev",
    )
    async def prev_page(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button,
    ) -> None:
        await self._navigate(interaction, "prev")

    @discord.ui.button(
        emoji=EMOJIS.PAGINATOR.RIGHT or "➡️",
        style=discord.ButtonStyle.secondary,
        custom_id="pagination:next",
    )
    async def next_page(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button,
    ) -> None:
        await self._navigate(interaction, "next")

    @discord.ui.button(
        emoji=EMOJIS.AUDIO.SKIP,
        style=discord.ButtonStyle.secondary,
        custom_id="pagination:last",
    )
    async def last_page(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button,
    ) -> None:
        await self._navigate(interaction, "last")

    async def _navigate(
        self,
        interaction: discord.Interaction,
        direction: str,
    ) -> None:
        row = await self.bot.db.fetchrow(
            "SELECT guild_id, name, current_page FROM public.pagination_messages WHERE message_id = $1",
            interaction.message.id,
        )
        if not row:
            from bot.slug.compat import tr, resolve_locale

            locale = await resolve_locale(
                self.bot,
                user_id=interaction.user.id,
                guild_id=interaction.guild.id if interaction.guild else None,
            )
            return await interaction.response.send_message(
                await tr("config.pagination.not_found_msg", locale=locale), ephemeral=True
            )

        guild_id = row["guild_id"]
        name = row["name"]
        current = row["current_page"]

        count = await self.bot.db.fetchval(
            "SELECT COUNT(*) FROM public.pagination_pages WHERE guild_id = $1 AND name = $2",
            guild_id,
            name,
        )
        if not count:
            from bot.slug.compat import tr, resolve_locale

            locale = await resolve_locale(
                self.bot,
                user_id=interaction.user.id,
                guild_id=interaction.guild.id if interaction.guild else None,
            )
            return await interaction.response.send_message(
                await tr("config.pagination.no_pages_msg", locale=locale), ephemeral=True
            )

        if direction == "first":
            new_page = 1
        elif direction == "prev":
            new_page = max(1, current - 1)
        elif direction == "next":
            new_page = min(count, current + 1)
        else:
            new_page = count

        if new_page == current:
            return await interaction.response.defer()

        embed_code = await self.bot.db.fetchval(
            "SELECT embed_code FROM public.pagination_pages WHERE guild_id = $1 AND name = $2 AND page_number = $3",
            guild_id,
            name,
            new_page,
        )
        if not embed_code:
            return await interaction.response.defer()

        parser = EmbedParser()
        response = parser.parse(embed_code)

        await self.bot.db.execute(
            "UPDATE public.pagination_messages SET current_page = $1 WHERE message_id = $2",
            new_page,
            interaction.message.id,
        )

        if response.embeds:
            await interaction.response.edit_message(
                content=response.content,
                embeds=response.embeds,
                view=self,
            )
        else:
            await interaction.response.edit_message(
                content=response.content or embed_code,
                view=self,
            )


class PaginationMixin(MixinMeta):
    @group(
        name="pagination",
        description="Manage paginated embed panels.",
        invoke_without_command=True,
    )
    async def pagination(
        self,
        ctx: Context,
    ) -> None:
        await ctx.send_help(ctx.command)

    @pagination.command(
        name="create",
        brief="rules",
        description="Create a new pagination panel.",
    )
    @FakePerms("manage_guild")
    async def pagination_create(
        self,
        ctx: Context,
        *,
        name: str,
    ) -> None:
        name = name.lower()
        if await self.bot.db.fetchval(
            "SELECT 1 FROM public.pagination WHERE guild_id = $1 AND name = $2",
            ctx.guild.id,
            name,
        ):
            return await ctx.warn(await ctx.tr("config.pagination.exists", name=name))
        from bot.slug.compat import enforce_limit

        err = await enforce_limit(
            self.bot,
            ctx,
            "pagination",
            "SELECT COUNT(*) FROM public.pagination WHERE guild_id = $1",
            ctx.guild.id,
        )
        if err:
            return await ctx.error(err)
        await self.bot.db.execute(
            "INSERT INTO public.pagination (guild_id, name) VALUES ($1, $2)",
            ctx.guild.id,
            name,
        )
        await ctx.approve(await ctx.tr("config.pagination.created", name=name))

    @pagination.command(
        name="add",
        brief="rules {embed}$v{title: Page 1}",
        description="Add a page to a pagination panel.",
    )
    @FakePerms("manage_guild")
    async def pagination_add(
        self,
        ctx: Context,
        name: str,
        *,
        script: str,
    ) -> None:
        name = name.lower()
        if not await self.bot.db.fetchval(
            "SELECT 1 FROM public.pagination WHERE guild_id = $1 AND name = $2",
            ctx.guild.id,
            name,
        ):
            return await ctx.warn(await ctx.tr("config.pagination.not_exists", name=name))

        parser = EmbedParser()
        response = parser.parse(script)
        if not response.embeds and not response.content:
            return await ctx.warn(await ctx.tr("config.pagination.invalid_embed"))

        page_number = (
            await self.bot.db.fetchval(
                "SELECT COALESCE(MAX(page_number), 0) FROM public.pagination_pages WHERE guild_id = $1 AND name = $2",
                ctx.guild.id,
                name,
            )
        ) + 1

        await self.bot.db.execute(
            "INSERT INTO public.pagination_pages (guild_id, name, page_number, embed_code) VALUES ($1, $2, $3, $4)",
            ctx.guild.id,
            name,
            page_number,
            script,
        )
        await ctx.approve(await ctx.tr("config.pagination.page_added", page=page_number, name=name))

    @pagination.command(
        name="remove",
        brief="rules 2",
        description="Remove a page from a pagination panel.",
    )
    @FakePerms("manage_guild")
    async def pagination_remove(
        self,
        ctx: Context,
        name: str,
        page: int,
    ) -> None:
        name = name.lower()
        result = await self.bot.db.execute(
            "DELETE FROM public.pagination_pages WHERE guild_id = $1 AND name = $2 AND page_number = $3",
            ctx.guild.id,
            name,
            page,
        )
        if result == "DELETE 0":
            return await ctx.warn(
                await ctx.tr("config.pagination.page_not_found", page=page, name=name)
            )

        pages = await self.bot.db.fetch(
            "SELECT page_number FROM public.pagination_pages WHERE guild_id = $1 AND name = $2 ORDER BY page_number",
            ctx.guild.id,
            name,
        )
        for new_num, row in enumerate(pages, 1):
            if row["page_number"] != new_num:
                await self.bot.db.execute(
                    "UPDATE public.pagination_pages SET page_number = $1 WHERE guild_id = $2 AND name = $3 AND page_number = $4",
                    new_num,
                    ctx.guild.id,
                    name,
                    row["page_number"],
                )

        await ctx.approve(await ctx.tr("config.pagination.page_removed", page=page, name=name))

    @pagination.command(
        name="send",
        brief="rules #general",
        description="Send a pagination panel to a channel.",
    )
    @FakePerms("manage_guild")
    async def pagination_send(
        self,
        ctx: Context,
        name: str,
        channel: discord.TextChannel,
    ) -> None:
        name = name.lower()
        embed_code = await self.bot.db.fetchval(
            "SELECT embed_code FROM public.pagination_pages WHERE guild_id = $1 AND name = $2 AND page_number = 1",
            ctx.guild.id,
            name,
        )
        if not embed_code:
            return await ctx.warn(await ctx.tr("config.pagination.no_pages", name=name))

        parser = EmbedParser()
        response = parser.parse(embed_code)

        view = PaginationView(self.bot)
        if response.embeds:
            msg = await channel.send(
                content=response.content,
                embeds=response.embeds,
                view=view,
            )
        else:
            msg = await channel.send(
                content=response.content or embed_code,
                view=view,
            )

        await self.bot.db.execute(
            """
            INSERT INTO public.pagination_messages (message_id, guild_id, name, current_page)
            VALUES ($1, $2, $3, 1)
            ON CONFLICT (message_id)
            DO UPDATE SET guild_id = $2, name = $3, current_page = 1
            """,
            msg.id,
            ctx.guild.id,
            name,
        )
        await ctx.approve(
            await ctx.tr("config.pagination.sent", name=name, channel=channel.mention)
        )

    @pagination.command(
        name="list",
        description="List all pagination panels in this server.",
    )
    @FakePerms("manage_guild")
    async def pagination_list(
        self,
        ctx: Context,
    ) -> None:
        rows = await self.bot.db.fetch(
            """
            SELECT p.name, COUNT(pp.page_number) AS pages
            FROM public.pagination p
            LEFT JOIN public.pagination_pages pp
                   ON pp.guild_id = p.guild_id AND pp.name = p.name
            WHERE p.guild_id = $1
            GROUP BY p.name
            ORDER BY p.name
            """,
            ctx.guild.id,
        )
        if not rows:
            return await ctx.neutral(await ctx.tr("config.pagination.list_empty"))
        pages_word = await ctx.tr("config.pagination.pages_word")
        lines = [
            f"`{i + 1}` **{row['name']}** — {row['pages']} {pages_word}"
            for i, row in enumerate(rows)
        ]
        title = await ctx.tr("config.pagination.list_title")
        embeds = []
        for chunk in discord.utils.as_chunks(lines, 10):
            embeds.append(
                discord.Embed(
                    title=title,
                    description="\n".join(chunk),
                    color=COLORS.NEUTRAL,
                )
            )
        await Paginator(ctx, entries=embeds).start()

    @pagination.command(
        name="delete",
        brief="rules",
        description="Delete a pagination panel and all its pages.",
    )
    @FakePerms("manage_guild")
    async def pagination_delete(
        self,
        ctx: Context,
        *,
        name: str,
    ) -> None:
        name = name.lower()
        result = await self.bot.db.execute(
            "DELETE FROM public.pagination WHERE guild_id = $1 AND name = $2",
            ctx.guild.id,
            name,
        )
        if result == "DELETE 0":
            return await ctx.warn(await ctx.tr("config.pagination.delete_not_found", name=name))
        await ctx.approve(await ctx.tr("config.pagination.deleted", name=name))

    @pagination.command(
        name="reset",
        description="Delete all pagination panels from this server.",
    )
    @FakePerms("manage_guild")
    async def pagination_reset(
        self,
        ctx: Context,
    ) -> None:
        count = (
            await self.bot.db.fetchval(
                "SELECT COUNT(*) FROM public.pagination WHERE guild_id = $1",
                ctx.guild.id,
            )
            or 0
        )
        if not count:
            return await ctx.warn(await ctx.tr("config.pagination.reset_empty"))
        await self.bot.db.execute(
            "DELETE FROM public.pagination WHERE guild_id = $1",
            ctx.guild.id,
        )
        await ctx.approve(await ctx.tr("config.pagination.reset", count=count))
