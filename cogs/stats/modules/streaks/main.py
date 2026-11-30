# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

from typing import Optional

import discord
from discord import (
    Message,
    Embed,
    Role,
    TextChannel,
)
from discord.ext.commands import group

from bot.slug.compat import FakePerms
from bot.slug.compat import Context
from bot.slug.compat import COLORS

from .helpers import fetch_streak_config, utc_today


class StreaksMixin:
    """Commands and listeners for daily message streaks."""

    @group(
        name="streaks",
        invoke_without_command=True,
        description="Track daily message streaks.",
    )
    async def streaks(
        self,
        ctx: Context,
    ):
        config = await fetch_streak_config(self.bot.db, ctx.guild.id)
        member = await self.bot.db.fetchrow(
            """SELECT current_streak, longest_streak, daily_messages,
                      daily_date, restores, unlocked
               FROM statistics.streak_members
               WHERE guild_id = $1 AND user_id = $2""",
            ctx.guild.id,
            ctx.author.id,
        )
        threshold = int(config.daily_threshold) if config else 1
        daily = (
            int(member["daily_messages"]) if member and member["daily_date"] == utc_today() else 0
        )
        embed = Embed(
            title="🔥 Message streaks",
            color=COLORS.NEUTRAL,
            description=(
                f"> **Status:** {'Enabled' if config and config.enabled else 'Disabled'}\n"
                f"> **Your streak:** {int(member['current_streak']) if member else 0} days\n"
                f"> **Longest:** {int(member['longest_streak']) if member else 0} days\n"
                f"> **Today:** {daily}/{threshold} messages\n"
                f"> **Restores:** {int(member['restores']) if member else 0}\n"
                f"> **Unlocked:** {'Yes' if member and member['unlocked'] else 'No'}"
            ),
        )
        await ctx.send(embed=embed)

    @streaks.command(
        name="toggle",
        description="Enable or disable streaks.",
    )
    @FakePerms("manage_guild")
    async def streaks_toggle(
        self,
        ctx: Context,
    ):
        enabled = await self.bot.db.fetchval(
            """INSERT INTO statistics.streak_configs (guild_id, enabled)
               VALUES ($1, TRUE)
               ON CONFLICT (guild_id) DO UPDATE
               SET enabled = NOT statistics.streak_configs.enabled
               RETURNING enabled""",
            ctx.guild.id,
        )
        await ctx.approve(f"Message streaks are now **{'enabled' if enabled else 'disabled'}**.")

    @streaks.command(
        name="threshold",
        description="Set the daily message threshold.",
        brief="1",
    )
    @FakePerms("manage_guild")
    async def streaks_threshold(
        self,
        ctx: Context,
        amount: int,
    ):
        if not 1 <= amount <= 100:
            return await ctx.warn("The threshold must be between 1 and 100.")
        config = await fetch_streak_config(self.bot.db, ctx.guild.id)
        if config and config.unlock_requirement and amount >= int(config.unlock_requirement):
            return await ctx.warn("The threshold must be lower than the unlock requirement.")
        await self.bot.db.execute(
            """INSERT INTO statistics.streak_configs (guild_id, daily_threshold)
               VALUES ($1, $2) ON CONFLICT (guild_id) DO UPDATE
               SET daily_threshold = $2""",
            ctx.guild.id,
            amount,
        )
        await ctx.approve(f"The daily threshold is now **{amount} messages**.")

    @streaks.command(
        name="unlock",
        description="Set the streak unlock requirement.",
        brief="1",
    )
    @FakePerms("manage_guild")
    async def streaks_unlock(
        self,
        ctx: Context,
        amount: int,
    ):
        if not 0 <= amount <= 10000:
            return await ctx.warn("The unlock requirement must be between 0 and 10,000.")
        config = await fetch_streak_config(self.bot.db, ctx.guild.id)
        threshold = int(config.daily_threshold) if config else 1
        if amount and amount <= threshold:
            return await ctx.warn("The unlock requirement must exceed the daily threshold.")
        await self.bot.db.execute(
            """INSERT INTO statistics.streak_configs
                   (guild_id, unlock_requirement)
               VALUES ($1, $2) ON CONFLICT (guild_id) DO UPDATE
               SET unlock_requirement = $2""",
            ctx.guild.id,
            amount,
        )
        if amount == 0:
            await self.bot.db.execute(
                """UPDATE statistics.streak_members SET unlocked = TRUE
                   WHERE guild_id = $1""",
                ctx.guild.id,
            )
        await ctx.approve(
            "The unlock requirement is "
            + ("**disabled**." if amount == 0 else f"**{amount} messages**.")
        )

    @streaks.command(
        name="mode",
        description="Set the streak message mode.",
        brief="current",
    )
    @FakePerms("manage_guild")
    async def streaks_mode(
        self,
        ctx: Context,
        mode: str,
    ):
        mode = mode.lower()
        if mode not in {"current", "dm", "channel", "none"}:
            return await ctx.warn("Choose `current`, `dm`, `channel`, or `none`.")
        await self.bot.db.execute(
            """INSERT INTO statistics.streak_configs (guild_id, message_mode)
               VALUES ($1, $2) ON CONFLICT (guild_id) DO UPDATE
               SET message_mode = $2""",
            ctx.guild.id,
            mode,
        )
        await ctx.approve(f"Streak message mode is now **{mode}**.")

    @streaks.command(
        name="channel",
        description="Set the announcement channel.",
        brief="#roles",
    )
    @FakePerms("manage_guild")
    async def streaks_channel(
        self,
        ctx: Context,
        channel: Optional[TextChannel] = None,
    ):
        await self.bot.db.execute(
            """INSERT INTO statistics.streak_configs
                   (guild_id, announcement_channel_id)
               VALUES ($1, $2) ON CONFLICT (guild_id) DO UPDATE
               SET announcement_channel_id = $2""",
            ctx.guild.id,
            channel.id if channel else None,
        )
        await ctx.approve(
            f"Streak announcements will be sent in {channel.mention}."
            if channel
            else "The streak announcement channel was cleared."
        )

    @streaks.group(
        name="message",
        description="Customize the streak continued message using an embed script.",
        brief="{embed}$v{description: hi {user.mention}}",
        invoke_without_command=True,
    )
    @FakePerms("manage_guild")
    async def streaks_message(
        self,
        ctx: Context,
        *,
        code: str = None,
    ):
        if ctx.invoked_subcommand is not None:
            return
        if code is None:
            return await ctx.send_help(ctx.command)

        from bot.slug.parser.TagScript.converters.converter import EmbedConverter

        try:
            response = await EmbedConverter().convert(ctx, code)
        except Exception as e:
            return await ctx.warn(f"Invalid embed script: {e}")
        if response.view:
            for child in response.view.children:
                if not (
                    isinstance(child, discord.ui.Button) and child.style == discord.ButtonStyle.link
                ):
                    return await ctx.warn("Only link buttons are allowed in the streak message.")

        await self.bot.db.execute(
            """INSERT INTO statistics.streak_configs (guild_id, embed_code)
               VALUES ($1, $2) ON CONFLICT (guild_id) DO UPDATE
               SET embed_code = $2""",
            ctx.guild.id,
            code,
        )
        await ctx.approve("The streak message has been updated.")

    @streaks_message.command(
        name="view",
        description="View the current streak message script.",
    )
    @FakePerms("manage_guild")
    async def streaks_message_view(self, ctx: Context):
        config = await fetch_streak_config(self.bot.db, ctx.guild.id)
        if not config or not config.embed_code:
            return await ctx.neutral("No custom streak message is set. Using the default.")
        await ctx.send(f"```\n{config.embed_code}\n```")

    @streaks_message.command(
        name="reset",
        aliases=["remove", "clear"],
        description="Reset the streak message back to the default.",
    )
    @FakePerms("manage_guild")
    async def streaks_message_reset(self, ctx: Context):
        await self.bot.db.execute(
            "UPDATE statistics.streak_configs SET embed_code = NULL WHERE guild_id = $1",
            ctx.guild.id,
        )
        await ctx.approve("The streak message was reset to the default.")

    @streaks.group(
        name="reward",
        description="Manage milestone roles.",
        invoke_without_command=True,
    )
    @FakePerms("manage_guild")
    async def streaks_reward(
        self,
        ctx: Context,
    ):
        rows = await self.bot.db.fetch(
            """SELECT days, role_id FROM statistics.streak_rewards
               WHERE guild_id = $1 ORDER BY days""",
            ctx.guild.id,
        )
        if not rows:
            return await ctx.warn("No milestone roles are configured.")
        await ctx.send(
            embed=Embed(
                title="🔥 Streak rewards",
                color=COLORS.NEUTRAL,
                description="\n".join(
                    f"**{int(row['days'])} days:** <@&{int(row['role_id'])}>" for row in rows
                ),
            )
        )

    @streaks_reward.command(
        name="add",
        description="Add a milestone role.",
        brief="1 @role",
    )
    @FakePerms("manage_guild")
    async def streaks_reward_add(
        self,
        ctx: Context,
        days: int,
        role: Role,
    ):
        if days < 1:
            return await ctx.warn("Milestone days must be greater than zero.")

        if role >= ctx.author.top_role and ctx.author != ctx.guild.owner:
            return await ctx.warn("You cannot add a role that is higher or equal to your top role.")
        if role >= ctx.guild.me.top_role:
            return await ctx.warn(
                "I cannot assign this role because it is higher or equal to my top role."
            )
        if role.is_bot_managed() or role.is_integration() or role.is_premium_subscriber():
            return await ctx.warn("You cannot use a managed role for streak rewards.")
        if role.permissions.administrator:
            return await ctx.warn(
                "You cannot use a role with Administrator permissions for streak rewards."
            )
        count = int(
            await self.bot.db.fetchval(
                "SELECT COUNT(*) FROM statistics.streak_rewards WHERE guild_id = $1",
                ctx.guild.id,
            )
        )
        exists = await self.bot.db.fetchval(
            """SELECT 1 FROM statistics.streak_rewards
               WHERE guild_id = $1 AND days = $2""",
            ctx.guild.id,
            days,
        )
        if count >= 20 and not exists:
            return await ctx.warn("You can configure up to 20 milestone roles.")
        await self.bot.db.execute(
            """INSERT INTO statistics.streak_rewards (guild_id, days, role_id)
               VALUES ($1, $2, $3) ON CONFLICT (guild_id, days) DO UPDATE
               SET role_id = $3""",
            ctx.guild.id,
            days,
            role.id,
        )
        await ctx.approve(f"{role.mention} will be awarded at **{days} days**.")

    @streaks_reward.command(
        name="remove",
        description="Remove a milestone role.",
        brief="1",
    )
    @FakePerms("manage_guild")
    async def streaks_reward_remove(
        self,
        ctx: Context,
        days: int,
    ):
        removed = await self.bot.db.fetchval(
            """DELETE FROM statistics.streak_rewards
               WHERE guild_id = $1 AND days = $2 RETURNING role_id""",
            ctx.guild.id,
            days,
        )
        if not removed:
            return await ctx.warn(f"No reward exists for **{days} days**.")
        await ctx.approve(f"The **{days}-day** reward was removed.")

    @streaks.command(
        name="leaderboard",
        aliases=["lb"],
        description="Show the streak leaderboard.",
    )
    async def streaks_leaderboard(
        self,
        ctx: Context,
    ):
        rows = await self.bot.db.fetch(
            """SELECT user_id, current_streak FROM statistics.streak_members
               WHERE guild_id = $1 AND current_streak > 0
                 AND last_qualified >= CURRENT_DATE - 1
               ORDER BY current_streak DESC, longest_streak DESC LIMIT 10""",
            ctx.guild.id,
        )
        if not rows:
            return await ctx.warn("There are no active streaks in this server.")
        await ctx.send(
            embed=Embed(
                title="🔥 Streak leaderboard",
                color=COLORS.NEUTRAL,
                description="\n".join(
                    f"`{index:>2}.` <@{int(row['user_id'])}> — "
                    f"**{int(row['current_streak'])} days**"
                    for index, row in enumerate(rows, 1)
                ),
            )
        )

    @streaks.command(
        name="claim",
        description="Claim monthly restore tokens.",
    )
    async def streaks_claim(
        self,
        ctx: Context,
    ):
        row = await self.bot.db.fetchrow(
            """INSERT INTO statistics.streak_members
                   (guild_id, user_id, restores, last_claim_month)
               VALUES ($1, $2, 2, DATE_TRUNC('month', CURRENT_DATE)::date)
               ON CONFLICT (guild_id, user_id) DO UPDATE SET
                   restores = 2,
                   last_claim_month = DATE_TRUNC('month', CURRENT_DATE)::date
               WHERE statistics.streak_members.last_claim_month IS NULL
                  OR statistics.streak_members.last_claim_month
                     < DATE_TRUNC('month', CURRENT_DATE)::date
               RETURNING restores""",
            ctx.guild.id,
            ctx.author.id,
        )
        if not row:
            return await ctx.warn("You already claimed this month's restore tokens.")
        await ctx.approve("You claimed **2 restore tokens**.")

    @streaks.command(
        name="restore",
        description="Restore a broken streak.",
    )
    async def streaks_restore(
        self,
        ctx: Context,
    ):
        row = await self.bot.db.fetchrow(
            """UPDATE statistics.streak_members SET
                   restores = restores - 1,
                   last_qualified = CURRENT_DATE - 1
               WHERE guild_id = $1 AND user_id = $2
                 AND restores > 0 AND current_streak > 0
                 AND last_qualified < CURRENT_DATE - 1
               RETURNING current_streak, restores""",
            ctx.guild.id,
            ctx.author.id,
        )
        if not row:
            return await ctx.warn(
                "You need a broken streak and a restore token to use this command."
            )
        await ctx.approve(
            f"Your **{int(row['current_streak'])}-day streak** was restored. "
            f"You have **{int(row['restores'])}** token(s) left."
        )
