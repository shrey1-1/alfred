# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

import asyncio

from bot.slug.compat import log_case
from cogs.security.modules._base.main import antinuke_admin
from cogs.security.modules._header import *  # noqa: F401,F403
from datetime import timedelta
from discord.ext.commands import parameter
from bot.slug.compat import Duration
from bot.slug.compat import human_timedelta


class QuarantineMixin(MixinMeta):
    @group(
        name="quarantine",
        description="Quarantine management.",
        brief="",
        invoke_without_command=True,
    )
    @antinuke_admin()
    async def quarantine(
        self,
        ctx: Context,
        member: Member,
        duration: Optional[timedelta] = parameter(
            converter=Duration(
                min=timedelta(seconds=60),
                max=timedelta(days=365),
                backtrack=True,
            ),
            default=None,
        ),
        *,
        reason: Optional[str] = None,
    ) -> None:
        cfg = await self.bot.db.fetchrow(
            "SELECT role_id FROM public.quarantine_config WHERE guild_id = $1",
            ctx.guild.id,
        )
        if not cfg:
            return await ctx.warn("Run `quarantine setup @role` first.")

        quarantine_role = ctx.guild.get_role(cfg["role_id"])
        if not quarantine_role:
            return await ctx.warn(
                "The configured quarantine role no longer exists. Run `quarantine setup @role` again."
            )
        if quarantine_role.permissions.administrator:
            return await ctx.warn(
                f"The configured quarantine role {quarantine_role.mention} now has the **Administrator** permission and can't be granted. Run `quarantine setup @role` again with a safe role."
            )

        saved_roles = [r.id for r in member.roles if not r.managed and r != ctx.guild.default_role]

        with suppress(HTTPException):
            await member.remove_roles(
                *[ctx.guild.get_role(rid) for rid in saved_roles if ctx.guild.get_role(rid)],
                reason=f"Quarantined by {ctx.author} — {reason or 'No reason provided'}",
            )

        with suppress(HTTPException):
            await member.add_roles(
                quarantine_role,
                reason=f"Quarantined by {ctx.author} — {reason or 'No reason provided'}",
            )

        await self.bot.db.execute(
            """
            INSERT INTO public.quarantined_members
                (guild_id, user_id, moderator_id, reason, saved_roles)
            VALUES ($1, $2, $3, $4, $5)
            ON CONFLICT (guild_id, user_id) DO UPDATE
                SET moderator_id = EXCLUDED.moderator_id,
                    reason       = EXCLUDED.reason,
                    saved_roles  = EXCLUDED.saved_roles,
                    quarantined_at = NOW()
            """,
            ctx.guild.id,
            member.id,
            ctx.author.id,
            reason,
            saved_roles,
        )

        reason_text = f" — {reason}" if reason else ""
        case_id = await log_case(
            self.bot,
            ctx.guild.id,
            ctx.author.id,
            member.id,
            "quarantine",
            reason or "No reason provided",
            duration=human_timedelta(duration) if duration else None,
        )

        if duration:
            expires = discord.utils.utcnow() + duration
            await self.bot.db.execute(
                """INSERT INTO mod.tempquarantine (guild_id, user_id, moderator_id, reason, expires_at) VALUES ($1, $2, $3, $4, $5) ON CONFLICT (guild_id, user_id) DO UPDATE SET moderator_id = EXCLUDED.moderator_id, reason = EXCLUDED.reason, expires_at = EXCLUDED.expires_at""",
                ctx.guild.id,
                member.id,
                ctx.author.id,
                reason or "No reason provided",
                expires,
            )
        await ctx.approve(f"{member.mention} has been quarantined{reason_text} (Case #{case_id}).")

    @quarantine.command(
        name="setup",
        description="Set the quarantine role for this server.",
        brief="@Quarantined",
    )
    @fakePerms("manage_guild")
    async def quarantine_setup(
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
                f"{role.mention} has the **Administrator** permission, so it can't be the quarantine role."
            )
        if ctx.author.id != ctx.guild.owner_id and role >= ctx.author.top_role:
            return await ctx.warn(
                f"{role.mention} is higher than or equal to your top role, so you can't set it."
            )
        await self.bot.db.execute(
            """
            INSERT INTO public.quarantine_config (guild_id, role_id)
            VALUES ($1, $2)
            ON CONFLICT (guild_id) DO UPDATE
                SET role_id = $2
            """,
            ctx.guild.id,
            role.id,
        )

        deny = discord.PermissionOverwrite(view_channel=False)
        channels = [ch for ch in ctx.guild.channels if not isinstance(ch, discord.CategoryChannel)]
        msg = await ctx.neutral(
            f"Quarantine role set to {role.mention}. "
            f"Applying channel restrictions to **{len(channels)}** channels…"
        )
        failed = 0
        for ch in channels:
            try:
                await ch.set_permissions(
                    role,
                    overwrite=deny,
                    reason=f"Quarantine setup by {ctx.author}",
                )
                await asyncio.sleep(0.3)
            except (discord.Forbidden, discord.HTTPException):
                failed += 1

        note = f" ({failed} channels skipped — missing permissions)" if failed else ""
        with suppress(discord.HTTPException):
            await msg.edit(
                content=None,
                embed=discord.Embed(
                    description=(
                        f"{EMOJIS.CONTEXT.APPROVE} Quarantine role set to {role.mention}. "
                        f"Restrictions applied to **{len(channels) - failed}** channels{note}."
                    ),
                    color=COLORS.APPROVE,
                ),
            )

    @quarantine.command(
        name="remove",
        aliases=["unquarantine"],
        description="Remove a member from quarantine.",
        brief="@member",
    )
    @antinuke_admin()
    async def quarantine_remove(
        self,
        ctx: Context,
        member: Member,
    ) -> None:
        row = await self.bot.db.fetchrow(
            "SELECT role_id FROM public.quarantine_config WHERE guild_id = $1",
            ctx.guild.id,
        )
        qrow = await self.bot.db.fetchrow(
            "SELECT saved_roles FROM public.quarantined_members WHERE guild_id = $1 AND user_id = $2",
            ctx.guild.id,
            member.id,
        )
        if not qrow:
            return await ctx.warn(f"{member.mention} is not quarantined.")

        if row:
            quarantine_role = ctx.guild.get_role(row["role_id"])
            if quarantine_role and quarantine_role in member.roles:
                with suppress(HTTPException):
                    await member.remove_roles(
                        quarantine_role, reason=f"Unquarantined by {ctx.author}"
                    )

        # Restore all saved roles in a single API call to avoid
        # one-per-role requests hammering the rate limit.
        roles_to_restore = [ctx.guild.get_role(rid) for rid in (qrow["saved_roles"] or [])]
        roles_to_restore = [
            r for r in roles_to_restore if r and not r.permissions.administrator and not r.managed
        ]
        if roles_to_restore:
            with suppress(HTTPException):
                await member.add_roles(
                    *roles_to_restore,
                    reason=f"Unquarantined by {ctx.author}",
                )

        await self.bot.db.execute(
            "DELETE FROM public.quarantined_members WHERE guild_id = $1 AND user_id = $2",
            ctx.guild.id,
            member.id,
        )

        case_id = await log_case(
            self.bot,
            ctx.guild.id,
            ctx.author.id,
            member.id,
            "unquarantine",
            "No reason provided",
        )
        await ctx.approve(f"{member.mention} has been unquarantined (Case #{case_id}).")

    @quarantine.command(
        name="list",
        description="View all quarantined members in this server.",
        brief="",
    )
    @antinuke_admin()
    async def quarantine_list(self, ctx: Context) -> None:
        rows = await self.bot.db.fetch(
            "SELECT user_id, moderator_id, reason, quarantined_at "
            "FROM public.quarantined_members WHERE guild_id = $1 "
            "ORDER BY quarantined_at DESC",
            ctx.guild.id,
        )
        if not rows:
            return await ctx.neutral("No members are currently quarantined.")

        lines = []
        for r in rows:
            member_mention = f"<@{r['user_id']}>"
            mod_mention = f"<@{r['moderator_id']}>"
            reason_text = r["reason"] or "No reason"
            dt = format_dt(r["quarantined_at"], style="R") if r["quarantined_at"] else ""
            lines.append(f"{member_mention} — by {mod_mention} {dt}\n> {reason_text}")

        pages = []
        chunk = 10
        total = len(lines)
        for i in range(0, total, chunk):
            desc = "\n\n".join(lines[i : i + chunk])
            embed = Embed(
                title="Quarantined Members",
                description=desc,
                color=COLORS.NEUTRAL,
            )
            embed.set_author(
                name=ctx.guild.name,
                icon_url=ctx.guild.icon.url if ctx.guild.icon else None,
            )
            embed.set_footer(text=f"Page {i // chunk + 1}/{-(-total // chunk)} ({total} entries)")
            pages.append(embed)

        paginator = Paginator(ctx, entries=pages, per_page=1, counter=False)
        await paginator.start()

    @quarantine.command(
        name="info",
        description="View quarantine details for a member.",
        brief="@member",
    )
    @antinuke_admin()
    async def quarantine_info(
        self,
        ctx: Context,
        member: Member,
    ) -> None:
        row = await self.bot.db.fetchrow(
            "SELECT moderator_id, reason, quarantined_at, saved_roles "
            "FROM public.quarantined_members WHERE guild_id = $1 AND user_id = $2",
            ctx.guild.id,
            member.id,
        )
        if not row:
            return await ctx.neutral(f"{member.mention} is not quarantined.")

        embed = Embed(color=COLORS.NEUTRAL)
        embed.set_author(
            name=f"{member.display_name} — Quarantine Info",
            icon_url=member.display_avatar.url,
        )
        embed.add_field(name="Member", value=member.mention, inline=True)
        embed.add_field(name="Moderator", value=f"<@{row['moderator_id']}>", inline=True)

        if row["quarantined_at"]:
            embed.add_field(
                name="Quarantined",
                value=format_dt(row["quarantined_at"], style="R"),
                inline=True,
            )

        embed.add_field(
            name="Reason",
            value=row["reason"] or "No reason provided",
            inline=False,
        )

        saved = row["saved_roles"] or []
        if saved:
            role_mentions = " ".join(f"<@&{rid}>" for rid in saved)
            embed.add_field(name=f"Saved Roles ({len(saved)})", value=role_mentions, inline=False)

        await ctx.send(embed=embed)
