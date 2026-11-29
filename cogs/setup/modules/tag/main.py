# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

import discord

from cogs.setup.modules._header import *
from cogs.setup.modules.tag.helper import get_config, sync_tag_rewards


class TagMixin(MixinMeta):
    @group(
        name="tag",
        aliases=["clan", "st", "ct"],
        description="Reward your members with exclusive roles when they adopt your server's tag.",
        invoke_without_command=True,
    )
    async def tag(
        self,
        ctx: Context,
    ) -> None:
        await ctx.send_help(ctx.command)

    @tag.command(
        name="enable",
        aliases=["on"],
        description="Enable exclusive server tag rewards for the server.",
    )
    @FakePerms("manage_guild")
    async def tag_enable(
        self,
        ctx: Context,
    ) -> None:
        await self.bot.db.execute(
            """
            INSERT INTO public.tag_config (guild_id, enabled)
            VALUES ($1, TRUE)
            ON CONFLICT (guild_id) DO UPDATE SET enabled = TRUE
            """,
            ctx.guild.id,
        )
        await ctx.approve(await ctx.tr("config.tag.enabled"))

    @tag.command(
        name="disable",
        aliases=["off"],
        description="Disable exclusive server tag rewards for your server.",
    )
    @FakePerms("manage_guild")
    async def tag_disable(
        self,
        ctx: Context,
    ) -> None:
        await self.bot.db.execute(
            """
            INSERT INTO public.tag_config (guild_id, enabled)
            VALUES ($1, FALSE)
            ON CONFLICT (guild_id) DO UPDATE SET enabled = FALSE
            """,
            ctx.guild.id,
        )
        await ctx.approve(await ctx.tr("config.tag.disabled"))

    @tag.command(
        name="channel",
        description="Set the channel for BOTH of the messages (revoke & addition messages).",
        brief="#rep",
    )
    @FakePerms("manage_guild")
    async def tag_channel(
        self,
        ctx: Context,
        *,
        channel: discord.TextChannel,
    ) -> None:
        await self.bot.db.execute(
            """
            INSERT INTO public.tag_config (guild_id, channel_id)
            VALUES ($1, $2)
            ON CONFLICT (guild_id) DO UPDATE SET channel_id = $2
            """,
            ctx.guild.id,
            channel.id,
        )
        await ctx.approve(await ctx.tr("config.tag.channel_set", channel=channel.mention))

    @tag.command(
        name="settings",
        aliases=["config", "cfg"],
        description="View the current settings for exclusive server tag rewards.",
    )
    @FakePerms("manage_guild")
    async def tag_settings(
        self,
        ctx: Context,
    ) -> None:
        config = await get_config(self.bot, ctx.guild.id)
        rewards = await self.bot.db.fetch(
            "SELECT role_id FROM public.tag_rewards WHERE guild_id = $1",
            ctx.guild.id,
        )
        none_v = await ctx.tr("config.tag.value_none")
        yes = await ctx.tr("config.tag.value_yes")
        no = await ctx.tr("config.tag.value_no")
        on = await ctx.tr("config.tag.value_on")
        off = await ctx.tr("config.tag.value_off")
        not_set = await ctx.tr("config.tag.value_not_set")
        roles = " ".join(f"<@&{r['role_id']}>" for r in rewards) or none_v
        lines = [
            await ctx.tr("config.tag.cfg_enabled", value=yes if config and config.enabled else no),
            await ctx.tr(
                "config.tag.cfg_channel",
                value=(f"<#{config.channel_id}>" if config and config.channel_id else not_set),
            ),
            await ctx.tr(
                "config.tag.cfg_message", value=on if config and config.message_enabled else off
            ),
            await ctx.tr(
                "config.tag.cfg_revoke", value=on if config and config.revoke_enabled else off
            ),
            await ctx.tr("config.tag.cfg_rewards", roles=roles),
        ]
        embed = discord.Embed(
            title=await ctx.tr("config.tag.settings_title"),
            description="\n".join(lines),
            color=COLORS.NEUTRAL,
        )
        await ctx.send(embed=embed)

    @tag.command(
        name="reset",
        description="Reset the server tag reward settings for your server.",
    )
    @FakePerms("manage_guild")
    async def tag_reset(
        self,
        ctx: Context,
    ) -> None:
        await self.bot.db.execute("DELETE FROM public.tag_config WHERE guild_id = $1", ctx.guild.id)
        await self.bot.db.execute(
            "DELETE FROM public.tag_rewards WHERE guild_id = $1", ctx.guild.id
        )
        await self.bot.db.execute("DELETE FROM public.tag_ignore WHERE guild_id = $1", ctx.guild.id)
        await self.bot.db.execute(
            "DELETE FROM public.tag_ignore_roles WHERE guild_id = $1", ctx.guild.id
        )
        await self.bot.db.execute(
            "DELETE FROM public.tag_members WHERE guild_id = $1", ctx.guild.id
        )
        await ctx.approve(await ctx.tr("config.tag.reset"))

    @tag.command(
        name="sync",
        aliases=["backfill"],
        description="Give every member that represents the tag any missing reward roles.",
        brief="@supporters",
    )
    @FakePerms("manage_guild")
    async def tag_sync(
        self,
        ctx: Context,
        *,
        role: Optional[discord.Role] = None,
    ) -> None:
        config = await get_config(self.bot, ctx.guild.id)
        if not config or not config.enabled:
            return await ctx.warn(await ctx.tr("config.tag.sync_not_enabled"))

        roles: Optional[list[discord.Role]] = None
        if role is not None:
            exists = await self.bot.db.fetchval(
                "SELECT 1 FROM public.tag_rewards WHERE guild_id = $1 AND role_id = $2",
                ctx.guild.id,
                role.id,
            )
            if not exists:
                return await ctx.warn(
                    await ctx.tr("config.tag.reward_not_found", role=role.mention)
                )
            roles = [role]

        pending = await ctx.neutral(await ctx.tr("config.tag.sync_started"))
        stats = await sync_tag_rewards(self.bot, ctx.guild, roles)
        try:
            await pending.delete()
        except discord.HTTPException:
            pass
        await ctx.approve(
            await ctx.tr(
                "config.tag.sync_done",
                granted=stats["granted"],
                failed=stats["failed"],
                skipped=stats["skipped"],
            )
        )

    @tag.group(
        name="message",
        aliases=["embed"],
        description="Set a custom message for whenever a member uses the server tag.",
        brief="thank you {user.mention} for repping our tag!",
        invoke_without_command=True,
    )
    @FakePerms("manage_guild")
    async def tag_message(
        self,
        ctx: Context,
        *,
        message: str = None,
    ) -> None:
        if ctx.invoked_subcommand is not None:
            return
        if message is None:
            return await ctx.send_help(ctx.command)
        await self.bot.db.execute(
            """
            INSERT INTO public.tag_config (guild_id, message, message_enabled)
            VALUES ($1, $2, TRUE)
            ON CONFLICT (guild_id) DO UPDATE SET message = $2, message_enabled = TRUE
            """,
            ctx.guild.id,
            message,
        )
        await ctx.approve(await ctx.tr("config.tag.message_set"))

    @tag_message.command(
        name="enable",
        aliases=["on"],
        description="Allow the bot to send a message when a member uses the server tag.",
    )
    @FakePerms("manage_guild")
    async def tag_message_enable(
        self,
        ctx: Context,
    ) -> None:
        await self.bot.db.execute(
            """
            INSERT INTO public.tag_config (guild_id, message, message_enabled)
            VALUES ($1, $2, TRUE)
            ON CONFLICT (guild_id) DO UPDATE SET
                message_enabled = TRUE,
                message = COALESCE(public.tag_config.message, EXCLUDED.message)
            """,
            ctx.guild.id,
            "thank you {user} for representing our tag on your profile",
        )
        await ctx.approve(await ctx.tr("config.tag.message_enabled"))

    @tag_message.command(
        name="disable",
        aliases=["off"],
        description="Disallow the bot from sending a message when a member uses the server tag.",
    )
    @FakePerms("manage_guild")
    async def tag_message_disable(
        self,
        ctx: Context,
    ) -> None:
        await self.bot.db.execute(
            """
            INSERT INTO public.tag_config (guild_id, message_enabled)
            VALUES ($1, FALSE)
            ON CONFLICT (guild_id) DO UPDATE SET message_enabled = FALSE
            """,
            ctx.guild.id,
        )
        await ctx.approve(await ctx.tr("config.tag.message_disabled"))

    @tag_message.command(
        name="channel",
        description="Set the channel for the bot to send the message to.",
        brief="#rep",
    )
    @FakePerms("manage_guild")
    async def tag_message_channel(
        self,
        ctx: Context,
        *,
        channel: discord.TextChannel,
    ) -> None:
        await self.bot.db.execute(
            """
            INSERT INTO public.tag_config (guild_id, message_channel_id)
            VALUES ($1, $2)
            ON CONFLICT (guild_id) DO UPDATE SET message_channel_id = $2
            """,
            ctx.guild.id,
            channel.id,
        )
        await ctx.approve(await ctx.tr("config.tag.message_channel_set", channel=channel.mention))

    @tag_message.command(
        name="view",
        aliases=["test"],
        description="View the custom server tag message you've set.",
    )
    @FakePerms("manage_guild")
    async def tag_message_view(
        self,
        ctx: Context,
    ) -> None:
        msg = await self.bot.db.fetchval(
            "SELECT message FROM public.tag_config WHERE guild_id = $1",
            ctx.guild.id,
        )
        default_msg = await ctx.tr("config.tag.message_default")
        await ctx.neutral(await ctx.tr("config.tag.message_view", message=msg or default_msg))

    @tag_message.command(
        name="clear",
        aliases=["remove"],
        description="Clear the custom server tag message you've set.",
    )
    @FakePerms("manage_guild")
    async def tag_message_clear(
        self,
        ctx: Context,
    ) -> None:
        await self.bot.db.execute(
            "UPDATE public.tag_config SET message = NULL, message_enabled = FALSE WHERE guild_id = $1",
            ctx.guild.id,
        )
        await ctx.approve(await ctx.tr("config.tag.message_cleared"))

    @tag.group(
        name="revoke",
        description="Set a custom message when the bot revokes the role from the member.",
        brief="we're sorry to see you go {user.mention}, goodbye!",
        invoke_without_command=True,
    )
    @FakePerms("manage_guild")
    async def tag_revoke(
        self,
        ctx: Context,
        *,
        message: str = None,
    ) -> None:
        if ctx.invoked_subcommand is not None:
            return
        if message is None:
            return await ctx.send_help(ctx.command)
        await self.bot.db.execute(
            """
            INSERT INTO public.tag_config (guild_id, revoke_message, revoke_enabled)
            VALUES ($1, $2, TRUE)
            ON CONFLICT (guild_id) DO UPDATE SET revoke_message = $2, revoke_enabled = TRUE
            """,
            ctx.guild.id,
            message,
        )
        await ctx.approve(await ctx.tr("config.tag.revoke_set"))

    @tag_revoke.command(
        name="enable",
        aliases=["on"],
        description="Allow the bot to send a message when a member stops using the server tag.",
    )
    @FakePerms("manage_guild")
    async def tag_revoke_enable(
        self,
        ctx: Context,
    ) -> None:
        await self.bot.db.execute(
            """
            INSERT INTO public.tag_config (guild_id, revoke_enabled)
            VALUES ($1, TRUE)
            ON CONFLICT (guild_id) DO UPDATE SET revoke_enabled = TRUE
            """,
            ctx.guild.id,
        )
        await ctx.approve(await ctx.tr("config.tag.revoke_enabled"))

    @tag_revoke.command(
        name="disable",
        aliases=["off"],
        description="Disallow the bot from sending a message when a member stops using the server tag.",
    )
    @FakePerms("manage_guild")
    async def tag_revoke_disable(
        self,
        ctx: Context,
    ) -> None:
        await self.bot.db.execute(
            """
            INSERT INTO public.tag_config (guild_id, revoke_enabled)
            VALUES ($1, FALSE)
            ON CONFLICT (guild_id) DO UPDATE SET revoke_enabled = FALSE
            """,
            ctx.guild.id,
        )
        await ctx.approve(await ctx.tr("config.tag.revoke_disabled"))

    @tag_revoke.command(
        name="channel",
        description="Set the channel to send the revoke message to.",
        brief="#rep",
    )
    @FakePerms("manage_guild")
    async def tag_revoke_channel(
        self,
        ctx: Context,
        *,
        channel: discord.TextChannel,
    ) -> None:
        await self.bot.db.execute(
            """
            INSERT INTO public.tag_config (guild_id, revoke_channel_id)
            VALUES ($1, $2)
            ON CONFLICT (guild_id) DO UPDATE SET revoke_channel_id = $2
            """,
            ctx.guild.id,
            channel.id,
        )
        await ctx.approve(await ctx.tr("config.tag.revoke_channel_set", channel=channel.mention))

    @tag_revoke.command(
        name="view",
        aliases=["test"],
        description="View the revoke message you've set.",
    )
    @FakePerms("manage_guild")
    async def tag_revoke_view(
        self,
        ctx: Context,
    ) -> None:
        msg = await self.bot.db.fetchval(
            "SELECT revoke_message FROM public.tag_config WHERE guild_id = $1",
            ctx.guild.id,
        )
        if not msg:
            return await ctx.warn(await ctx.tr("config.tag.revoke_none"))
        await ctx.neutral(await ctx.tr("config.tag.revoke_view", message=msg))

    @tag_revoke.command(
        name="clear",
        aliases=["remove"],
        description="Clear the custom revoke message that you've set.",
    )
    @FakePerms("manage_guild")
    async def tag_revoke_clear(
        self,
        ctx: Context,
    ) -> None:
        await self.bot.db.execute(
            "UPDATE public.tag_config SET revoke_message = NULL, revoke_enabled = FALSE WHERE guild_id = $1",
            ctx.guild.id,
        )
        await ctx.approve(await ctx.tr("config.tag.revoke_cleared"))

    @tag.group(
        name="reward",
        aliases=["role"],
        description="Reward members that use your server tag with a role.",
        invoke_without_command=True,
    )
    @FakePerms("manage_guild")
    async def tag_reward(
        self,
        ctx: Context,
    ) -> None:
        await ctx.send_help(ctx.command)

    @tag_reward.command(
        name="add",
        description="Add a role as a server tag reward.",
        brief="@supporters",
    )
    @FakePerms("manage_guild")
    async def tag_reward_add(
        self,
        ctx: Context,
        *,
        role: discord.Role,
    ) -> None:
        if role >= ctx.guild.me.top_role:
            return await ctx.warn(await ctx.tr("config.tag.role_too_high"))
        if role.managed:
            return await ctx.warn(await ctx.tr("config.tag.role_managed"))
        if role.permissions.administrator:
            return await ctx.warn(
                f"{role.mention} has the **Administrator** permission, so it can't be a tag reward."
            )
        if ctx.author.id != ctx.guild.owner_id and role >= ctx.author.top_role:
            return await ctx.warn(
                f"{role.mention} is higher than or equal to your top role, so you can't set it."
            )
        await self.bot.db.execute(
            "INSERT INTO public.tag_rewards (guild_id, role_id) VALUES ($1, $2) ON CONFLICT DO NOTHING",
            ctx.guild.id,
            role.id,
        )
        await ctx.approve(await ctx.tr("config.tag.reward_added", role=role.mention))
        asyncio.create_task(self._tag_backfill(ctx, role))

    async def _tag_backfill(
        self,
        ctx: Context,
        role: discord.Role,
    ) -> None:
        try:
            stats = await sync_tag_rewards(self.bot, ctx.guild, [role])
        except Exception:
            return
        if not stats["granted"]:
            return
        try:
            await ctx.send(
                await ctx.tr(
                    "config.tag.sync_role_done",
                    role=role.mention,
                    granted=stats["granted"],
                    failed=stats["failed"],
                )
            )
        except discord.HTTPException:
            pass

    @tag_reward.command(
        name="remove",
        aliases=["delete"],
        description="Remove a role from being a server tag reward.",
        brief="@supporters",
    )
    @FakePerms("manage_guild")
    async def tag_reward_remove(
        self,
        ctx: Context,
        *,
        role: discord.Role,
    ) -> None:
        result = await self.bot.db.execute(
            "DELETE FROM public.tag_rewards WHERE guild_id = $1 AND role_id = $2",
            ctx.guild.id,
            role.id,
        )
        if result == "DELETE 0":
            return await ctx.warn(await ctx.tr("config.tag.reward_not_found", role=role.mention))
        await ctx.approve(await ctx.tr("config.tag.reward_removed", role=role.mention))

    @tag_reward.command(
        name="view",
        description="View the reward role that you've added.",
    )
    @FakePerms("manage_guild")
    async def tag_reward_view(
        self,
        ctx: Context,
    ) -> None:
        rows = await self.bot.db.fetch(
            "SELECT role_id FROM public.tag_rewards WHERE guild_id = $1",
            ctx.guild.id,
        )
        if not rows:
            return await ctx.neutral(await ctx.tr("config.tag.rewards_empty"))
        roles = [f"<@&{r['role_id']}>" for r in rows]
        title = await ctx.tr("config.tag.rewards_title")
        embeds = []
        for i in range(0, len(roles), 10):
            embed = discord.Embed(
                title=title,
                description="\n".join(roles[i : i + 10]),
                color=ctx.color,
            )
            embeds.append(embed)
        paginator = Paginator(ctx, entries=embeds)
        await paginator.start()

    @tag_reward.command(
        name="clear",
        description="Clear every server tag reward that's been added.",
    )
    @FakePerms("manage_guild")
    async def tag_reward_clear(
        self,
        ctx: Context,
    ) -> None:
        await self.bot.db.execute(
            "DELETE FROM public.tag_rewards WHERE guild_id = $1",
            ctx.guild.id,
        )
        await ctx.approve(await ctx.tr("config.tag.rewards_cleared"))

    @tag.group(
        name="ignore",
        aliases=["blacklist", "bl"],
        description="Ignore a member from getting the server tag reward.",
        brief="@zecroyn",
        invoke_without_command=True,
    )
    @FakePerms("manage_guild")
    async def tag_ignore(
        self,
        ctx: Context,
        *,
        member: discord.Member = None,
    ) -> None:
        if ctx.invoked_subcommand is not None:
            return
        if member is None:
            return await ctx.send_help(ctx.command)
        await self.bot.db.execute(
            "INSERT INTO public.tag_ignore (guild_id, user_id) VALUES ($1, $2) ON CONFLICT DO NOTHING",
            ctx.guild.id,
            member.id,
        )
        await ctx.approve(await ctx.tr("config.tag.user_ignored", member=member.mention))

    @tag_ignore.command(
        name="remove",
        aliases=["delete"],
        description="Allow a member to get the server tag reward.",
        brief="@zecroyn",
    )
    @FakePerms("manage_guild")
    async def tag_ignore_remove(
        self,
        ctx: Context,
        *,
        member: discord.Member,
    ) -> None:
        result = await self.bot.db.execute(
            "DELETE FROM public.tag_ignore WHERE guild_id = $1 AND user_id = $2",
            ctx.guild.id,
            member.id,
        )
        if result == "DELETE 0":
            return await ctx.warn(
                await ctx.tr("config.tag.user_not_ignored", member=member.mention)
            )
        await ctx.approve(await ctx.tr("config.tag.user_unignored", member=member.mention))

    @tag_ignore.command(
        name="view",
        aliases=["list"],
        description="View the members that are ignored from getting server tag rewards.",
    )
    @FakePerms("manage_guild")
    async def tag_ignore_view(
        self,
        ctx: Context,
    ) -> None:
        rows = await self.bot.db.fetch(
            "SELECT user_id FROM public.tag_ignore WHERE guild_id = $1",
            ctx.guild.id,
        )
        if not rows:
            return await ctx.neutral(await ctx.tr("config.tag.users_ignored_empty"))
        members = [f"<@{r['user_id']}>" for r in rows]
        title = await ctx.tr("config.tag.users_ignored_title")
        embeds = []
        for i in range(0, len(members), 10):
            embed = discord.Embed(
                title=title,
                description="\n".join(members[i : i + 10]),
                color=ctx.color,
            )
            embeds.append(embed)
        paginator = Paginator(ctx, entries=embeds)
        await paginator.start()

    @tag_ignore.command(
        name="clear",
        aliases=["reset"],
        description="Clear every member that's being ignored.",
    )
    @FakePerms("manage_guild")
    async def tag_ignore_clear(
        self,
        ctx: Context,
    ) -> None:
        await self.bot.db.execute(
            "DELETE FROM public.tag_ignore WHERE guild_id = $1",
            ctx.guild.id,
        )
        await ctx.approve(await ctx.tr("config.tag.users_ignore_cleared"))

    @tag_ignore.group(
        name="role",
        description="Ignore members that have a specific role from getting server tag rewards.",
        brief="@ignored",
        invoke_without_command=True,
    )
    @FakePerms("manage_guild")
    async def tag_ignore_role(
        self,
        ctx: Context,
        *,
        role: discord.Role = None,
    ) -> None:
        if ctx.invoked_subcommand is not None:
            return
        if role is None:
            return await ctx.send_help(ctx.command)
        await self.bot.db.execute(
            "INSERT INTO public.tag_ignore_roles (guild_id, role_id) VALUES ($1, $2) ON CONFLICT DO NOTHING",
            ctx.guild.id,
            role.id,
        )
        await ctx.approve(await ctx.tr("config.tag.role_ignored", role=role.mention))

    @tag_ignore_role.command(
        name="remove",
        aliases=["delete"],
        description="Allow members with a role to get server tag rewards.",
        brief="@ignored",
    )
    @FakePerms("manage_guild")
    async def tag_ignore_role_remove(
        self,
        ctx: Context,
        *,
        role: discord.Role,
    ) -> None:
        result = await self.bot.db.execute(
            "DELETE FROM public.tag_ignore_roles WHERE guild_id = $1 AND role_id = $2",
            ctx.guild.id,
            role.id,
        )
        if result == "DELETE 0":
            return await ctx.warn(await ctx.tr("config.tag.role_not_ignored", role=role.mention))
        await ctx.approve(await ctx.tr("config.tag.role_unignored", role=role.mention))

    @tag_ignore_role.command(
        name="view",
        aliases=["list"],
        description="View the roles that are currently being ignored.",
    )
    @FakePerms("manage_guild")
    async def tag_ignore_role_view(
        self,
        ctx: Context,
    ) -> None:
        rows = await self.bot.db.fetch(
            "SELECT role_id FROM public.tag_ignore_roles WHERE guild_id = $1",
            ctx.guild.id,
        )
        if not rows:
            return await ctx.neutral(await ctx.tr("config.tag.roles_ignored_empty"))
        roles = [f"<@&{r['role_id']}>" for r in rows]
        title = await ctx.tr("config.tag.roles_ignored_title")
        embeds = []
        for i in range(0, len(roles), 10):
            embed = discord.Embed(
                title=title,
                description="\n".join(roles[i : i + 10]),
                color=ctx.color,
            )
            embeds.append(embed)
        paginator = Paginator(ctx, entries=embeds)
        await paginator.start()

    @tag_ignore_role.command(
        name="clear",
        aliases=["reset"],
        description="Clear every role that's being ignored.",
    )
    @FakePerms("manage_guild")
    async def tag_ignore_role_clear(
        self,
        ctx: Context,
    ) -> None:
        await self.bot.db.execute(
            "DELETE FROM public.tag_ignore_roles WHERE guild_id = $1",
            ctx.guild.id,
        )
        await ctx.approve(await ctx.tr("config.tag.roles_ignore_cleared"))
