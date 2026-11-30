# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

from cogs.setup.modules._header import *
from cogs.setup.modules.ticket._base import BaseTicketMixin


class TicketProfilesMixin(BaseTicketMixin):
    # ── profile (self-management) ─────────────────────────────────────────────

    @BaseTicketMixin.ticket.group(
        name="profile",
        description="View or edit your own ticket staff profile.",
        invoke_without_command=True,
    )
    @ticket_support()
    async def ticket_profile(self, ctx: Context):
        """Show your own profile, creating it if it does not exist."""
        row = await self.bot.db.fetchrow(
            "SELECT * FROM tickets.profiles WHERE guild_id = $1 AND user_id = $2",
            ctx.guild.id,
            ctx.author.id,
        )
        if not row:
            await self.bot.db.execute(
                "INSERT INTO tickets.profiles (guild_id, user_id) VALUES ($1, $2) ON CONFLICT (guild_id, user_id) DO NOTHING",
                ctx.guild.id,
                ctx.author.id,
            )
            row = await self.bot.db.fetchrow(
                "SELECT * FROM tickets.profiles WHERE guild_id = $1 AND user_id = $2",
                ctx.guild.id,
                ctx.author.id,
            )
        if not row:
            return await ctx.neutral("Could not load your ticket profile.")
        not_set = "*not set*"
        embed = discord.Embed(
            title=f"Ticket Profile — {ctx.author.display_name}",
            color=COLORS.NEUTRAL,
        )
        embed.add_field(name="Enabled", value="Yes" if row["enabled"] else "No", inline=True)
        embed.add_field(
            name="Claim Category",
            value=f"<#{row['claim_category_id']}>" if row.get("claim_category_id") else not_set,
            inline=True,
        )
        embed.add_field(
            name="Rename Template",
            value=f"`{row['claim_rename_template']}`"
            if row.get("claim_rename_template")
            else not_set,
            inline=True,
        )
        embed.add_field(
            name="Claim Message",
            value=f"`{row['claim_message'][:80]}...`"
            if row.get("claim_message") and len(row["claim_message"]) > 80
            else (f"`{row['claim_message']}`" if row.get("claim_message") else not_set),
            inline=False,
        )
        embed.set_thumbnail(url=ctx.author.display_avatar.url)
        await ctx.send(embed=embed)

    @ticket_profile.group(
        name="set",
        description="Set your profile overrides.",
        invoke_without_command=True,
    )
    @ticket_support()
    async def ticket_profile_set(self, ctx: Context):
        await ctx.send_help(ctx.command)

    @ticket_profile_set.command(
        name="category",
        description="Set your personal claim category override.",
        brief="My Claimed Tickets",
    )
    @ticket_support()
    async def ticket_profile_set_category(self, ctx: Context, *, category: discord.CategoryChannel):
        await self.bot.db.execute(
            """INSERT INTO tickets.profiles (guild_id, user_id, claim_category_id)
               VALUES ($1, $2, $3)
               ON CONFLICT (guild_id, user_id)
               DO UPDATE SET claim_category_id = EXCLUDED.claim_category_id""",
            ctx.guild.id,
            ctx.author.id,
            category.id,
        )
        await ctx.approve(f"Your claim category set to **{category.name}**.")

    @ticket_profile_set.command(
        name="rename",
        description="Set your personal claim rename template.",
        brief="claimed-{user}",
    )
    @ticket_support()
    async def ticket_profile_set_rename(self, ctx: Context, *, template: str):
        await self.bot.db.execute(
            """INSERT INTO tickets.profiles (guild_id, user_id, claim_rename_template)
               VALUES ($1, $2, $3)
               ON CONFLICT (guild_id, user_id)
               DO UPDATE SET claim_rename_template = EXCLUDED.claim_rename_template""",
            ctx.guild.id,
            ctx.author.id,
            template,
        )
        await ctx.approve(f"Your claim rename template set to `{template}`.")

    @ticket_profile_set.command(
        name="message",
        description="Set your personal claim message override.",
        brief="{embed}$v{description: I've claimed this ticket.}",
    )
    @ticket_support()
    async def ticket_profile_set_message(self, ctx: Context, *, code: str):
        await self.bot.db.execute(
            """INSERT INTO tickets.profiles (guild_id, user_id, claim_message)
               VALUES ($1, $2, $3)
               ON CONFLICT (guild_id, user_id)
               DO UPDATE SET claim_message = EXCLUDED.claim_message""",
            ctx.guild.id,
            ctx.author.id,
            code,
        )
        await ctx.approve("Your claim message override saved.")

    @ticket_profile.command(
        name="clear",
        description="Reset all your profile overrides.",
    )
    @ticket_support()
    async def ticket_profile_clear(self, ctx: Context):
        await self.bot.db.execute(
            """INSERT INTO tickets.profiles (guild_id, user_id, claim_category_id, claim_rename_template, claim_message)
               VALUES ($1, $2, NULL, NULL, NULL)
               ON CONFLICT (guild_id, user_id)
               DO UPDATE SET claim_category_id = NULL, claim_rename_template = NULL, claim_message = NULL""",
            ctx.guild.id,
            ctx.author.id,
        )
        await ctx.approve("Your profile overrides have been cleared.")

    @ticket_profile.command(
        name="enable",
        description="Enable your ticket staff profile.",
    )
    @ticket_support()
    async def ticket_profile_enable(self, ctx: Context):
        await self.bot.db.execute(
            """INSERT INTO tickets.profiles (guild_id, user_id, enabled)
               VALUES ($1, $2, TRUE)
               ON CONFLICT (guild_id, user_id)
               DO UPDATE SET enabled = TRUE""",
            ctx.guild.id,
            ctx.author.id,
        )
        await ctx.approve("Your profile is now **enabled**.")

    @ticket_profile.command(
        name="disable",
        description="Disable your ticket staff profile.",
    )
    @ticket_support()
    async def ticket_profile_disable(self, ctx: Context):
        await self.bot.db.execute(
            """INSERT INTO tickets.profiles (guild_id, user_id, enabled)
               VALUES ($1, $2, FALSE)
               ON CONFLICT (guild_id, user_id)
               DO UPDATE SET enabled = FALSE""",
            ctx.guild.id,
            ctx.author.id,
        )
        await ctx.approve("Your profile is now **disabled**.")

    # ── profiles (admin management) ───────────────────────────────────────────

    @BaseTicketMixin.ticket.group(
        name="profiles",
        description="Admin: manage ticket staff profiles.",
        invoke_without_command=True,
    )
    @FakePerms("manage_guild")
    async def ticket_profiles(self, ctx: Context):
        await ctx.send_help(ctx.command)

    @ticket_profiles.command(
        name="list",
        description="List all staff profiles in this server.",
    )
    @FakePerms("manage_guild")
    async def ticket_profiles_list(self, ctx: Context):
        rows = await self.bot.db.fetch(
            "SELECT user_id, enabled, claim_category_id, claim_rename_template FROM tickets.profiles WHERE guild_id = $1 ORDER BY user_id",
            ctx.guild.id,
        )
        if not rows:
            return await ctx.neutral("No profiles found in this server.")
        lines = []
        for row in rows:
            member = ctx.guild.get_member(row["user_id"])
            name = member.display_name if member else f"<@{row['user_id']}>"
            state = "✅" if row["enabled"] else "❌"
            extras = []
            if row.get("claim_category_id"):
                extras.append(f"cat: <#{row['claim_category_id']}>")
            if row.get("claim_rename_template"):
                extras.append(f"rename: `{row['claim_rename_template']}`")
            extra_str = f" — {', '.join(extras)}" if extras else ""
            lines.append(f"{state} **{name}**{extra_str}")
        embed = discord.Embed(
            title="Ticket Staff Profiles",
            description="\n".join(lines),
            color=COLORS.NEUTRAL,
        )
        await ctx.send(embed=embed)

    @ticket_profiles.command(
        name="view",
        description="View a specific user's ticket profile.",
        brief="@wanderer",
    )
    @FakePerms("manage_guild")
    async def ticket_profiles_view(self, ctx: Context, user: discord.Member):
        row = await self.bot.db.fetchrow(
            "SELECT * FROM tickets.profiles WHERE guild_id = $1 AND user_id = $2",
            ctx.guild.id,
            user.id,
        )
        if not row:
            return await ctx.neutral(f"{user.mention} has no ticket profile.")
        not_set = "*not set*"
        embed = discord.Embed(
            title=f"Ticket Profile — {user.display_name}",
            color=COLORS.NEUTRAL,
        )
        embed.add_field(name="Enabled", value="Yes" if row["enabled"] else "No", inline=True)
        embed.add_field(
            name="Claim Category",
            value=f"<#{row['claim_category_id']}>" if row.get("claim_category_id") else not_set,
            inline=True,
        )
        embed.add_field(
            name="Rename Template",
            value=f"`{row['claim_rename_template']}`"
            if row.get("claim_rename_template")
            else not_set,
            inline=True,
        )
        embed.add_field(
            name="Claim Message",
            value=f"`{row['claim_message'][:80]}...`"
            if row.get("claim_message") and len(row["claim_message"]) > 80
            else (f"`{row['claim_message']}`" if row.get("claim_message") else not_set),
            inline=False,
        )
        embed.set_thumbnail(url=user.display_avatar.url)
        await ctx.send(embed=embed)

    @ticket_profiles.command(
        name="enable",
        description="Enable a user's ticket profile.",
        brief="@wanderer",
    )
    @FakePerms("manage_guild")
    async def ticket_profiles_enable(self, ctx: Context, user: discord.Member):
        await self.bot.db.execute(
            """INSERT INTO tickets.profiles (guild_id, user_id, enabled)
               VALUES ($1, $2, TRUE)
               ON CONFLICT (guild_id, user_id)
               DO UPDATE SET enabled = TRUE""",
            ctx.guild.id,
            user.id,
        )
        await ctx.approve(f"Profile for {user.mention} **enabled**.")

    @ticket_profiles.command(
        name="disable",
        description="Disable a user's ticket profile.",
        brief="@wanderer",
    )
    @FakePerms("manage_guild")
    async def ticket_profiles_disable(self, ctx: Context, user: discord.Member):
        await self.bot.db.execute(
            """INSERT INTO tickets.profiles (guild_id, user_id, enabled)
               VALUES ($1, $2, FALSE)
               ON CONFLICT (guild_id, user_id)
               DO UPDATE SET enabled = FALSE""",
            ctx.guild.id,
            user.id,
        )
        await ctx.approve(f"Profile for {user.mention} **disabled**.")

    @ticket_profiles.command(
        name="clear",
        description="Clear all profile overrides for a user.",
        brief="@wanderer",
    )
    @FakePerms("manage_guild")
    async def ticket_profiles_clear(self, ctx: Context, user: discord.Member):
        await self.bot.db.execute(
            """INSERT INTO tickets.profiles (guild_id, user_id, claim_category_id, claim_rename_template, claim_message)
               VALUES ($1, $2, NULL, NULL, NULL)
               ON CONFLICT (guild_id, user_id)
               DO UPDATE SET claim_category_id = NULL, claim_rename_template = NULL, claim_message = NULL""",
            ctx.guild.id,
            user.id,
        )
        await ctx.approve(f"Profile overrides for {user.mention} cleared.")

    @ticket_profiles.command(
        name="toggle",
        description="Toggle server-wide profiles feature on or off.",
    )
    @FakePerms("manage_guild")
    async def ticket_profiles_toggle(self, ctx: Context):
        current = await self.bot.db.fetchval(
            "SELECT profiles_enabled FROM tickets.config WHERE guild_id = $1",
            ctx.guild.id,
        )
        if current is None:
            current = True
        new_val = not current
        await self.bot.db.execute(
            """INSERT INTO tickets.config (guild_id, profiles_enabled)
               VALUES ($1, $2)
               ON CONFLICT (guild_id)
               DO UPDATE SET profiles_enabled = EXCLUDED.profiles_enabled""",
            ctx.guild.id,
            new_val,
        )
        state = "enabled" if new_val else "disabled"
        await ctx.approve(f"Server-wide ticket profiles **{state}**.")
