# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

import logging

import discord

from cogs.setup.modules._header import *
from cogs.setup.modules.vanity.helper import get_config, invalidate_config
from cogs.setup.modules.vanity.models import VanityConfig

log = logging.getLogger(__name__)


class VanityMixin(MixinMeta):
    def _register_vanity_ipc(self) -> None:
        if not hasattr(self.bot, "ipc") or self.bot.ipc is None:
            return
        self.bot.ipc.add_handler("vanity_invalidate", self._h_vanity_invalidate)

    async def _h_vanity_invalidate(self, data: dict) -> dict:
        try:
            invalidate_config(int(data["guild_id"]))
            return {"ok": True}
        except Exception as e:
            log.warning("[vanity-ipc] vanity_invalidate failed: %s", e)
            return {"ok": False, "error": str(e)}

    @group(
        name="vanity",
        aliases=["van"],
        description="Reward members with exclusive roles whenever they use the server vanity.",
        invoke_without_command=True,
    )
    @FakePerms("manage_guild")
    async def vanity(
        self,
        ctx: Context,
    ) -> None:
        await ctx.send_help(ctx.command)

    @vanity.command(
        name="enable",
        aliases=["on"],
        description="Enable exclusive vanity rewards for the server.",
    )
    @FakePerms("manage_guild")
    async def vanity_enable(
        self,
        ctx: Context,
    ) -> None:
        await self.bot.db.execute(
            """
            INSERT INTO public.vanity_config (guild_id, enabled)
            VALUES ($1, TRUE)
            ON CONFLICT (guild_id) DO UPDATE SET enabled = TRUE
            """,
            ctx.guild.id,
        )
        invalidate_config(ctx.guild.id)
        await ctx.approve(await ctx.tr("config.vanity.enabled"))

    @vanity.command(
        name="disable",
        aliases=["off"],
        description="Disable exclusive vanity rewards for your server.",
    )
    @FakePerms("manage_guild")
    async def vanity_disable(
        self,
        ctx: Context,
    ) -> None:
        await self.bot.db.execute(
            """
            INSERT INTO public.vanity_config (guild_id, enabled)
            VALUES ($1, FALSE)
            ON CONFLICT (guild_id) DO UPDATE SET enabled = FALSE
            """,
            ctx.guild.id,
        )
        invalidate_config(ctx.guild.id)
        await ctx.approve(await ctx.tr("config.vanity.disabled"))

    @vanity.command(
        name="channel",
        description="Set the channel for both addition and revoke messages.",
        brief="#rep",
    )
    @FakePerms("manage_guild")
    async def vanity_channel(
        self,
        ctx: Context,
        *,
        channel: discord.TextChannel,
    ) -> None:
        await self.bot.db.execute(
            """
            INSERT INTO public.vanity_config (guild_id, channel_id)
            VALUES ($1, $2)
            ON CONFLICT (guild_id) DO UPDATE SET channel_id = $2
            """,
            ctx.guild.id,
            channel.id,
        )
        invalidate_config(ctx.guild.id)
        await ctx.approve(await ctx.tr("config.vanity.channel_set", channel=channel.mention))

    @vanity.command(
        name="strict",
        description="Toggle whether the vanity code must be the entire status or can be a substring.",
    )
    @FakePerms("manage_guild")
    async def vanity_strict(
        self,
        ctx: Context,
    ) -> None:
        current = await self.bot.db.fetchval(
            "SELECT strict FROM public.vanity_config WHERE guild_id = $1",
            ctx.guild.id,
        )
        new = not bool(current)
        await self.bot.db.execute(
            """
            INSERT INTO public.vanity_config (guild_id, strict)
            VALUES ($1, $2)
            ON CONFLICT (guild_id) DO UPDATE SET strict = $2
            """,
            ctx.guild.id,
            new,
        )
        invalidate_config(ctx.guild.id)
        await ctx.approve(
            await ctx.tr("config.vanity.strict_on" if new else "config.vanity.strict_off")
        )

    @vanity.command(
        name="set",
        aliases=["target"],
        description="Set a custom target string for the vanity (e.g. .gg/slug).",
        brief=".gg/slug",
    )
    @FakePerms("manage_guild")
    async def vanity_set(
        self,
        ctx: Context,
        *,
        target: str,
    ) -> None:
        if len(target) > 50:
            return await ctx.error("Target string must be 50 characters or less.")
        await self.bot.db.execute(
            """
            INSERT INTO public.vanity_config (guild_id, target)
            VALUES ($1, $2)
            ON CONFLICT (guild_id) DO UPDATE SET target = $2
            """,
            ctx.guild.id,
            target,
        )
        invalidate_config(ctx.guild.id)
        await ctx.approve(f"Vanity target string has been set to `{target}`")

    @vanity.command(
        name="settings",
        aliases=["config", "cfg"],
        description="View the current vanity reward settings.",
    )
    @FakePerms("manage_guild")
    async def vanity_settings(
        self,
        ctx: Context,
    ) -> None:
        config = await get_config(self.bot, ctx.guild.id)
        rewards = await self.bot.db.fetch(
            "SELECT role_id FROM public.vanity_rewards WHERE guild_id = $1",
            ctx.guild.id,
        )
        yes = await ctx.tr("config.vanity.value_yes")
        no = await ctx.tr("config.vanity.value_no")
        not_set = await ctx.tr("config.vanity.value_not_set")
        set_v = await ctx.tr("config.vanity.value_set")
        none_v = await ctx.tr("config.vanity.value_none")
        embed = discord.Embed(
            title=await ctx.tr("config.vanity.settings_title"), color=COLORS.NEUTRAL
        )
        embed.add_field(
            name=await ctx.tr("config.vanity.field_enabled"),
            value=yes if config and config.enabled else no,
            inline=True,
        )
        embed.add_field(
            name=await ctx.tr("config.vanity.field_strict"),
            value=yes if config and config.strict else no,
            inline=True,
        )
        embed.add_field(
            name=await ctx.tr("config.vanity.field_channel"),
            value=f"<#{config.channel_id}>" if config and config.channel_id else not_set,
            inline=True,
        )
        embed.add_field(
            name=await ctx.tr("config.vanity.field_rewards"),
            value=" ".join(f"<@&{r['role_id']}>" for r in rewards) or none_v,
            inline=False,
        )
        embed.add_field(
            name=await ctx.tr("config.vanity.field_message"),
            value=f"{f'{EMOJIS.CONTEXT.APPROVE}' if config and config.message_enabled else f'{EMOJIS.CONTEXT.DENY}'} {set_v if config and config.message else not_set}",
            inline=True,
        )
        embed.add_field(
            name=await ctx.tr("config.vanity.field_revoke"),
            value=f"{f'{EMOJIS.CONTEXT.APPROVE}' if config and config.revoke_enabled else f'{EMOJIS.CONTEXT.DENY}'} {set_v if config and config.revoke_message else not_set}",
            inline=True,
        )
        if config and config.message:
            embed.add_field(
                name="Message Script", value=f"```\n{config.message}\n```", inline=False
            )
        if config and config.revoke_message:
            embed.add_field(
                name="Revoke Script", value=f"```\n{config.revoke_message}\n```", inline=False
            )
        if config and getattr(config, "target", None):
            embed.add_field(name="Target String", value=f"`{config.target}`", inline=False)
        await ctx.send(embed=embed)

    @vanity.command(
        name="reset",
        description="Reset all vanity reward settings for your server.",
    )
    @FakePerms("manage_guild")
    async def vanity_reset(
        self,
        ctx: Context,
    ) -> None:
        await self.bot.db.execute(
            "DELETE FROM public.vanity_config WHERE guild_id = $1",
            ctx.guild.id,
        )
        invalidate_config(ctx.guild.id)
        await self.bot.db.execute(
            "DELETE FROM public.vanity_rewards WHERE guild_id = $1",
            ctx.guild.id,
        )
        await self.bot.db.execute(
            "DELETE FROM public.vanity_ignore WHERE guild_id = $1",
            ctx.guild.id,
        )
        await self.bot.db.execute(
            "DELETE FROM public.vanity_ignore_roles WHERE guild_id = $1",
            ctx.guild.id,
        )
        await self.bot.db.execute(
            "DELETE FROM public.vanity_members WHERE guild_id = $1",
            ctx.guild.id,
        )
        await ctx.approve(await ctx.tr("config.vanity.reset"))

    @vanity.group(
        name="message",
        aliases=["embed"],
        description="Set a custom message sent when a member uses the server vanity.",
        brief="thank you {user.mention} for using our vanity!",
        invoke_without_command=True,
    )
    @FakePerms("manage_guild")
    async def vanity_message(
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
            INSERT INTO public.vanity_config (guild_id, message, message_enabled)
            VALUES ($1, $2, TRUE)
            ON CONFLICT (guild_id) DO UPDATE SET message = $2, message_enabled = TRUE
            """,
            ctx.guild.id,
            message,
        )
        invalidate_config(ctx.guild.id)
        await ctx.approve(await ctx.tr("config.vanity.message_set"))

    @vanity_message.command(
        name="enable",
        aliases=["on"],
        description="Enable the custom vanity message.",
    )
    @FakePerms("manage_guild")
    async def vanity_message_enable(
        self,
        ctx: Context,
    ) -> None:
        await self.bot.db.execute(
            """
            INSERT INTO public.vanity_config (guild_id, message_enabled)
            VALUES ($1, TRUE)
            ON CONFLICT (guild_id) DO UPDATE SET message_enabled = TRUE
            """,
            ctx.guild.id,
        )
        invalidate_config(ctx.guild.id)
        await ctx.approve(await ctx.tr("config.vanity.message_enabled"))

    @vanity_message.command(
        name="disable",
        aliases=["off"],
        description="Disable the custom vanity message.",
    )
    @FakePerms("manage_guild")
    async def vanity_message_disable(
        self,
        ctx: Context,
    ) -> None:
        await self.bot.db.execute(
            """
            INSERT INTO public.vanity_config (guild_id, message_enabled)
            VALUES ($1, FALSE)
            ON CONFLICT (guild_id) DO UPDATE SET message_enabled = FALSE
            """,
            ctx.guild.id,
        )
        invalidate_config(ctx.guild.id)
        await ctx.approve(await ctx.tr("config.vanity.message_disabled"))

    @vanity_message.command(
        name="channel", description="Set the channel to send the vanity message to.", brief="#rep"
    )
    @FakePerms("manage_guild")
    async def vanity_message_channel(
        self,
        ctx: Context,
        *,
        channel: discord.TextChannel,
    ) -> None:
        await self.bot.db.execute(
            """
            INSERT INTO public.vanity_config (guild_id, message_channel_id)
            VALUES ($1, $2)
            ON CONFLICT (guild_id) DO UPDATE SET message_channel_id = $2
            """,
            ctx.guild.id,
            channel.id,
        )
        invalidate_config(ctx.guild.id)
        await ctx.approve(
            await ctx.tr("config.vanity.message_channel_set", channel=channel.mention)
        )

    @vanity_message.command(
        name="view",
        aliases=["test"],
        description="View the custom vanity message you've set.",
    )
    @FakePerms("manage_guild")
    async def vanity_message_view(
        self,
        ctx: Context,
    ) -> None:
        msg = await self.bot.db.fetchval(
            "SELECT message FROM public.vanity_config WHERE guild_id = $1",
            ctx.guild.id,
        )
        if not msg:
            return await ctx.warn(await ctx.tr("config.vanity.message_none"))
        await ctx.neutral(await ctx.tr("config.vanity.message_view", message=msg))

    @vanity_message.command(
        name="clear",
        aliases=["remove"],
        description="Clear the custom vanity message.",
    )
    @FakePerms("manage_guild")
    async def vanity_message_clear(
        self,
        ctx: Context,
    ) -> None:
        await self.bot.db.execute(
            "UPDATE public.vanity_config SET message = NULL, message_enabled = FALSE WHERE guild_id = $1",
            ctx.guild.id,
        )
        invalidate_config(ctx.guild.id)
        await ctx.approve(await ctx.tr("config.vanity.message_cleared"))

    @vanity.group(
        name="revoke",
        description="Set a custom message sent when a member stops using the server vanity.",
        invoke_without_command=True,
        brief="we're sorry to see you go {user.mention}, goodbye!",
    )
    @FakePerms("manage_guild")
    async def vanity_revoke(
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
            INSERT INTO public.vanity_config (guild_id, revoke_message, revoke_enabled)
            VALUES ($1, $2, TRUE)
            ON CONFLICT (guild_id) DO UPDATE SET revoke_message = $2, revoke_enabled = TRUE
            """,
            ctx.guild.id,
            message,
        )
        invalidate_config(ctx.guild.id)
        await ctx.approve(await ctx.tr("config.vanity.revoke_set"))

    @vanity_revoke.command(
        name="enable",
        aliases=["on"],
        description="Enable the revoke message.",
    )
    @FakePerms("manage_guild")
    async def vanity_revoke_enable(
        self,
        ctx: Context,
    ) -> None:
        await self.bot.db.execute(
            """
            INSERT INTO public.vanity_config (guild_id, revoke_enabled)
            VALUES ($1, TRUE)
            ON CONFLICT (guild_id) DO UPDATE SET revoke_enabled = TRUE
            """,
            ctx.guild.id,
        )
        invalidate_config(ctx.guild.id)
        await ctx.approve(await ctx.tr("config.vanity.revoke_enabled"))

    @vanity_revoke.command(
        name="disable",
        aliases=["off"],
        description="Disable the revoke message.",
    )
    @FakePerms("manage_guild")
    async def vanity_revoke_disable(
        self,
        ctx: Context,
    ) -> None:
        await self.bot.db.execute(
            """
            INSERT INTO public.vanity_config (guild_id, revoke_enabled)
            VALUES ($1, FALSE)
            ON CONFLICT (guild_id) DO UPDATE SET revoke_enabled = FALSE
            """,
            ctx.guild.id,
        )
        invalidate_config(ctx.guild.id)
        await ctx.approve(await ctx.tr("config.vanity.revoke_disabled"))

    @vanity_revoke.command(
        name="channel", description="Set the channel to send the revoke message to.", brief="#rep"
    )
    @FakePerms("manage_guild")
    async def vanity_revoke_channel(
        self,
        ctx: Context,
        *,
        channel: discord.TextChannel,
    ) -> None:
        await self.bot.db.execute(
            """
            INSERT INTO public.vanity_config (guild_id, revoke_channel_id)
            VALUES ($1, $2)
            ON CONFLICT (guild_id) DO UPDATE SET revoke_channel_id = $2
            """,
            ctx.guild.id,
            channel.id,
        )
        invalidate_config(ctx.guild.id)
        await ctx.approve(await ctx.tr("config.vanity.revoke_channel_set", channel=channel.mention))

    @vanity_revoke.command(
        name="view",
        aliases=["test"],
        description="View the custom revoke message you've set.",
    )
    @FakePerms("manage_guild")
    async def vanity_revoke_view(
        self,
        ctx: Context,
    ) -> None:
        msg = await self.bot.db.fetchval(
            "SELECT revoke_message FROM public.vanity_config WHERE guild_id = $1",
            ctx.guild.id,
        )
        if not msg:
            return await ctx.warn(await ctx.tr("config.vanity.revoke_none"))
        await ctx.neutral(await ctx.tr("config.vanity.revoke_view", message=msg))

    @vanity_revoke.command(
        name="clear",
        aliases=["remove"],
        description="Clear the custom revoke message.",
    )
    @FakePerms("manage_guild")
    async def vanity_revoke_clear(
        self,
        ctx: Context,
    ) -> None:
        await self.bot.db.execute(
            "UPDATE public.vanity_config SET revoke_message = NULL, revoke_enabled = FALSE WHERE guild_id = $1",
            ctx.guild.id,
        )
        invalidate_config(ctx.guild.id)
        await ctx.approve(await ctx.tr("config.vanity.revoke_cleared"))

    @vanity.group(
        name="reward",
        aliases=["role"],
        description="Manage roles given as vanity rewards.",
        invoke_without_command=True,
    )
    @FakePerms("manage_guild")
    async def vanity_reward(
        self,
        ctx: Context,
    ) -> None:
        await ctx.send_help(ctx.command)

    @vanity_reward.command(
        name="add", description="Add a role as a vanity reward.", brief="@supporters"
    )
    @FakePerms("manage_guild")
    async def vanity_reward_add(
        self,
        ctx: Context,
        *,
        role: discord.Role,
    ) -> None:
        if role >= ctx.guild.me.top_role:
            return await ctx.warn(await ctx.tr("config.vanity.role_too_high"))
        if role.managed:
            return await ctx.warn(await ctx.tr("config.vanity.role_managed"))
        if role.permissions.administrator:
            return await ctx.warn(
                f"{role.mention} has the **Administrator** permission, so it can't be a vanity reward."
            )
        if ctx.author.id != ctx.guild.owner_id and role >= ctx.author.top_role:
            return await ctx.warn(
                f"{role.mention} is higher than or equal to your top role, so you can't set it."
            )
        await self.bot.db.execute(
            "INSERT INTO public.vanity_rewards (guild_id, role_id) VALUES ($1, $2) ON CONFLICT DO NOTHING",
            ctx.guild.id,
            role.id,
        )
        await ctx.approve(await ctx.tr("config.vanity.reward_added", role=role.mention))

    @vanity_reward.command(
        name="remove",
        aliases=["delete"],
        description="Remove a role from vanity rewards.",
        brief="@supporters",
    )
    @FakePerms("manage_guild")
    async def vanity_reward_remove(
        self,
        ctx: Context,
        *,
        role: discord.Role,
    ) -> None:
        result = await self.bot.db.execute(
            "DELETE FROM public.vanity_rewards WHERE guild_id = $1 AND role_id = $2",
            ctx.guild.id,
            role.id,
        )
        if result == "DELETE 0":
            return await ctx.warn(await ctx.tr("config.vanity.reward_not_found", role=role.mention))
        await ctx.approve(await ctx.tr("config.vanity.reward_removed", role=role.mention))

    @vanity_reward.command(
        name="view",
        description="View all configured vanity reward roles.",
    )
    @FakePerms("manage_guild")
    async def vanity_reward_view(
        self,
        ctx: Context,
    ) -> None:
        rows = await self.bot.db.fetch(
            "SELECT role_id FROM public.vanity_rewards WHERE guild_id = $1",
            ctx.guild.id,
        )
        if not rows:
            return await ctx.neutral(await ctx.tr("config.vanity.rewards_empty"))
        roles = [f"<@&{r['role_id']}>" for r in rows]
        title = await ctx.tr("config.vanity.rewards_title")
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

    @vanity_reward.command(
        name="clear",
        description="Clear all vanity reward roles.",
    )
    @FakePerms("manage_guild")
    async def vanity_reward_clear(
        self,
        ctx: Context,
    ) -> None:
        await self.bot.db.execute(
            "DELETE FROM public.vanity_rewards WHERE guild_id = $1",
            ctx.guild.id,
        )
        await ctx.approve(await ctx.tr("config.vanity.rewards_cleared"))

    @vanity.group(
        name="ignore",
        aliases=["blacklist", "bl"],
        description="Ignore members or roles from getting vanity rewards.",
        invoke_without_command=True,
    )
    @FakePerms("manage_guild")
    async def vanity_ignore(
        self,
        ctx: Context,
    ) -> None:
        await ctx.send_help(ctx.command)

    @vanity_ignore.group(
        name="user",
        aliases=["member"],
        description="Ignore a member from getting vanity rewards.",
        invoke_without_command=True,
        brief="@zecroyn",
    )
    @FakePerms("manage_guild")
    async def vanity_ignore_user(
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
            "INSERT INTO public.vanity_ignore (guild_id, user_id) VALUES ($1, $2) ON CONFLICT DO NOTHING",
            ctx.guild.id,
            member.id,
        )
        await ctx.approve(await ctx.tr("config.vanity.user_ignored", member=member.mention))

    @vanity_ignore_user.command(
        name="remove",
        aliases=["delete"],
        description="Allow a member to receive vanity rewards again.",
        brief="@zecroyn",
    )
    @FakePerms("manage_guild")
    async def vanity_ignore_user_remove(
        self,
        ctx: Context,
        *,
        member: discord.Member,
    ) -> None:
        result = await self.bot.db.execute(
            "DELETE FROM public.vanity_ignore WHERE guild_id = $1 AND user_id = $2",
            ctx.guild.id,
            member.id,
        )
        if result == "DELETE 0":
            return await ctx.warn(
                await ctx.tr("config.vanity.user_not_ignored", member=member.mention)
            )
        await ctx.approve(await ctx.tr("config.vanity.user_unignored", member=member.mention))

    @vanity_ignore_user.command(
        name="view",
        aliases=["list"],
        description="View all ignored members.",
    )
    @FakePerms("manage_guild")
    async def vanity_ignore_user_view(
        self,
        ctx: Context,
    ) -> None:
        rows = await self.bot.db.fetch(
            "SELECT user_id FROM public.vanity_ignore WHERE guild_id = $1",
            ctx.guild.id,
        )
        if not rows:
            return await ctx.neutral(await ctx.tr("config.vanity.users_ignored_empty"))
        members = [f"<@{r['user_id']}>" for r in rows]
        title = await ctx.tr("config.vanity.users_ignored_title")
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

    @vanity_ignore_user.command(
        name="clear",
        aliases=["reset"],
        description="Clear all ignored members.",
    )
    @FakePerms("manage_guild")
    async def vanity_ignore_user_clear(
        self,
        ctx: Context,
    ) -> None:
        await self.bot.db.execute(
            "DELETE FROM public.vanity_ignore WHERE guild_id = $1",
            ctx.guild.id,
        )
        await ctx.approve(await ctx.tr("config.vanity.users_ignore_cleared"))

    @vanity_ignore.group(
        name="role",
        description="Ignore members with a specific role from getting vanity rewards.",
        invoke_without_command=True,
        brief="@ignored",
    )
    @FakePerms("manage_guild")
    async def vanity_ignore_role(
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
            "INSERT INTO public.vanity_ignore_roles (guild_id, role_id) VALUES ($1, $2) ON CONFLICT DO NOTHING",
            ctx.guild.id,
            role.id,
        )
        await ctx.approve(await ctx.tr("config.vanity.role_ignored", role=role.mention))

    @vanity_ignore_role.command(
        name="remove",
        aliases=["delete"],
        description="Allow members with a role to receive vanity rewards again.",
        brief="@ignored",
    )
    @FakePerms("manage_guild")
    async def vanity_ignore_role_remove(
        self,
        ctx: Context,
        *,
        role: discord.Role,
    ) -> None:
        result = await self.bot.db.execute(
            "DELETE FROM public.vanity_ignore_roles WHERE guild_id = $1 AND role_id = $2",
            ctx.guild.id,
            role.id,
        )
        if result == "DELETE 0":
            return await ctx.warn(await ctx.tr("config.vanity.role_not_ignored", role=role.mention))
        await ctx.approve(await ctx.tr("config.vanity.role_unignored", role=role.mention))

    @vanity_ignore_role.command(
        name="view",
        aliases=["list"],
        description="View all ignored roles.",
    )
    @FakePerms("manage_guild")
    async def vanity_ignore_role_view(
        self,
        ctx: Context,
    ) -> None:
        rows = await self.bot.db.fetch(
            "SELECT role_id FROM public.vanity_ignore_roles WHERE guild_id = $1",
            ctx.guild.id,
        )
        if not rows:
            return await ctx.neutral(await ctx.tr("config.vanity.roles_ignored_empty"))
        roles = [f"<@&{r['role_id']}>" for r in rows]
        title = await ctx.tr("config.vanity.roles_ignored_title")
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

    @vanity_ignore_role.command(
        name="clear",
        aliases=["reset"],
        description="Clear all ignored roles.",
    )
    @FakePerms("manage_guild")
    async def vanity_ignore_role_clear(
        self,
        ctx: Context,
    ) -> None:
        await self.bot.db.execute(
            "DELETE FROM public.vanity_ignore_roles WHERE guild_id = $1",
            ctx.guild.id,
        )
        await ctx.approve(await ctx.tr("config.vanity.roles_ignore_cleared"))
