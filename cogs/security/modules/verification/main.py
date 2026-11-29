# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

from cogs.security.modules._header import *  # noqa: F401,F403
from cogs.security.modules._base.main import antinuke_admin
from cogs.security.modules.verification.views import VerifyButton


class VerificationMixin(MixinMeta):
    async def cog_load(self) -> None:
        self.bot.add_view(VerifyButton())

    @group(
        name="verification",
        aliases=["verify"],
        description="View the verification configuration for this server.",
        brief="",
        invoke_without_command=True,
    )
    @antinuke_admin()
    async def verification(self, ctx: Context) -> None:
        await ctx.invoke(self.verification_config)

    @verification.command(
        name="enable",
        description="Enable the verification system.",
        brief="",
    )
    @antinuke_admin()
    async def verification_enable(self, ctx: Context) -> None:
        await self.bot.db.execute(
            """
            INSERT INTO public.verification_config (guild_id, enabled)
            VALUES ($1, TRUE)
            ON CONFLICT (guild_id) DO UPDATE
                SET enabled = TRUE
            """,
            ctx.guild.id,
        )
        await ctx.approve("Verification has been **enabled**.")

    @verification.command(
        name="disable",
        description="Disable the verification system.",
        brief="",
    )
    @antinuke_admin()
    async def verification_disable(self, ctx: Context) -> None:
        await self.bot.db.execute(
            """
            INSERT INTO public.verification_config (guild_id, enabled)
            VALUES ($1, FALSE)
            ON CONFLICT (guild_id) DO UPDATE
                SET enabled = FALSE
            """,
            ctx.guild.id,
        )
        await ctx.approve("Verification has been **disabled**.")

    @verification.command(
        name="mode",
        description="Set the verification mode.",
        brief="button",
    )
    @antinuke_admin()
    async def verification_mode(
        self,
        ctx: Context,
        mode: Literal["button"],
    ) -> None:
        await self.bot.db.execute(
            """
            INSERT INTO public.verification_config (guild_id, mode)
            VALUES ($1, $2)
            ON CONFLICT (guild_id) DO UPDATE
                SET mode = $2
            """,
            ctx.guild.id,
            mode,
        )
        await ctx.approve(f"Verification mode set to **{mode}**.")

    @verification.command(
        name="role",
        description="Set the member role granted on verification.",
        brief="@Members",
    )
    @antinuke_admin()
    async def verification_role(
        self,
        ctx: Context,
        role: Role,
    ) -> None:
        if role >= ctx.guild.me.top_role:
            return await ctx.warn(f"{role.mention} is higher than my highest role.")
        if role.managed:
            return await ctx.warn(f"{role.mention} is managed by an integration and can't be used.")
        if role.permissions.administrator:
            return await ctx.warn(
                f"{role.mention} has the **Administrator** permission, so it can't be the verification member role."
            )
        if ctx.author.id != ctx.guild.owner_id and role >= ctx.author.top_role:
            return await ctx.warn(
                f"{role.mention} is higher than or equal to your top role, so you can't set it."
            )
        await self.bot.db.execute(
            """
            INSERT INTO public.verification_config (guild_id, member_role_id)
            VALUES ($1, $2)
            ON CONFLICT (guild_id) DO UPDATE
                SET member_role_id = $2
            """,
            ctx.guild.id,
            role.id,
        )
        await ctx.approve(f"Member role set to {role.mention}.")

    @verification.command(
        name="quarantine",
        description="Set the quarantine role removed on verification.",
        brief="@Quarantined",
    )
    @antinuke_admin()
    async def verification_quarantine(
        self,
        ctx: Context,
        role: Role,
    ) -> None:
        await self.bot.db.execute(
            """
            INSERT INTO public.verification_config (guild_id, quarantine_role_id)
            VALUES ($1, $2)
            ON CONFLICT (guild_id) DO UPDATE
                SET quarantine_role_id = $2
            """,
            ctx.guild.id,
            role.id,
        )
        await ctx.approve(f"Quarantine role set to {role.mention}.")

    @verification.command(
        name="logchannel",
        description="Set the channel where verification events are logged.",
        brief="#verification-logs",
    )
    @antinuke_admin()
    async def verification_logchannel(
        self,
        ctx: Context,
        channel: TextChannel,
    ) -> None:
        await self.bot.db.execute(
            """
            INSERT INTO public.verification_config (guild_id, log_channel_id)
            VALUES ($1, $2)
            ON CONFLICT (guild_id) DO UPDATE
                SET log_channel_id = $2
            """,
            ctx.guild.id,
            channel.id,
        )
        await ctx.approve(f"Log channel set to {channel.mention}.")

    @verification.command(
        name="config",
        description="View the current verification configuration.",
        brief="",
    )
    @antinuke_admin()
    async def verification_config(self, ctx: Context) -> None:
        cfg = await self.bot.db.fetchrow(
            "SELECT * FROM public.verification_config WHERE guild_id = $1",
            ctx.guild.id,
        )

        embed = Embed(color=COLORS.NEUTRAL)
        embed.set_author(
            name="Verification settings",
            icon_url=ctx.guild.icon.url if ctx.guild.icon else None,
        )

        if not cfg:
            embed.description = (
                "No verification configuration found. Use `verification enable` to get started."
            )
            return await ctx.send(embed=embed)

        enabled = cfg["enabled"]
        mode = cfg["mode"] or "button"
        member_role = ctx.guild.get_role(cfg["member_role_id"]) if cfg["member_role_id"] else None
        quarantine_role = (
            ctx.guild.get_role(cfg["quarantine_role_id"]) if cfg["quarantine_role_id"] else None
        )
        log_channel = (
            ctx.guild.get_channel(cfg["log_channel_id"]) if cfg["log_channel_id"] else None
        )

        status = (
            f"{EMOJIS.CONTEXT.APPROVE} Enabled" if enabled else f"{EMOJIS.CONTEXT.DENY} Disabled"
        )

        embed.add_field(name="Status", value=status, inline=True)
        embed.add_field(name="Mode", value=mode.title(), inline=True)
        embed.add_field(
            name="Member Role",
            value=member_role.mention if member_role else "Not set",
            inline=True,
        )
        embed.add_field(
            name="Quarantine Role",
            value=quarantine_role.mention if quarantine_role else "Not set",
            inline=True,
        )
        embed.add_field(
            name="Log Channel",
            value=log_channel.mention if log_channel else "Not set",
            inline=True,
        )

        await ctx.send(embed=embed)
