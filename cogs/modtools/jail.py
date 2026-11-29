# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Adapted to Alfred through .compat.
# ruff: noqa: F403, F405, E501, F401, UP007, UP035, UP045, B904, B006, B008, E731, E741, F841, B007, UP006, E722
from __future__ import annotations

import asyncpg
from discord.ext import commands

from bot.slug.compat import *
from bot.slug.compat import ModConfigGate, send_dm
from bot.slug.compat import chunk_embeds as _chunk_embeds


def check_jail_managers():
    async def predicate(ctx: Context):
        from bot.slug.compat import FakePerms, MissingFakePermission

        try:
            check_func = FakePerms("moderate_members")
            if await check_func.predicate(ctx):
                return True
        except MissingFakePermission:
            pass

        rows = await ctx.bot.db.fetch(
            "SELECT entity_id, type FROM mod.jail_managers WHERE guild_id = $1", ctx.guild.id
        )
        for row in rows:
            if row["type"] == "user" and row["entity_id"] == ctx.author.id:
                return True
            if row["type"] == "role" and any(r.id == row["entity_id"] for r in ctx.author.roles):
                return True

        raise MissingFakePermission("moderate_members")

    return commands.check(predicate)


class JailMixin(MixinMeta):
    async def _apply_jail_overwrites(
        self,
        guild: discord.Guild,
        jail_role: discord.Role,
        *,
        reason: str,
        jail_channel_id: Optional[int] = None,
        log_channel_id: Optional[int] = None,
        category_id: Optional[int] = None,
    ) -> tuple[int, int]:
        deny = discord.PermissionOverwrite(view_channel=False)
        deny_voice = discord.PermissionOverwrite(view_channel=False, connect=False, speak=False)
        allow = discord.PermissionOverwrite(
            view_channel=True,
            send_messages=True,
            read_message_history=True,
        )

        applied = failed = 0
        for ch in list(guild.channels):
            if category_id and (
                ch.id == category_id or getattr(ch, "category_id", None) == category_id
            ):
                continue

            if jail_channel_id and ch.id == jail_channel_id:
                overwrite = allow
            elif log_channel_id and ch.id == log_channel_id:
                overwrite = deny
            elif isinstance(ch, (discord.VoiceChannel, discord.StageChannel)):
                overwrite = deny_voice
            else:
                overwrite = deny

            existing = ch.overwrites_for(jail_role)
            if existing == overwrite:
                continue

            try:
                await ch.set_permissions(jail_role, overwrite=overwrite, reason=reason)
            except (discord.Forbidden, discord.HTTPException):
                failed += 1
            else:
                applied += 1

        return applied, failed

    @group(
        name="jail",
        brief="@wanderer 24h spamming",
        description="Jail a member, removing all their roles.",
        invoke_without_command=True,
    )
    @check_jail_managers()
    async def jail(
        self,
        ctx: Context,
        member: Annotated[Member, ActionableMember],
        duration: Optional[timedelta] = parameter(
            converter=Duration(
                min=timedelta(seconds=60),
                max=timedelta(days=365),
                backtrack=True,
            ),
            default=None,
        ),
        *,
        reason: str = "No reason provided",
    ):
        config = await self.bot.db.fetchrow(
            """
            SELECT role_id, channel_id, log_channel_id, message
            FROM mod.jail_config
            WHERE guild_id = $1
            """,
            ctx.guild.id,
        )
        if not config or not config["role_id"]:
            return await ctx.error(await ctx.tr("cogs.mod.jail.not_configured_setup"))

        jail_role = ctx.guild.get_role(config["role_id"])
        if not jail_role:
            return await ctx.error(await ctx.tr("cogs.mod.jail.role_not_found"))
        if jail_role.permissions.administrator:
            return await ctx.error(
                f"The configured jail role {jail_role.mention} now has the **Administrator** permission and can't be granted. Run `jail role @role` again with a safe role."
            )

        if member.guild_permissions.administrator:
            return await ctx.error(
                f"{member.mention} has **Administrator** — jailing has no effect as admins bypass channel permission overwrites."
            )

        if await is_immune(self.bot, ctx, member):
            return

        gate = await ModConfigGate.for_command(self.bot, ctx, "jail")
        if await gate.check_target(ctx, member):
            return
        duration_human = human_timedelta(duration) if duration else None
        if await gate.check_confirm(ctx, "jail", member, reason, duration=duration_human):
            return

        if jail_role in member.roles:
            return await ctx.error(
                await ctx.tr("cogs.mod.jail.already_jailed", member=member.mention)
            )

        saved_role_ids = [r.id for r in member.roles if not r.is_default() and r != jail_role]
        await self.bot.db.execute(
            """
            INSERT INTO mod.jail_roles (guild_id, user_id, roles)
            VALUES ($1, $2, $3)
            ON CONFLICT (guild_id, user_id) DO UPDATE SET roles = EXCLUDED.roles
            """,
            ctx.guild.id,
            member.id,
            saved_role_ids,
        )

        roles_to_remove = [r for r in member.roles if not r.is_default() and r.is_assignable()]
        try:
            if roles_to_remove:
                await member.remove_roles(*roles_to_remove, reason=f"{ctx.author} / {reason}")
            await member.add_roles(jail_role, reason=f"{ctx.author} / {reason}")
        except discord.Forbidden:
            return await ctx.error(await ctx.tr("cogs.mod.jail.no_permission"))

        case_id = await log_case(
            self.bot,
            ctx.guild.id,
            ctx.author.id,
            member.id,
            "jail",
            reason,
            duration=duration_human,
        )

        if duration:
            expires = discord.utils.utcnow() + duration
            await self.bot.db.execute(
                """INSERT INTO mod.tempjail (guild_id, user_id, moderator_id, reason, expires_at) VALUES ($1, $2, $3, $4, $5) ON CONFLICT (guild_id, user_id) DO UPDATE SET moderator_id = EXCLUDED.moderator_id, reason = EXCLUDED.reason, expires_at = EXCLUDED.expires_at""",
                ctx.guild.id,
                member.id,
                ctx.author.id,
                reason,
                expires,
            )

        # Alfred: say how long, so a timed jail doesn't look like a permanent one.
        until = (
            f" for **{duration_human}** (released {discord.utils.format_dt(expires, 'R')})"
            if duration
            else ""
        )
        invoke = await get_invoke(self.bot, ctx.guild.id, "jail")
        extras = {"reason": reason, "case_id": str(case_id)}

        if invoke and invoke["message_embed"]:
            script = make_script(invoke["message_embed"], member, extras)
            await script.send(ctx)
        else:
            await ctx.approve(
                await ctx.tr(
                    "cogs.mod.jail.jailed", member=member.mention, reason=reason, case_id=case_id
                )
                + until
            )

        if config["message"]:
            jail_channel = (
                ctx.guild.get_channel(config["channel_id"]) if config["channel_id"] else None
            )
            if jail_channel:
                try:
                    script = make_script(config["message"], member, extras)
                    await script.send(jail_channel)
                except Exception:
                    pass

        dm_fallback = f"You have been jailed in **{ctx.guild.name}**{until}. Reason: **{reason}**."
        await send_dm(ctx, member, gate.cfg, extras, dm_fallback)

        if config["log_channel_id"]:
            log_ch = ctx.guild.get_channel(config["log_channel_id"])
            if log_ch:
                embed = discord.Embed(
                    title=await ctx.tr("cogs.mod.jail.embed_title_jailed"),
                    color=discord.Color.red(),
                    timestamp=discord.utils.utcnow(),
                )
                embed.add_field(
                    name="Member", value=f"{member.mention} (`{member.id}`)", inline=True
                )
                embed.add_field(
                    name="Moderator", value=f"{ctx.author.mention} (`{ctx.author.id}`)", inline=True
                )
                embed.add_field(name="Reason", value=reason, inline=False)
                if duration:
                    embed.add_field(
                        name="Duration",
                        value=f"{duration_human}, released {discord.utils.format_dt(expires, 'R')}",
                        inline=False,
                    )
                embed.set_footer(text=f"Case #{case_id}")
                with suppress(discord.Forbidden, discord.HTTPException):
                    await log_ch.send(embed=embed)

    @group(
        name="unjail",
        brief="@wanderer served their time",
        description="Unjail a member, restoring their roles.",
        invoke_without_command=True,
    )
    @check_jail_managers()
    async def unjail(
        self,
        ctx: Context,
        member: Annotated[Member, ActionableMember],
        *,
        reason: str = "No reason provided",
    ):
        config = await self.bot.db.fetchrow(
            """
            SELECT role_id, log_channel_id
            FROM mod.jail_config
            WHERE guild_id = $1
            """,
            ctx.guild.id,
        )
        if not config or not config["role_id"]:
            return await ctx.error(await ctx.tr("cogs.mod.jail.not_configured"))

        gate = await ModConfigGate.for_command(self.bot, ctx, "unjail")
        if await gate.check_confirm(ctx, "unjail", member, reason):
            return

        jail_role = ctx.guild.get_role(config["role_id"])

        row = await self.bot.db.fetchrow(
            """
            SELECT roles
            FROM mod.jail_roles
            WHERE guild_id = $1 AND user_id = $2
            """,
            ctx.guild.id,
            member.id,
        )
        if not row and (not jail_role or jail_role not in member.roles):
            return await ctx.error(await ctx.tr("cogs.mod.jail.not_jailed", member=member.mention))

        if jail_role and jail_role in member.roles:
            try:
                await member.remove_roles(jail_role, reason=f"{ctx.author} / {reason}")
            except discord.Forbidden:
                return await ctx.error(await ctx.tr("cogs.mod.jail.no_permission"))

        if row and row["roles"]:
            roles_to_restore = [
                r
                for r in (ctx.guild.get_role(rid) for rid in row["roles"])
                if r is not None and r != jail_role and r.is_assignable()
            ]
            if roles_to_restore:
                try:
                    await member.add_roles(
                        *roles_to_restore, reason=f"{ctx.author} / {reason} (restored)"
                    )
                except (discord.Forbidden, discord.HTTPException):
                    for r in roles_to_restore:
                        with suppress(discord.Forbidden, discord.HTTPException):
                            await member.add_roles(r, reason=f"{ctx.author} / {reason} (restored)")

        await self.bot.db.execute(
            "DELETE FROM mod.jail_roles WHERE guild_id = $1 AND user_id = $2",
            ctx.guild.id,
            member.id,
        )

        case_id = await log_case(self.bot, ctx.guild.id, ctx.author.id, member.id, "unjail", reason)
        invoke = await get_invoke(self.bot, ctx.guild.id, "unjail")
        extras = {"reason": reason}

        if invoke and invoke["message_embed"]:
            script = make_script(invoke["message_embed"], member, extras)
            await script.send(ctx)
        else:
            await ctx.approve(
                await ctx.tr(
                    "cogs.mod.jail.unjailed", member=member.mention, reason=reason, case_id=case_id
                )
            )

        if invoke and invoke["dm_embed"]:
            try:
                script = make_script(invoke["dm_embed"], member, extras)
                await script.send(member)
            except discord.Forbidden:
                pass

        if config["log_channel_id"]:
            log_ch = ctx.guild.get_channel(config["log_channel_id"])
            if log_ch:
                embed = discord.Embed(
                    title=await ctx.tr("cogs.mod.jail.embed_title_unjailed"),
                    color=discord.Color.green(),
                    timestamp=discord.utils.utcnow(),
                )
                embed.add_field(
                    name="Member", value=f"{member.mention} (`{member.id}`)", inline=True
                )
                embed.add_field(
                    name="Moderator", value=f"{ctx.author.mention} (`{ctx.author.id}`)", inline=True
                )
                embed.add_field(name="Reason", value=reason, inline=False)
                embed.set_footer(text=f"Case #{case_id}")
                with suppress(discord.Forbidden, discord.HTTPException):
                    await log_ch.send(embed=embed)

    @jail.command(
        name="setup",
        description="Automatically create the jail role, category, and channels.",
    )
    @FakePerms("manage_guild")
    async def jail_setup(
        self,
        ctx: Context,
    ):
        if not hasattr(self, "_setup_locks"):
            self._setup_locks = set()
        if ctx.guild.id in self._setup_locks:
            return await ctx.warn("Jail setup is already in progress for this server.")
        self._setup_locks.add(ctx.guild.id)
        try:
            existing = await self.bot.db.fetchrow(
                """
                SELECT role_id, channel_id
                FROM mod.jail_config
                WHERE guild_id = $1
                """,
                ctx.guild.id,
            )
            if existing and existing["role_id"] and existing["channel_id"]:
                role = ctx.guild.get_role(existing["role_id"])
                channel = ctx.guild.get_channel(existing["channel_id"])
                if role and channel:
                    return await ctx.warn(await ctx.tr("cogs.mod.jail.already_configured"))

            from contextlib import suppress

            role_name = await ctx.tr("cogs.mod.jail.role_name")
            category_name = await ctx.tr("cogs.mod.jail.category_name")
            channel_name = await ctx.tr("cogs.mod.jail.channel_name")
            log_channel_name = await ctx.tr("cogs.mod.jail.log_channel_name")

            jail_role = discord.utils.get(ctx.guild.roles, name=role_name)
            jail_category = discord.utils.get(ctx.guild.categories, name=category_name)

            jail_channel = None
            jail_log_channel = None
            if jail_category:
                jail_channel = discord.utils.get(jail_category.text_channels, name=channel_name)
                jail_log_channel = discord.utils.get(
                    jail_category.text_channels, name=log_channel_name
                )
            else:
                jail_channel = discord.utils.get(ctx.guild.text_channels, name=channel_name)
                jail_log_channel = discord.utils.get(ctx.guild.text_channels, name=log_channel_name)

            created_role = False
            created_category = False
            created_channel = False
            created_log_channel = False

            try:
                if not jail_role:
                    jail_role = await ctx.guild.create_role(
                        name=role_name,
                        reason=f"Jail setup by {ctx.author}",
                    )
                    created_role = True

                category_overwrites = {
                    ctx.guild.default_role: discord.PermissionOverwrite(view_channel=False),
                    jail_role: discord.PermissionOverwrite(view_channel=True),
                }
                me = ctx.guild.me
                if me is None:
                    try:
                        me = await ctx.guild.fetch_member(self.bot.user.id)
                    except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                        me = None
                if me and me.top_role:
                    category_overwrites[me.top_role] = discord.PermissionOverwrite(
                        view_channel=True,
                        send_messages=True,
                        manage_messages=True,
                    )

                if not jail_category:
                    jail_category = await ctx.guild.create_category(
                        name=category_name,
                        overwrites=category_overwrites,
                        reason=f"Jail setup by {ctx.author}",
                    )
                    created_category = True

                if not jail_channel:
                    jail_channel = await ctx.guild.create_text_channel(
                        name=channel_name,
                        category=jail_category,
                        overwrites={
                            ctx.guild.default_role: discord.PermissionOverwrite(view_channel=False),
                            jail_role: discord.PermissionOverwrite(
                                view_channel=True,
                                send_messages=True,
                                read_message_history=True,
                            ),
                        },
                        reason=f"Jail setup by {ctx.author}",
                    )
                    created_channel = True

                log_overwrites: dict = {
                    ctx.guild.default_role: discord.PermissionOverwrite(view_channel=False),
                    jail_role: discord.PermissionOverwrite(view_channel=False),
                }
                if me and me.top_role:
                    log_overwrites[me.top_role] = discord.PermissionOverwrite(
                        view_channel=True,
                        send_messages=True,
                        manage_messages=True,
                    )
                if not jail_log_channel:
                    jail_log_channel = await ctx.guild.create_text_channel(
                        name=log_channel_name,
                        category=jail_category,
                        overwrites=log_overwrites,
                        reason=f"Jail setup by {ctx.author}",
                    )
                    created_log_channel = True

            except (discord.Forbidden, discord.HTTPException) as exc:
                with suppress(discord.Forbidden, discord.HTTPException):
                    if created_channel and jail_channel:
                        await jail_channel.delete(reason="Jail setup failed — rolling back")
                    if created_log_channel and jail_log_channel:
                        await jail_log_channel.delete(reason="Jail setup failed — rolling back")
                    if created_category and jail_category:
                        await jail_category.delete(reason="Jail setup failed — rolling back")
                with suppress(discord.Forbidden, discord.HTTPException):
                    if created_role and jail_role:
                        await jail_role.delete(reason="Jail setup failed — rolling back")
                if isinstance(exc, discord.Forbidden):
                    return await ctx.error(await ctx.tr("cogs.mod.jail.no_permission_create"))
                return await ctx.error(await ctx.tr("cogs.mod.jail.setup_failed"))

            await self._apply_jail_overwrites(
                ctx.guild,
                jail_role,
                reason=f"Jail setup by {ctx.author}",
                jail_channel_id=jail_channel.id,
                log_channel_id=jail_log_channel.id,
                category_id=jail_category.id,
            )

            await self.bot.db.execute(
                """
                INSERT INTO mod.jail_config (guild_id, role_id, channel_id, log_channel_id, category_id)
                VALUES ($1, $2, $3, $4, $5)
                ON CONFLICT (guild_id) DO UPDATE
                SET role_id        = EXCLUDED.role_id,
                    channel_id     = EXCLUDED.channel_id,
                    log_channel_id = EXCLUDED.log_channel_id,
                    category_id    = EXCLUDED.category_id
                """,
                ctx.guild.id,
                jail_role.id,
                jail_channel.id,
                jail_log_channel.id,
                jail_category.id,
            )
            await ctx.approve(
                await ctx.tr(
                    "cogs.mod.jail.setup_complete",
                    role=jail_role.mention,
                    channel=jail_channel.mention,
                    logs=jail_log_channel.mention,
                )
            )
        finally:
            self._setup_locks.discard(ctx.guild.id)

    @jail.command(
        name="reset",
        description="Delete the jail category, channels, and role.",
    )
    @FakePerms("manage_guild")
    async def jail_reset(
        self,
        ctx: Context,
    ):
        config = await self.bot.db.fetchrow(
            """
            SELECT role_id, channel_id, log_channel_id, category_id
            FROM mod.jail_config
            WHERE guild_id = $1
            """,
            ctx.guild.id,
        )
        if not config:
            return await ctx.error(await ctx.tr("cogs.mod.jail.not_configured"))

        if config["category_id"]:
            category = ctx.guild.get_channel(config["category_id"])
            if category and isinstance(category, discord.CategoryChannel):
                for ch in list(category.channels):
                    with suppress(discord.Forbidden, discord.HTTPException):
                        await ch.delete(reason=f"Jail reset by {ctx.author}")
                with suppress(discord.Forbidden, discord.HTTPException):
                    await category.delete(reason=f"Jail reset by {ctx.author}")

        for cid in filter(None, [config["channel_id"], config["log_channel_id"]]):
            ch = ctx.guild.get_channel(cid)
            if ch:
                with suppress(discord.Forbidden, discord.HTTPException):
                    await ch.delete(reason=f"Jail reset by {ctx.author}")

        if config["role_id"]:
            role = ctx.guild.get_role(config["role_id"])
            if role:
                with suppress(discord.Forbidden, discord.HTTPException):
                    await role.delete(reason=f"Jail reset by {ctx.author}")

        await self.bot.db.execute(
            "DELETE FROM mod.jail_config WHERE guild_id = $1",
            ctx.guild.id,
        )
        await ctx.approve(await ctx.tr("cogs.mod.jail.reset_complete"))

    @jail.command(
        name="role",
        brief="@Jailed",
        description="Set an existing role as the jail role.",
    )
    @FakePerms("manage_guild")
    async def jail_role(
        self,
        ctx: Context,
        role: discord.Role,
    ):
        me = ctx.guild.me
        if me is None:
            try:
                me = await ctx.guild.fetch_member(self.bot.user.id)
            except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                me = None
        if me and me.top_role and role >= me.top_role:
            return await ctx.warn(await ctx.tr("cogs.mod.jail.role_too_high"))
        if role.managed:
            return await ctx.warn(await ctx.tr("cogs.mod.jail.role_managed"))
        if role.permissions.administrator:
            return await ctx.warn(
                f"{role.mention} has the **Administrator** permission, so it can't be the jail role."
            )
        if ctx.author.id != ctx.guild.owner_id and role >= ctx.author.top_role:
            return await ctx.warn(
                f"{role.mention} is higher than or equal to your top role, so you can't set it."
            )
        await self.bot.db.execute(
            """
            INSERT INTO mod.jail_config (guild_id, role_id)
            VALUES ($1, $2)
            ON CONFLICT (guild_id) DO UPDATE SET role_id = EXCLUDED.role_id
            """,
            ctx.guild.id,
            role.id,
        )

        config = await self.bot.db.fetchrow(
            "SELECT channel_id, log_channel_id, category_id FROM mod.jail_config WHERE guild_id = $1",
            ctx.guild.id,
        )
        pending = await ctx.neutral(f"Jail role set to {role.mention}. Locking channels down…")
        applied, failed = await self._apply_jail_overwrites(
            ctx.guild,
            role,
            reason=f"Jail role set by {ctx.author}",
            jail_channel_id=config["channel_id"] if config else None,
            log_channel_id=config["log_channel_id"] if config else None,
            category_id=config["category_id"] if config else None,
        )
        with suppress(discord.HTTPException):
            await pending.delete()

        message = await ctx.tr("cogs.mod.jail.role_set", role=role.mention)
        message += f" Hid **{applied}** channel(s) from it."
        if failed:
            message += f" I couldn't update **{failed}** channel(s) — check my permissions there."
        if not config or not config["channel_id"]:
            message += f" Set a jail channel with `{ctx.clean_prefix}jail channel #channel`."
        await ctx.approve(message)

    @jail.command(
        name="channel",
        brief="#jail",
        description="Set the channel where jailed members are sent.",
    )
    @FakePerms("manage_guild")
    async def jail_channel(
        self,
        ctx: Context,
        channel: discord.TextChannel,
    ):
        await self.bot.db.execute(
            """
            INSERT INTO mod.jail_config (guild_id, channel_id)
            VALUES ($1, $2)
            ON CONFLICT (guild_id) DO UPDATE SET channel_id = EXCLUDED.channel_id
            """,
            ctx.guild.id,
            channel.id,
        )

        message = await ctx.tr("cogs.mod.jail.channel_set", channel=channel.mention)

        role_id = await self.bot.db.fetchval(
            "SELECT role_id FROM mod.jail_config WHERE guild_id = $1",
            ctx.guild.id,
        )
        jail_role = ctx.guild.get_role(role_id) if role_id else None
        if not jail_role:
            message += f" No jail role is set yet — run `{ctx.clean_prefix}jail role @role`."
            return await ctx.approve(message)

        try:
            await channel.set_permissions(
                ctx.guild.default_role,
                overwrite=discord.PermissionOverwrite(view_channel=False),
                reason=f"Jail channel set by {ctx.author}",
            )
            await channel.set_permissions(
                jail_role,
                overwrite=discord.PermissionOverwrite(
                    view_channel=True,
                    send_messages=True,
                    read_message_history=True,
                ),
                reason=f"Jail channel set by {ctx.author}",
            )
        except (discord.Forbidden, discord.HTTPException):
            message += " I couldn't update its permissions — check my access to that channel."
        else:
            message += f" It's now hidden from @everyone and visible to {jail_role.mention}."

        await ctx.approve(message)

    # Alfred: point jail logs at an existing channel (slug only set it via setup).
    @jail.command(
        name="log",
        brief="#jail-logs",
        description="Set an existing channel for jail logs.",
    )
    @FakePerms("manage_guild")
    async def jail_log(self, ctx: Context, channel: discord.TextChannel):
        if not channel.permissions_for(ctx.guild.me).send_messages:
            return await ctx.warn(f"I can't send messages in {channel.mention}.")
        await self.bot.db.execute(
            """
            INSERT INTO mod.jail_config (guild_id, log_channel_id)
            VALUES ($1, $2)
            ON CONFLICT (guild_id) DO UPDATE SET log_channel_id = EXCLUDED.log_channel_id
            """,
            ctx.guild.id,
            channel.id,
        )
        role_id = await self.bot.db.fetchval(
            "SELECT role_id FROM mod.jail_config WHERE guild_id = $1", ctx.guild.id
        )
        jail_role = ctx.guild.get_role(role_id) if role_id else None
        if jail_role:
            with suppress(discord.HTTPException):
                await channel.set_permissions(
                    jail_role,
                    overwrite=discord.PermissionOverwrite(view_channel=False),
                    reason=f"Jail log channel set by {ctx.author}",
                )
        await ctx.approve(f"Jail actions will be logged in {channel.mention}.")

    @jail.command(
        name="message",
        brief="{user.mention} you have been jailed",
        description="Set the message sent in the jail channel when a member is jailed.",
    )
    @FakePerms("manage_guild")
    async def jail_message(
        self,
        ctx: Context,
        *,
        message: str,
    ):
        await self.bot.db.execute(
            """
            INSERT INTO mod.jail_config (guild_id, message)
            VALUES ($1, $2)
            ON CONFLICT (guild_id) DO UPDATE SET message = EXCLUDED.message
            """,
            ctx.guild.id,
            message,
        )
        await ctx.approve(await ctx.tr("cogs.mod.jail.message_updated"))

    @jail.command(
        name="config",
        description="View the current jail configuration.",
    )
    @FakePerms("manage_guild")
    async def jail_config(
        self,
        ctx: Context,
    ):
        row = await self.bot.db.fetchrow(
            """
            SELECT role_id, channel_id, log_channel_id, category_id, message
            FROM mod.jail_config
            WHERE guild_id = $1
            """,
            ctx.guild.id,
        )
        if not row:
            return await ctx.error(await ctx.tr("cogs.mod.jail.not_configured_setup"))

        role = ctx.guild.get_role(row["role_id"]) if row["role_id"] else None
        channel = ctx.guild.get_channel(row["channel_id"]) if row["channel_id"] else None
        log_channel = (
            ctx.guild.get_channel(row["log_channel_id"]) if row["log_channel_id"] else None
        )
        category = ctx.guild.get_channel(row["category_id"]) if row["category_id"] else None

        embed = discord.Embed(
            title=await ctx.tr("cogs.mod.jail.config_title"), color=COLORS.NEUTRAL
        )
        embed.add_field(
            name=await ctx.tr("cogs.mod.jail.config_field_role"),
            value=role.mention if role else "Not set",
            inline=True,
        )
        embed.add_field(
            name=await ctx.tr("cogs.mod.jail.config_field_channel"),
            value=channel.mention if channel else "Not set",
            inline=True,
        )
        embed.add_field(
            name=await ctx.tr("cogs.mod.jail.config_field_logs"),
            value=log_channel.mention if log_channel else "Not set",
            inline=True,
        )
        embed.add_field(
            name=await ctx.tr("cogs.mod.jail.config_field_category"),
            value=category.mention if category else "Not set",
            inline=True,
        )
        embed.add_field(
            name=await ctx.tr("cogs.mod.jail.config_field_message"),
            value=f"`{row['message']}`" if row["message"] else "Not set",
            inline=False,
        )
        await ctx.send(embed=embed)

    @jail.command(
        name="list",
        aliases=["ls", "jailed"],
        description="View everyone currently jailed.",
    )
    @check_jail_managers()
    async def jail_list(
        self,
        ctx: Context,
    ):
        config = await self.bot.db.fetchrow(
            "SELECT role_id FROM mod.jail_config WHERE guild_id = $1",
            ctx.guild.id,
        )
        role = ctx.guild.get_role(config["role_id"]) if config and config["role_id"] else None

        rows = await self.bot.db.fetch(
            "SELECT user_id FROM mod.jail_roles WHERE guild_id = $1",
            ctx.guild.id,
        )
        stored = {r["user_id"] for r in rows}
        if role:
            stored |= {m.id for m in role.members}
        # Alfred: show when temp-jailed members get out.
        ends = {
            r["user_id"]: r["expires_at"]
            for r in await self.bot.db.fetch(
                "SELECT user_id, expires_at FROM mod.tempjail WHERE guild_id = $1", ctx.guild.id
            )
        }

        lines = []
        for i, user_id in enumerate(sorted(stored), 1):
            member = ctx.guild.get_member(user_id)
            left = (
                f" · released {discord.utils.format_dt(ends[user_id], 'R')}"
                if user_id in ends
                else ""
            )
            if member:
                lines.append(f"`{i}.` {member.mention} (`{user_id}`){left}")
            else:
                lines.append(f"`{i}.` `{user_id}` (left server){left}")

        if not lines:
            return await ctx.warn(await ctx.tr("cogs.mod.jail.list_empty"))

        title = await ctx.tr("cogs.mod.jail.list_title", count=len(lines))
        paginator = Paginator(
            ctx, entries=_chunk_embeds(lines, title, 10), per_page=1, counter=False
        )
        return await paginator.start()

    @jail.group(
        name="manager",
        aliases=["managers"],
        description="Manage roles and users who can use jail commands.",
        invoke_without_command=True,
    )
    @FakePerms("manage_guild")
    async def jail_managers(
        self,
        ctx: Context,
    ):
        await ctx.send_help(ctx.command)

    @jail_managers.command(
        name="list",
        description="List all jail managers.",
    )
    @FakePerms("manage_guild")
    async def jail_managers_list(
        self,
        ctx: Context,
    ):
        rows = await self.bot.db.fetch(
            "SELECT entity_id, type FROM mod.jail_managers WHERE guild_id = $1", ctx.guild.id
        )
        if not rows:
            return await ctx.error(await ctx.tr("cogs.mod.jail.no_managers"))

        lines = []
        for r in rows:
            if r["type"] == "user":
                user = ctx.guild.get_member(r["entity_id"])
                lines.append(f"User: {user.mention if user else r['entity_id']}")
            else:
                role = ctx.guild.get_role(r["entity_id"])
                lines.append(f"Role: {role.mention if role else r['entity_id']}")

        embeds = _chunk_embeds(lines, f"Jail Managers ({len(rows)})", 10)
        paginator = Paginator(ctx, entries=embeds, per_page=1, counter=False)
        await paginator.start()

    @jail_managers.command(
        name="add",
        description="Add a jail manager.",
    )
    @FakePerms("manage_guild")
    async def jail_managers_add(
        self,
        ctx: Context,
        target: Union[Member, Role],
    ):
        kind = "role" if isinstance(target, Role) else "user"
        try:
            await self.bot.db.execute(
                "INSERT INTO mod.jail_managers (guild_id, entity_id, type) VALUES ($1, $2, $3)",
                ctx.guild.id,
                target.id,
                kind,
            )
        except asyncpg.UniqueViolationError:
            return await ctx.error(
                await ctx.tr("cogs.mod.jail.manager_already_added", target=target.mention)
            )

        await ctx.approve(await ctx.tr("cogs.mod.jail.manager_added", target=target.mention))

    @jail_managers.command(
        name="remove",
        description="Remove a jail manager.",
    )
    @FakePerms("manage_guild")
    async def jail_managers_remove(
        self,
        ctx: Context,
        target: Union[Member, Role],
    ):
        kind = "role" if isinstance(target, Role) else "user"
        res = await self.bot.db.execute(
            "DELETE FROM mod.jail_managers WHERE guild_id = $1 AND entity_id = $2 AND type = $3",
            ctx.guild.id,
            target.id,
            kind,
        )
        if res == "DELETE 0":
            return await ctx.error(
                await ctx.tr("cogs.mod.jail.manager_not_found", target=target.mention)
            )

        await ctx.approve(await ctx.tr("cogs.mod.jail.manager_removed", target=target.mention))
