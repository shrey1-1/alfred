# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Adapted to Alfred through .compat.
# ruff: noqa: F403, F405, E501, F401, UP007, UP035, UP045, B904, B006, B008, E731, E741, F841, B007, UP006, E722
from __future__ import annotations

from bot.slug.compat import *
from bot.slug.compat import resolve_locale, tr


class ListenersMixin(MixinMeta):
    @Cog.listener()
    async def on_voice_state_update(self, member: Member, before, after) -> None:
        if after.channel:
            if await is_vc_banned(self.bot, member.guild.id, member, after.channel.id):
                try:
                    await member.move_to(None)
                except discord.Forbidden:
                    return

                try:
                    locale = await resolve_locale(
                        self.bot,
                        user_id=member.id,
                        guild_id=member.guild.id,
                    )
                    await member.send(
                        await tr(
                            "cogs.mod.listeners.vc_banned",
                            locale=locale,
                            guild_name=f"**{member.guild.name}**",
                        )
                    )
                except discord.Forbidden:
                    pass

    @Cog.listener()
    async def on_member_join(self, member: Member) -> None:
        if member.bot:
            return
        try:
            rows = await self.bot.db.fetch(
                """SELECT role_id FROM mod.temprole
                WHERE guild_id = $1 AND user_id = $2
                AND (expires_at IS NULL OR expires_at > $3)""",
                member.guild.id,
                member.id,
                utcnow(),
            )
        except Exception:
            return
        roles = []
        for row in rows:
            role = member.guild.get_role(row["role_id"])
            if role is None or role in member.roles:
                continue
            if role.permissions.administrator or not role.is_assignable():
                continue
            roles.append(role)
        if not roles:
            return
        with suppress(HTTPException):
            await member.add_roles(*roles, reason="Re-applied stored role on rejoin")

    async def _release_tempjail(self, record) -> None:
        guild = self.bot.get_guild(record["guild_id"])
        if not guild:
            return

        user_id = record["user_id"]
        member = guild.get_member(user_id)
        if member is None:
            try:
                member = await guild.fetch_member(user_id)
            except discord.NotFound:
                member = None

        if member is None:
            await self.bot.db.execute(
                "DELETE FROM mod.jail_roles WHERE guild_id = $1 AND user_id = $2",
                guild.id,
                user_id,
            )
            return

        config = await self.bot.db.fetchrow(
            "SELECT role_id FROM mod.jail_config WHERE guild_id = $1", guild.id
        )
        jail_role = guild.get_role(config["role_id"]) if config and config["role_id"] else None

        saved = await self.bot.db.fetchrow(
            "SELECT roles FROM mod.jail_roles WHERE guild_id = $1 AND user_id = $2",
            guild.id,
            user_id,
        )

        if jail_role and jail_role in member.roles:
            await member.remove_roles(jail_role, reason="Temp-jail expired")

        if saved and saved["roles"]:
            seen: set[int] = set()
            roles_to_add = []
            for rid in saved["roles"]:
                if rid in seen:
                    continue
                seen.add(rid)
                role = guild.get_role(rid)
                if role is None or role == jail_role or not role.is_assignable():
                    continue
                roles_to_add.append(role)
            if roles_to_add:
                try:
                    await member.add_roles(*roles_to_add, reason="Temp-jail expired")
                except (discord.Forbidden, discord.HTTPException):
                    for role in roles_to_add:
                        with suppress(discord.Forbidden, discord.HTTPException):
                            await member.add_roles(role, reason="Temp-jail expired")

        await self.bot.db.execute(
            "DELETE FROM mod.jail_roles WHERE guild_id = $1 AND user_id = $2",
            guild.id,
            user_id,
        )
        try:  # best effort: a failed notice must not re-run the release next minute
            await self._announce_tempjail_release(guild, member, record)
        except Exception:
            log.exception("tempjail released but the notice failed (guild %s)", guild.id)

    async def _announce_tempjail_release(self, guild, member, record) -> None:
        """Alfred: a timed release is a moderation action too: case, jail log, DM."""
        reason = (
            f"Temporary jail expired (jailed by <@{record['moderator_id']}>: {record['reason']})"
        )
        case_id = await log_case(self.bot, guild.id, self.bot.user.id, member.id, "unjail", reason)
        log_id = await self.bot.db.fetchval(
            "SELECT log_channel_id FROM mod.jail_config WHERE guild_id = $1", guild.id
        )
        log_ch = guild.get_channel(log_id) if log_id else None
        if log_ch:
            embed = discord.Embed(
                title="Member unjailed (time served)",
                color=discord.Color.green(),
                timestamp=discord.utils.utcnow(),
            )
            embed.add_field(name="Member", value=f"{member.mention} (`{member.id}`)")
            embed.add_field(name="Reason", value=reason[:1024], inline=False)
            if case_id:
                embed.set_footer(text=f"Case #{case_id}")
            with suppress(discord.HTTPException):
                await log_ch.send(embed=embed)
        with suppress(discord.HTTPException):
            await member.send(f"Your jail time in **{guild.name}** is over.")

    @tasks.loop(minutes=1)
    async def tempjail_task(self) -> None:
        try:
            guild_ids = [g.id for g in self.bot.guilds]
            if not guild_ids:
                return
            records = await self.bot.db.fetch(
                """SELECT * FROM mod.tempjail WHERE expires_at < $1 AND guild_id = ANY($2)""",
                discord.utils.utcnow(),
                guild_ids,
            )
            for record in records:
                log.info("tempjail due: user %s in guild %s", record["user_id"], record["guild_id"])
                try:
                    await self._release_tempjail(record)
                except Exception:
                    # Alfred: full traceback, and the row stays so the next minute retries.
                    log.exception(
                        "tempjail release failed for user %s in guild %s (will retry)",
                        record["user_id"],
                        record["guild_id"],
                    )
                else:
                    log.info(
                        "tempjail released: user %s in guild %s",
                        record["user_id"],
                        record["guild_id"],
                    )
                    await self.bot.db.execute(
                        "DELETE FROM mod.tempjail WHERE guild_id = $1 AND user_id = $2",
                        record["guild_id"],
                        record["user_id"],
                    )
        except Exception:
            log.exception("tempjail tick failed")

    @tasks.loop(minutes=1)
    async def tempvcmute_task(self) -> None:
        records = await self.bot.db.fetch(
            """DELETE FROM mod.tempvcmute WHERE expires_at < $1 RETURNING *""",
            discord.utils.utcnow(),
        )
        for record in records:
            guild = self.bot.get_guild(record["guild_id"])
            if not guild:
                continue
            user_id = record["user_id"]
            member = guild.get_member(user_id)
            if not member:
                try:
                    member = await guild.fetch_member(user_id)
                except Exception:
                    pass

            try:
                if member and member.voice and member.voice.channel and member.voice.mute:
                    await member.edit(mute=False, reason="Temporary VC mute expired")

                await log_case(
                    self.bot,
                    guild.id,
                    self.bot.user.id,
                    user_id,
                    "vc_unmute",
                    "Temporary VC mute expired",
                )
            except Exception as e:
                log.warn("Failed to auto-unmute %s in %s: %s", user_id, guild.id, e)

    @tasks.loop(minutes=1)
    async def temprole_task(self) -> None:
        records = await self.bot.db.fetch(
            """DELETE FROM mod.temprole WHERE expires_at IS NOT NULL AND expires_at < $1 RETURNING *""",
            discord.utils.utcnow(),
        )
        for record in records:
            guild = self.bot.get_guild(record["guild_id"])
            if not guild:
                try:
                    guild = await self.bot.fetch_guild(record["guild_id"])
                except Exception:
                    guild = None
            if not guild:
                continue
            member = guild.get_member(record["user_id"])
            if not member:
                try:
                    member = await guild.fetch_member(record["user_id"])
                except Exception:
                    continue
                if not member:
                    continue
            role = guild.get_role(record["role_id"])
            if not role:
                continue
            try:
                if role in member.roles:
                    await member.remove_roles(role, reason="Temporary role expired")
            except Exception as e:
                log.warn(
                    "Failed to remove temp role %s from %s in %s: %s",
                    role.id,
                    member.id,
                    guild.id,
                    e,
                )

    @tempjail_task.before_loop
    async def before_tempjail_task(self) -> None:
        await self.bot.wait_until_ready()

    @tempvcmute_task.before_loop
    async def before_tempvcmute_task(self) -> None:
        await self.bot.wait_until_ready()

    @temprole_task.before_loop
    async def before_temprole_task(self) -> None:
        await self.bot.wait_until_ready()

    async def cog_load(self) -> None:
        self.tempjail_task.start()
        self.tempvcmute_task.start()
        self.temprole_task.start()

    async def cog_unload(self) -> None:
        self.tempjail_task.cancel()
        self.tempvcmute_task.cancel()
        self.temprole_task.cancel()

    @Cog.listener()
    async def on_thread_update(
        self,
        before: Thread,
        after: Thread,
    ) -> None:
        if not after.archived:
            return

        watched = await self.bot.db.fetchval(
            """SELECT thread_id FROM public.thread WHERE thread_id = $1""",
            after.id,
        )
        if not watched:
            return

        try:
            locale = await resolve_locale(self.bot, guild_id=after.guild.id)
            await after.edit(
                archived=False,
                auto_archive_duration=10080,
                reason=await tr(
                    "cogs.mod.listeners.thread_watched_reason",
                    locale=locale,
                ),
            )
        except HTTPException:
            log.warning(
                "Failed to unarchive thread %s (%s) in guild %s (%s).",
                after,
                after.id,
                after.guild,
                after.guild.id,
            )
            await self.bot.db.execute(
                """DELETE FROM public.thread WHERE thread_id = $1""",
                after.id,
            )
        else:
            log.info(
                "Unarchived thread %s (%s) in guild %s (%s).",
                after,
                after.id,
                after.guild,
                after.guild.id,
            )

    @Cog.listener()
    async def on_guild_channel_create(self, channel: discord.abc.GuildChannel) -> None:
        if not isinstance(
            channel,
            (
                discord.TextChannel,
                discord.VoiceChannel,
                discord.CategoryChannel,
                discord.ForumChannel,
            ),
        ):
            return

        guild_id = channel.guild.id
        db = self.bot.db

        jail_config = await db.fetchrow(
            "SELECT role_id FROM mod.jail_config WHERE guild_id = $1", guild_id
        )
        if jail_config and jail_config["role_id"]:
            jail_role = channel.guild.get_role(jail_config["role_id"])
            if jail_role:
                try:
                    await channel.set_permissions(
                        jail_role, view_channel=False, reason="Jail auto-enforcement"
                    )
                except discord.HTTPException:
                    pass

        if isinstance(channel, (discord.TextChannel, discord.ForumChannel)):
            chatban_config = await db.fetchrow(
                "SELECT role_id FROM mod.chatban_config WHERE guild_id = $1", guild_id
            )
            if chatban_config and chatban_config["role_id"]:
                chatban_role = channel.guild.get_role(chatban_config["role_id"])
                if chatban_role:
                    try:
                        await channel.set_permissions(
                            chatban_role,
                            send_messages=False,
                            send_messages_in_threads=False,
                            reason="Chatban auto-enforcement",
                        )
                    except discord.HTTPException:
                        pass

        if isinstance(channel, discord.VoiceChannel):
            vcban_config = await db.fetchrow(
                "SELECT role_id FROM mod.vcban_config WHERE guild_id = $1", guild_id
            )
            if vcban_config and vcban_config["role_id"]:
                vcban_role = channel.guild.get_role(vcban_config["role_id"])
                if vcban_role:
                    try:
                        await channel.set_permissions(
                            vcban_role, connect=False, reason="VCban auto-enforcement"
                        )
                    except discord.HTTPException:
                        pass
