# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Adapted to Alfred through .compat.
# ruff: noqa: F403, F405, E501, F401, UP007, UP035, UP045, B904, B006, B008, E731, E741, F841, B007, UP006, E722
from __future__ import annotations

from typing import Annotated, Union

import asyncpg
import discord
from discord.ext import commands

from bot.slug.compat import *
from bot.slug.compat import FakePerms, MissingFakePermission
from bot.slug.compat import chunk_embeds as _chunk_embeds


def manager():
    async def predicate(ctx: Context):
        if not ctx.guild:
            return False

        try:
            check_func = FakePerms("manage_channels")
            if await check_func.predicate(ctx):
                return True
        except MissingFakePermission:
            pass

        rows = await ctx.bot.db.fetch(
            "SELECT entity_id, type FROM mod.chatban_managers WHERE guild_id = $1", ctx.guild.id
        )
        for row in rows:
            if row["type"] == "user" and row["entity_id"] == ctx.author.id:
                return True
            if row["type"] == "role" and any(r.id == row["entity_id"] for r in ctx.author.roles):
                return True

        raise MissingFakePermission("manage_channels")

    return commands.check(predicate)


class ChatbanMixin(MixinMeta):
    @group(name="chatban", invoke_without_command=True, help="Manage chat bans")
    async def chatban(self, ctx: Context):
        await ctx.send_help(ctx.command)

    @chatban.command(
        name="setup",
        help="Set up the chatban role and deny send_messages in all channels.",
    )
    @FakePerms("manage_guild")
    async def chatban_setup(self, ctx: Context):
        existing = await self.bot.db.fetchrow(
            "SELECT role_id FROM mod.chatban_config WHERE guild_id = $1",
            ctx.guild.id,
        )
        if existing and existing["role_id"]:
            role = ctx.guild.get_role(existing["role_id"])
            if role:
                return await ctx.warn(await ctx.tr("cogs.mod.chatban.already_setup"))

        msg = await ctx.send(await ctx.tr("cogs.mod.chatban.setup_started"))

        try:
            role = await ctx.guild.create_role(
                name="Chat Banned",
                reason=f"Chatban setup by {ctx.author}",
            )
        except discord.Forbidden:
            return await msg.edit(content=await ctx.tr("cogs.mod.chatban.setup_failed_role"))

        await self.bot.db.execute(
            """INSERT INTO mod.chatban_config (guild_id, role_id) VALUES ($1, $2)
               ON CONFLICT (guild_id) DO UPDATE SET role_id = EXCLUDED.role_id""",
            ctx.guild.id,
            role.id,
        )

        failed = 0
        for channel in ctx.guild.channels:
            if isinstance(channel, (discord.TextChannel, discord.Thread, discord.ForumChannel)):
                try:
                    await channel.set_permissions(
                        role,
                        send_messages=False,
                        send_messages_in_threads=False,
                        reason="Chatban setup",
                    )
                except discord.Forbidden:
                    failed += 1
                except discord.HTTPException:
                    failed += 1

        if failed:
            await msg.delete()
            await ctx.warn(
                await ctx.tr("cogs.mod.chatban.setup_completed_with_errors", failed=failed)
            )
        else:
            await msg.delete()
            await ctx.approve(await ctx.tr("cogs.mod.chatban.setup_completed"))

    @chatban.command(name="add", help="Ban a user from chatting", brief="@wanderer")
    @manager()
    async def chatban_add(self, ctx: Context, target: discord.Member):
        check_hierarchy(ctx, target)
        config = await self.bot.db.fetchrow(
            "SELECT role_id FROM mod.chatban_config WHERE guild_id = $1", ctx.guild.id
        )
        if not config or not config["role_id"]:
            return await ctx.error(await ctx.tr("cogs.mod.chatban.not_setup"))

        role = ctx.guild.get_role(config["role_id"])
        if not role:
            return await ctx.error(await ctx.tr("cogs.mod.chatban.role_deleted"))

        if role in target.roles:
            return await ctx.error(
                await ctx.tr("cogs.mod.chatban.already_banned", kind="User", target=target.mention)
            )

        try:
            await target.add_roles(role, reason=f"Chatbanned by {ctx.author}")
        except discord.Forbidden:
            return await ctx.error(await ctx.tr("cogs.mod.chatban.add_role_failed"))

        await self.bot.db.execute(
            """INSERT INTO mod.chat_bans (guild_id, target_id) VALUES ($1, $2) ON CONFLICT DO NOTHING""",
            ctx.guild.id,
            target.id,
        )
        await log_case(
            self.bot, ctx.guild.id, ctx.author.id, target.id, "chatban", "No reason provided"
        )

        from bot.slug.compat import get_command_config, send_dm, send_response

        cfg = await get_command_config(self.bot.db, ctx.guild.id, "chatban")
        extras = {
            "reason": "No reason provided",
        }
        await send_dm(
            ctx,
            target,
            cfg,
            extras,
            fallback_text=f"You have been chat banned in {ctx.guild.name}.",
        )
        await send_response(
            ctx,
            target,
            cfg,
            extras,
            fallback_text=await ctx.tr(
                "cogs.mod.chatban.user_banned", kind="user", target=target.mention
            ),
        )

    @chatban.command(name="remove", help="Remove a user from chat bans", brief="@wanderer")
    @manager()
    async def chatban_remove(self, ctx: Context, target: discord.Member):
        check_hierarchy(ctx, target)
        config = await self.bot.db.fetchrow(
            "SELECT role_id FROM mod.chatban_config WHERE guild_id = $1", ctx.guild.id
        )

        role = None
        if config and config["role_id"]:
            role = ctx.guild.get_role(config["role_id"])

        if role and role in target.roles:
            try:
                await target.remove_roles(role, reason=f"Chatban removed by {ctx.author}")
            except discord.Forbidden:
                return await ctx.error(await ctx.tr("cogs.mod.chatban.remove_role_failed"))

        result = await self.bot.db.execute(
            """DELETE FROM mod.chat_bans WHERE guild_id = $1 AND target_id = $2""",
            ctx.guild.id,
            target.id,
        )

        if result == "DELETE 0" and not role:
            return await ctx.error(
                await ctx.tr("cogs.mod.chatban.not_banned", target=target.mention)
            )

        await log_case(
            self.bot, ctx.guild.id, ctx.author.id, target.id, "unchatban", "Chatban removed"
        )
        await ctx.approve(
            await ctx.tr("cogs.mod.chatban.ban_removed", kind="user", target=target.mention)
        )

    @chatban.command(
        name="list", aliases=["ls", "banned"], description="View everyone currently chat banned."
    )
    @manager()
    async def chatban_list(self, ctx: Context):
        rows = await self.bot.db.fetch(
            "SELECT target_id FROM mod.chat_bans WHERE guild_id = $1 ORDER BY created_at",
            ctx.guild.id,
        )
        if not rows:
            return await ctx.warn(await ctx.tr("cogs.mod.chatban.list_empty"))

        lines = []
        for i, row in enumerate(rows, 1):
            target_id = row["target_id"]
            member = ctx.guild.get_member(target_id)
            label = member.mention if member else f"`{target_id}` (left server)"
            lines.append(f"`{i}.` {label}")

        title = await ctx.tr("cogs.mod.chatban.list_count_title", count=len(lines))
        paginator = Paginator(
            ctx, entries=_chunk_embeds(lines, title, 10), per_page=1, counter=False
        )
        return await paginator.start()

    @chatban.command(name="config", help="View the current chat bans and configuration")
    @manager()
    async def chatban_config(self, ctx: Context):
        config = await self.bot.db.fetchrow(
            "SELECT role_id FROM mod.chatban_config WHERE guild_id = $1", ctx.guild.id
        )

        role_mention = "Not setup"
        if config and config["role_id"]:
            r = ctx.guild.get_role(config["role_id"])
            role_mention = r.mention if r else f"Deleted Role ({config['role_id']})"

        results = await self.bot.db.fetch(
            "SELECT target_id FROM mod.chat_bans WHERE guild_id = $1", ctx.guild.id
        )

        entries = []
        for idx, row in enumerate(results, 1):
            target_id = row["target_id"]
            target = ctx.guild.get_member(target_id)
            if not target:
                continue
            entries.append(
                f"`{idx:02}.` [{target.name}](https://discord.com/users/{target_id}) (User)"
            )

        embeds = []
        chunk_size = 10
        desc_prefix = f"**Chatban Role:** {role_mention}\n\n**Banned Users:**\n"

        if not entries:
            embed = discord.Embed(
                title=await ctx.tr("cogs.mod.chatban.list_title", guild_name=ctx.guild.name),
                description=desc_prefix + "No valid users currently banned.",
                color=COLORS.NEUTRAL,
            )
            embeds.append(embed)
        else:
            for i in range(0, len(entries), chunk_size):
                chunk = entries[i : i + chunk_size]
                embed = discord.Embed(
                    title=await ctx.tr("cogs.mod.chatban.list_title", guild_name=ctx.guild.name),
                    description=desc_prefix + "\n".join(chunk),
                    color=COLORS.NEUTRAL,
                )
                embed.set_footer(
                    text=f"Page {len(embeds) + 1}/{(len(entries) - 1) // chunk_size + 1}"
                )
                embed.set_author(
                    name=ctx.guild.name, icon_url=ctx.guild.icon.url if ctx.guild.icon else None
                )
                embeds.append(embed)

        paginator = Paginator(ctx, entries=embeds, per_page=1, counter=False)
        await paginator.start()

    @chatban.group(
        name="managers",
        description="Manage roles and users who can use chatban commands.",
        invoke_without_command=True,
    )
    @FakePerms("manage_guild")
    async def chatban_managers(self, ctx: Context):
        rows = await self.bot.db.fetch(
            "SELECT entity_id, type FROM mod.chatban_managers WHERE guild_id = $1", ctx.guild.id
        )
        if not rows:
            return await ctx.error(await ctx.tr("cogs.mod.chatban.no_managers"))

        lines = []
        for r in rows:
            if r["type"] == "user":
                user = ctx.guild.get_member(r["entity_id"])
                lines.append(f"User: {user.mention if user else r['entity_id']}")
            else:
                role = ctx.guild.get_role(r["entity_id"])
                lines.append(f"Role: {role.mention if role else r['entity_id']}")

        embeds = _chunk_embeds(lines, f"Chatban Managers ({len(rows)})", 10)
        paginator = Paginator(ctx, entries=embeds, per_page=1, counter=False)
        await paginator.start()

    @chatban_managers.command(
        name="add",
        description="Add a chatban manager.",
    )
    @FakePerms("manage_guild")
    async def chatban_managers_add(self, ctx: Context, target: Union[discord.Member, discord.Role]):
        kind = "role" if isinstance(target, discord.Role) else "user"
        try:
            await self.bot.db.execute(
                "INSERT INTO mod.chatban_managers (guild_id, entity_id, type) VALUES ($1, $2, $3)",
                ctx.guild.id,
                target.id,
                kind,
            )
        except asyncpg.UniqueViolationError:
            return await ctx.error(
                await ctx.tr("cogs.mod.chatban.manager_already_added", target=target.mention)
            )

        await ctx.approve(await ctx.tr("cogs.mod.chatban.manager_added", target=target.mention))

    @chatban_managers.command(
        name="remove",
        description="Remove a chatban manager.",
    )
    @FakePerms("manage_guild")
    async def chatban_managers_remove(
        self, ctx: Context, target: Union[discord.Member, discord.Role]
    ):
        kind = "role" if isinstance(target, discord.Role) else "user"
        res = await self.bot.db.execute(
            "DELETE FROM mod.chatban_managers WHERE guild_id = $1 AND entity_id = $2 AND type = $3",
            ctx.guild.id,
            target.id,
            kind,
        )
        if res == "DELETE 0":
            return await ctx.error(
                await ctx.tr("cogs.mod.chatban.manager_not_found", target=target.mention)
            )

        await ctx.approve(await ctx.tr("cogs.mod.chatban.manager_removed", target=target.mention))
