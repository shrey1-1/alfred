# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

import logging

from cogs.setup.modules._header import *

log = logging.getLogger(__name__)


class ReactionRoleMixin(MixinMeta):
    def _register_rr_ipc(self) -> None:
        if not hasattr(self.bot, "ipc") or self.bot.ipc is None:
            return
        self.bot.ipc.add_handler("reactionrole_react", self._h_rr_react)
        self.bot.ipc.add_handler("reactionrole_clear_reactions", self._h_rr_clear_reactions)
        self.bot.ipc.add_handler("reactionrole_clear_reaction", self._h_rr_clear_reaction)

    async def _h_rr_react(self, data: dict) -> dict:
        try:
            channel = self.bot.get_channel(int(data["channel_id"]))
            if channel is None:
                return {"ok": False, "error": "channel not found"}
            message = await channel.fetch_message(int(data["message_id"]))
            await message.add_reaction(data["emoji"])
            return {"ok": True}
        except Exception as e:
            log.warning("[rr-ipc] reactionrole_react failed: %s", e)
            return {"ok": False, "error": str(e)}

    async def _h_rr_clear_reactions(self, data: dict) -> dict:
        try:
            channel = self.bot.get_channel(int(data["channel_id"]))
            if channel is None:
                return {"ok": False, "error": "channel not found"}
            message = await channel.fetch_message(int(data["message_id"]))
            await message.clear_reactions()
            return {"ok": True}
        except Exception as e:
            log.warning("[rr-ipc] reactionrole_clear_reactions failed: %s", e)
            return {"ok": False, "error": str(e)}

    async def _h_rr_clear_reaction(self, data: dict) -> dict:
        try:
            channel = self.bot.get_channel(int(data["channel_id"]))
            if channel is None:
                return {"ok": False, "error": "channel not found"}
            message = await channel.fetch_message(int(data["message_id"]))
            await message.clear_reaction(data["emoji"])
            return {"ok": True}
        except Exception as e:
            log.warning("[rr-ipc] reactionrole_clear_reaction failed: %s", e)
            return {"ok": False, "error": str(e)}

    @command(
        name="react",
        description="Add a reaction to a message.",
        brief="https://discord.com/channels/.../... 👍",
    )
    @FakePerms("manage_guild")
    async def react(self, ctx: Context, message: discord.Message, *, emoji: str) -> None:
        emoji = emoji.strip()
        if message.guild != ctx.guild:
            return await ctx.warn("That message isn't in this server.")
        try:
            await message.add_reaction(emoji)
        except discord.HTTPException as e:
            return await ctx.warn(await ctx.tr("config.reactionrole.add_failed", error=e))
        await ctx.approve(
            await ctx.tr(
                "config.reactionrole.reaction_added", emoji=emoji, jump_url=message.jump_url
            )
        )

    @group(
        name="reactionrole",
        aliases=["rr"],
        description="Manage self-assignable roles via reactions.",
        brief="",
        invoke_without_command=True,
    )
    async def reactionrole(self, ctx: Context) -> None:
        await ctx.send_help(ctx.command)

    @reactionrole.command(
        name="add",
        description="Add a reaction role to a message.",
        brief="https://discord.com/channels/.../... 👍 @Members",
    )
    @FakePerms("manage_roles")
    async def reactionrole_add(
        self,
        ctx: Context,
        message: discord.Message,
        emoji: str,
        *,
        role: discord.Role,
    ) -> None:
        emoji = emoji.strip()
        if message.guild != ctx.guild:
            return await ctx.warn(await ctx.tr("config.reactionrole.role_too_high"))
        if role >= ctx.guild.me.top_role:
            return await ctx.warn(await ctx.tr("config.reactionrole.role_too_high"))
        if role.managed:
            return await ctx.warn(await ctx.tr("config.reactionrole.role_managed"))
        if role.permissions.administrator:
            return await ctx.warn(
                f"{role.mention} has the **Administrator** permission, so it can't be a reaction role."
            )
        if ctx.author.id != ctx.guild.owner_id and role >= ctx.author.top_role:
            return await ctx.warn(
                f"{role.mention} is higher than or equal to your top role, so you can't set it."
            )
        try:
            await message.add_reaction(emoji)
        except discord.HTTPException as e:
            return await ctx.warn(await ctx.tr("config.reactionrole.invalid_emoji", error=e))
        await self.bot.db.execute(
            "INSERT INTO public.reaction_roles (guild_id, channel_id, message_id, emoji, role_id) "
            "VALUES ($1, $2, $3, $4, $5) ON CONFLICT (guild_id, message_id, emoji) DO UPDATE SET role_id = EXCLUDED.role_id",
            ctx.guild.id,
            message.channel.id,
            message.id,
            emoji,
            role.id,
        )
        await ctx.approve(
            await ctx.tr(
                "config.reactionrole.added",
                emoji=emoji,
                jump_url=message.jump_url,
                role=role.mention,
            )
        )

    @reactionrole.command(
        name="remove",
        description="Remove a reaction role from a message.",
        brief="https://discord.com/channels/.../... 👍",
    )
    @FakePerms("manage_roles")
    async def reactionrole_remove(
        self, ctx: Context, message: discord.Message, *, emoji: str
    ) -> None:
        emoji = emoji.strip()
        result = await self.bot.db.execute(
            "DELETE FROM public.reaction_roles WHERE guild_id = $1 AND message_id = $2 AND emoji = $3",
            ctx.guild.id,
            message.id,
            emoji,
        )
        if result == "DELETE 0":
            return await ctx.warn(await ctx.tr("config.reactionrole.not_found", emoji=emoji))
        try:
            await message.clear_reaction(emoji)
        except (discord.HTTPException, discord.Forbidden):
            pass
        await ctx.approve(await ctx.tr("config.reactionrole.removed", emoji=emoji))

    @reactionrole.command(
        name="removeall",
        description="Remove all reaction roles from a message.",
        brief="https://discord.com/channels/.../...",
    )
    @FakePerms("manage_roles")
    async def reactionrole_removeall(self, ctx: Context, *, message: discord.Message) -> None:
        result = await self.bot.db.execute(
            "DELETE FROM public.reaction_roles WHERE guild_id = $1 AND message_id = $2",
            ctx.guild.id,
            message.id,
        )
        if result == "DELETE 0":
            return await ctx.warn(await ctx.tr("config.reactionrole.message_none"))
        try:
            await message.clear_reactions()
        except (discord.HTTPException, discord.Forbidden):
            pass
        await ctx.approve(await ctx.tr("config.reactionrole.removed_all_message"))

    @reactionrole.command(
        name="clear",
        description="Remove all reaction roles from the guild.",
        brief="",
    )
    @FakePerms("manage_guild")
    async def reactionrole_clear(self, ctx: Context) -> None:
        count = (
            await self.bot.db.fetchval(
                "SELECT COUNT(*) FROM public.reaction_roles WHERE guild_id = $1", ctx.guild.id
            )
            or 0
        )
        if not count:
            return await ctx.warn(await ctx.tr("config.reactionrole.list_empty"))
        await self.bot.db.execute(
            "DELETE FROM public.reaction_roles WHERE guild_id = $1", ctx.guild.id
        )
        await ctx.approve(await ctx.tr("config.reactionrole.cleared", count=count))

    @reactionrole.command(
        name="list",
        description="View all reaction roles in the guild.",
        brief="",
    )
    async def reactionrole_list(self, ctx: Context) -> None:
        rows = await self.bot.db.fetch(
            "SELECT channel_id, message_id, emoji, role_id FROM public.reaction_roles WHERE guild_id = $1 ORDER BY message_id, ctid",
            ctx.guild.id,
        )
        if not rows:
            return await ctx.neutral(await ctx.tr("config.reactionrole.list_empty"))
        lines = [
            f"`{i + 1}` [message](https://discord.com/channels/{ctx.guild.id}/{row['channel_id']}/{row['message_id']}) "
            f"→ {row['emoji']} → <@&{row['role_id']}>"
            for i, row in enumerate(rows)
        ]
        title = await ctx.tr("config.reactionrole.list_title")
        embeds = []
        for chunk in discord.utils.as_chunks(lines, 10):
            embeds.append(
                discord.Embed(
                    title=title,
                    description="\n".join(chunk),
                    color=COLORS.NEUTRAL,
                )
            )
        paginator = Paginator(ctx, entries=embeds)
        await paginator.start()
