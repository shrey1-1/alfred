# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Adapted to Alfred through .compat.
# ruff: noqa: F403, F405, E501, F401, UP007, UP035, UP045, B904, B006, B008, E731, E741, F841, B007, UP006, E722
from __future__ import annotations

from bot.slug.paginator import Paginator as FullPaginator  # embed fields, file_factory
import asyncpg
from discord.ext import commands

from bot.slug.compat import *
from bot.slug.compat import FakePerms, MissingFakePermission
from bot.slug.compat import chunk_embeds as _chunk_embeds


def check_vcban_managers():
    async def predicate(ctx: Context):
        if not ctx.guild:
            return False
        try:
            check_func = FakePerms("administrator")
            if await check_func.predicate(ctx):
                return True
        except MissingFakePermission:
            pass

        rows = await ctx.bot.db.fetch(
            "SELECT entity_id, type FROM mod.vcban_managers WHERE guild_id = $1", ctx.guild.id
        )
        for row in rows:
            if row["type"] == "user" and row["entity_id"] == ctx.author.id:
                return True
            if row["type"] == "role" and any(r.id == row["entity_id"] for r in ctx.author.roles):
                return True

        raise MissingFakePermission("administrator")

    return commands.check(predicate)


class VcMixin(MixinMeta):
    @group(
        name="voice",
        aliases=["vc"],
        description="Manage voice channels with various commands.",
        invoke_without_command=True,
    )
    async def vc(self, ctx: Context):
        await ctx.send_help(ctx.command)

    @vc.command(
        name="invite", brief="@wanderer", description="Invite someone to join your voice channel."
    )
    async def vc_invite(self, ctx: Context, member: discord.Member):
        if not ctx.author.voice or not ctx.author.voice.channel:
            return await ctx.warn(await ctx.tr("cogs.mod.vc.not_in_voice"))

        if not member.voice or not member.voice.channel:
            return await ctx.warn(
                await ctx.tr("cogs.mod.vc.target_not_in_voice", member_mention=member.mention)
            )

        if member.id == ctx.author.id:
            return await ctx.warn(await ctx.tr("cogs.mod.vc.invite.self"))

        view = VCInviteView(ctx.author, member)
        await ctx.send(
            await ctx.tr(
                "cogs.mod.vc.invite.prompt",
                member_mention=member.mention,
                author_mention=ctx.author.mention,
            ),
            view=view,
        )

    @vc.command(
        name="request", brief="@wanderer", description="Request to join someone's voice channel."
    )
    async def vc_request(self, ctx: Context, user: Member):
        if not ctx.author.voice or not ctx.author.voice.channel:
            return await ctx.warn(await ctx.tr("cogs.mod.vc.not_in_voice"))

        if not user.voice or not user.voice.channel:
            return await ctx.warn(
                await ctx.tr("cogs.mod.vc.target_not_in_voice", member_mention=user.mention)
            )

        if user.id == ctx.author.id:
            return await ctx.warn(await ctx.tr("cogs.mod.vc.request.self"))

        view = VCRequestView(ctx.author, user)
        await ctx.send(
            await ctx.tr(
                "cogs.mod.vc.request.prompt",
                user_mention=user.mention,
                author_mention=ctx.author.mention,
            ),
            view=view,
        )

    @vc.command(name="pull", brief="@wanderer", description="Pull a user into your voice channel.")
    @FakePerms("move_members")
    async def vc_pull(self, ctx: Context, member: discord.Member):
        if not ctx.author.voice or not ctx.author.voice.channel:
            return await ctx.warn(await ctx.tr("cogs.mod.vc.not_in_voice"))

        if not member.voice or not member.voice.channel:
            return await ctx.warn(
                await ctx.tr("cogs.mod.vc.target_not_in_voice", member_mention=member.mention)
            )

        if member.id == ctx.author.id:
            return await ctx.warn(await ctx.tr("cogs.mod.vc.pull.self"))

        try:
            await member.move_to(ctx.author.voice.channel)
            await ctx.approve(
                await ctx.tr("cogs.mod.vc.pull.success", member_mention=member.mention)
            )
        except Exception as e:
            await ctx.error(await ctx.tr("cogs.mod.vc.pull.error", member_mention=member.mention))

    @vc.command(name="kick", description="Kick a user from your voice channel.", brief="@wanderer")
    @FakePerms("move_members")
    async def vc_kick(self, ctx: Context, member: discord.Member):
        if not ctx.author.voice or not ctx.author.voice.channel:
            return await ctx.warn(await ctx.tr("cogs.mod.vc.not_in_voice"))

        if not member.voice or not member.voice.channel:
            return await ctx.warn(
                await ctx.tr("cogs.mod.vc.target_not_in_voice", member_mention=member.mention)
            )

        if member.id == ctx.author.id:
            return await ctx.warn(await ctx.tr("cogs.mod.vc.kick.self"))

        if member.voice.channel.id != ctx.author.voice.channel.id:
            return await ctx.warn(
                await ctx.tr("cogs.mod.vc.kick.not_in_channel", member_mention=member.mention)
            )

        try:
            await member.move_to(None)
            await log_case(
                self.bot,
                ctx.guild.id,
                ctx.author.id,
                member.id,
                "vc_kick",
                "Kicked from voice channel",
            )
            await ctx.approve(
                await ctx.tr("cogs.mod.vc.kick.success", member_mention=member.mention)
            )
        except Exception as e:
            await ctx.error(await ctx.tr("cogs.mod.vc.kick.error", member_mention=member.mention))

    @vc.command(
        name="kickall", brief="@wanderer", description="Kick everyone from your voice channel."
    )
    @FakePerms("move_members")
    async def vc_kickall(self, ctx: Context):
        if not ctx.author.voice or not ctx.author.voice.channel:
            return await ctx.warn(await ctx.tr("cogs.mod.vc.not_in_voice"))

        channel = ctx.author.voice.channel
        if not author_manages(ctx, channel):
            raise UserError("You need Manage Channels in your voice channel.")
        members = channel.members

        if len(members) == 1:
            return await ctx.warn(await ctx.tr("cogs.mod.vc.kickall.alone"))

        failed = []
        for member in members:
            if member.id == ctx.author.id:
                continue
            try:
                await member.move_to(None)
            except Exception as e:
                failed.append(member.mention)

        await log_case(
            self.bot,
            ctx.guild.id,
            ctx.author.id,
            channel.id,
            "vc_kickall",
            f"Kicked all from {channel.mention}",
        )

        if not failed:
            await ctx.approve(await ctx.tr("cogs.mod.vc.kickall.success"))
        else:
            await ctx.warn(
                await ctx.tr("cogs.mod.vc.kickall.partial_fail", failed=", ".join(failed))
            )

    @vc.command(
        name="mute",
        brief="@wanderer 10m",
        description="Mute a user in your voice channel permanently or for a duration.",
    )
    @FakePerms("mute_members")
    async def vc_mute(
        self,
        ctx: Context,
        member: discord.Member,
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
        if not member.voice or not member.voice.channel:
            return await ctx.warn(
                await ctx.tr("cogs.mod.vc.target_not_in_voice", member_mention=member.mention)
            )

        try:
            await member.edit(mute=True, reason=f"{ctx.author} / {reason}")
        except Exception as e:
            return await ctx.error(
                await ctx.tr("cogs.mod.vc.mute.error", member_mention=member.mention)
            )

        duration_human = human_timedelta(duration) if duration else None

        if duration:
            expires_at = discord.utils.utcnow() + duration
            await self.bot.db.execute(
                """
                INSERT INTO mod.tempvcmute (guild_id, user_id, moderator_id, reason, expires_at)
                VALUES ($1, $2, $3, $4, $5)
                ON CONFLICT (guild_id, user_id) DO UPDATE SET
                    moderator_id = EXCLUDED.moderator_id,
                    reason = EXCLUDED.reason,
                    expires_at = EXCLUDED.expires_at
                """,
                ctx.guild.id,
                member.id,
                ctx.author.id,
                reason,
                expires_at,
            )
            case_id = await log_case(
                self.bot,
                ctx.guild.id,
                ctx.author.id,
                member.id,
                "vc_mute",
                reason,
                duration=duration_human,
            )
            await ctx.approve(f"Muted {member.mention} in voice channel for **{duration_human}**.")
        else:
            case_id = await log_case(
                self.bot, ctx.guild.id, ctx.author.id, member.id, "vc_mute", reason
            )
            await ctx.approve(
                await ctx.tr("cogs.mod.vc.mute.success", member_mention=member.mention)
            )

    @vc.command(
        name="unmute",
        brief="@wanderer",
        description="Unmute a user in your voice channel.",
    )
    @FakePerms("mute_members")
    async def vc_unmute(
        self,
        ctx: Context,
        member: discord.Member,
        *,
        reason: str = "No reason provided",
    ):
        await self.bot.db.execute(
            "DELETE FROM mod.tempvcmute WHERE guild_id = $1 AND user_id = $2",
            ctx.guild.id,
            member.id,
        )
        if member.voice and member.voice.channel:
            try:
                await member.edit(mute=False, reason=f"{ctx.author} / {reason}")
                await log_case(
                    self.bot, ctx.guild.id, ctx.author.id, member.id, "vc_unmute", reason
                )
                await ctx.approve(
                    await ctx.tr("cogs.mod.vc.unmute.success", member_mention=member.mention)
                )
            except Exception as e:
                await ctx.error(
                    await ctx.tr("cogs.mod.vc.unmute.error", member_mention=member.mention)
                )
        else:
            await log_case(self.bot, ctx.guild.id, ctx.author.id, member.id, "vc_unmute", reason)
            await ctx.warn(f"Unmuted {member.mention} (user is not in a voice channel).")

    @vc.command(name="muteall", description="Mute all users in your voice channel.")
    @FakePerms("mute_members")
    async def vc_muteall(self, ctx: Context):
        if not ctx.author.voice or not ctx.author.voice.channel:
            return await ctx.warn(await ctx.tr("cogs.mod.vc.not_in_voice"))

        channel = ctx.author.voice.channel
        if not author_manages(ctx, channel):
            raise UserError("You need Manage Channels in your voice channel.")
        failed = []
        for member in channel.members:
            if not can_act(ctx, member):
                continue
            try:
                await member.edit(mute=True)
            except Exception as e:
                log.warning("[vc] muteall failed for %s in %s: %s", member.id, ctx.guild.id, e)
                failed.append(member.mention)

        await log_case(
            self.bot,
            ctx.guild.id,
            ctx.author.id,
            channel.id,
            "vc_muteall",
            f"Muted all in {channel.mention}",
        )

        if not failed:
            await ctx.approve(
                await ctx.tr("cogs.mod.vc.muteall.success", channel_mention=channel.mention)
            )
        else:
            await ctx.warn(
                await ctx.tr("cogs.mod.vc.muteall.partial_fail", failed=", ".join(failed))
            )

    @vc.command(name="unmuteall", description="Unmute all users in your voice channel.")
    @FakePerms("mute_members")
    async def vc_unmuteall(self, ctx: Context):
        if not ctx.author.voice or not ctx.author.voice.channel:
            return await ctx.warn(await ctx.tr("cogs.mod.vc.not_in_voice"))

        channel = ctx.author.voice.channel
        if not author_manages(ctx, channel):
            raise UserError("You need Manage Channels in your voice channel.")
        failed = []
        for member in channel.members:
            if not can_act(ctx, member):
                continue
            try:
                await member.edit(mute=False)
            except Exception as e:
                log.warning("[vc] unmuteall failed for %s in %s: %s", member.id, ctx.guild.id, e)
                failed.append(member.mention)

        await log_case(
            self.bot,
            ctx.guild.id,
            ctx.author.id,
            channel.id,
            "vc_unmuteall",
            f"Unmuted all in {channel.mention}",
        )

        if not failed:
            await ctx.approve(
                await ctx.tr("cogs.mod.vc.unmuteall.success", channel_mention=channel.mention)
            )
        else:
            await ctx.warn(
                await ctx.tr("cogs.mod.vc.unmuteall.partial_fail", failed=", ".join(failed))
            )

    @vc.command(
        name="deafen", brief="@wanderer", description="Deafen a user in your voice channel."
    )
    @FakePerms("deafen_members")
    async def vc_deafen(self, ctx: Context, member: discord.Member):
        if not member.voice or not member.voice.channel:
            return await ctx.warn(
                await ctx.tr("cogs.mod.vc.target_not_in_voice", member_mention=member.mention)
            )

        try:
            await member.edit(deafen=True)
            await log_case(
                self.bot,
                ctx.guild.id,
                ctx.author.id,
                member.id,
                "vc_deafen",
                "Deafened in voice channel",
            )
            await ctx.approve(
                await ctx.tr("cogs.mod.vc.deafen.success", member_mention=member.mention)
            )
        except Exception:
            await ctx.error(await ctx.tr("cogs.mod.vc.deafen.error", member_mention=member.mention))

    @vc.command(
        name="undeafen", brief="@wanderer", description="Undeafen a user in your voice channel."
    )
    @FakePerms("deafen_members")
    async def vc_undeafen(self, ctx: Context, member: discord.Member):
        if not member.voice or not member.voice.channel:
            return await ctx.warn(
                await ctx.tr("cogs.mod.vc.target_not_in_voice", member_mention=member.mention)
            )

        try:
            await member.edit(deafen=False)
            await log_case(
                self.bot,
                ctx.guild.id,
                ctx.author.id,
                member.id,
                "vc_undeafen",
                "Undeafened in voice channel",
            )
            await ctx.approve(
                await ctx.tr("cogs.mod.vc.undeafen.success", member_mention=member.mention)
            )
        except Exception:
            await ctx.error(
                await ctx.tr("cogs.mod.vc.undeafen.error", member_mention=member.mention)
            )

    @vc.command(name="deafenall", description="Deafen all users in your voice channel.")
    @FakePerms("deafen_members")
    async def vc_deafenall(self, ctx: Context):
        if not ctx.author.voice or not ctx.author.voice.channel:
            return await ctx.warn(await ctx.tr("cogs.mod.vc.not_in_voice"))

        channel = ctx.author.voice.channel
        if not author_manages(ctx, channel):
            raise UserError("You need Manage Channels in your voice channel.")
        failed = []
        for member in channel.members:
            if not can_act(ctx, member):
                continue
            try:
                await member.edit(deafen=True)
            except Exception as e:
                log.warning("[vc] deafenall failed for %s in %s: %s", member.id, ctx.guild.id, e)
                failed.append(member.mention)

        await log_case(
            self.bot,
            ctx.guild.id,
            ctx.author.id,
            channel.id,
            "vc_deafenall",
            f"Deafened all in {channel.mention}",
        )

        if not failed:
            await ctx.approve(
                await ctx.tr("cogs.mod.vc.deafenall.success", channel_mention=channel.mention)
            )
        else:
            await ctx.warn(
                await ctx.tr("cogs.mod.vc.deafenall.partial_fail", failed=", ".join(failed))
            )

    @vc.command(name="undeafenall", description="Undeafen all users in your voice channel.")
    @FakePerms("deafen_members")
    async def vc_undeafenall(self, ctx: Context):
        if not ctx.author.voice or not ctx.author.voice.channel:
            return await ctx.warn(await ctx.tr("cogs.mod.vc.not_in_voice"))

        channel = ctx.author.voice.channel
        if not author_manages(ctx, channel):
            raise UserError("You need Manage Channels in your voice channel.")
        failed = []
        for member in channel.members:
            if not can_act(ctx, member):
                continue
            try:
                await member.edit(deafen=False)
            except Exception as e:
                log.warning("[vc] undeafenall failed for %s in %s: %s", member.id, ctx.guild.id, e)
                failed.append(member.mention)

        await log_case(
            self.bot,
            ctx.guild.id,
            ctx.author.id,
            channel.id,
            "vc_undeafenall",
            f"Undeafened all in {channel.mention}",
        )

        if not failed:
            await ctx.approve(
                await ctx.tr("cogs.mod.vc.undeafenall.success", channel_mention=channel.mention)
            )
        else:
            await ctx.warn(
                await ctx.tr("cogs.mod.vc.undeafenall.partial_fail", failed=", ".join(failed))
            )

    @vc.command(name="limit", brief="10", description="Set the user limit for your voice channel.")
    @FakePerms("manage_channels")
    async def vc_limit(self, ctx: Context, limit: int):
        if not ctx.author.voice or not ctx.author.voice.channel:
            return await ctx.warn(await ctx.tr("cogs.mod.vc.not_in_voice"))

        try:
            channel = ctx.author.voice.channel
            if not author_manages(ctx, channel):
                raise UserError("You need Manage Channels in your voice channel.")
            await channel.edit(user_limit=limit)
            await ctx.approve(
                await ctx.tr(
                    "cogs.mod.vc.limit.success", channel_mention=channel.mention, limit=limit
                )
            )
        except Exception:
            await ctx.error(await ctx.tr("cogs.mod.vc.limit.error"))

    @vc.command(name="hide", description="Hide your voice channel.")
    @FakePerms("manage_channels")
    async def vc_hide(self, ctx: Context):
        if not ctx.author.voice or not ctx.author.voice.channel:
            return await ctx.warn(await ctx.tr("cogs.mod.vc.not_in_voice"))

        try:
            channel = ctx.author.voice.channel
            if not author_manages(ctx, channel):
                raise UserError("You need Manage Channels in your voice channel.")
            await channel.set_permissions(ctx.guild.default_role, view_channel=False)
            await ctx.approve(
                await ctx.tr("cogs.mod.vc.hide.success", channel_mention=channel.mention)
            )
        except Exception:
            await ctx.error(await ctx.tr("cogs.mod.vc.hide.error"))

    @vc.command(name="unhide", description="Unhide your voice channel.")
    @FakePerms("manage_channels")
    async def vc_unhide(self, ctx: Context):
        if not ctx.author.voice or not ctx.author.voice.channel:
            return await ctx.warn(await ctx.tr("cogs.mod.vc.not_in_voice"))

        try:
            channel = ctx.author.voice.channel
            if not author_manages(ctx, channel):
                raise UserError("You need Manage Channels in your voice channel.")
            await channel.set_permissions(ctx.guild.default_role, view_channel=True)
            await ctx.approve(
                await ctx.tr("cogs.mod.vc.unhide.success", channel_mention=channel.mention)
            )
        except Exception:
            await ctx.error(await ctx.tr("cogs.mod.vc.unhide.error"))

    @vc.command(name="lock", description="Lock your voice channel.")
    @FakePerms("manage_channels")
    async def vc_lock(self, ctx: Context):
        if not ctx.author.voice or not ctx.author.voice.channel:
            return await ctx.warn(await ctx.tr("cogs.mod.vc.not_in_voice"))

        try:
            channel = ctx.author.voice.channel
            if not author_manages(ctx, channel):
                raise UserError("You need Manage Channels in your voice channel.")
            await channel.set_permissions(ctx.guild.default_role, connect=False)
            await ctx.approve(
                await ctx.tr("cogs.mod.vc.lock.success", channel_mention=channel.mention)
            )
        except Exception:
            await ctx.error(await ctx.tr("cogs.mod.vc.lock.error"))

    @vc.command(name="unlock", description="Unlock your voice channel.")
    @FakePerms("manage_channels")
    async def vc_unlock(self, ctx: Context):
        if not ctx.author.voice or not ctx.author.voice.channel:
            return await ctx.warn(await ctx.tr("cogs.mod.vc.not_in_voice"))

        try:
            channel = ctx.author.voice.channel
            if not author_manages(ctx, channel):
                raise UserError("You need Manage Channels in your voice channel.")
            await channel.set_permissions(ctx.guild.default_role, connect=True)
            await ctx.approve(
                await ctx.tr("cogs.mod.vc.unlock.success", channel_mention=channel.mention)
            )
        except Exception:
            await ctx.error(await ctx.tr("cogs.mod.vc.unlock.error"))

    @vc.command(name="rename", brief="my channel", description="Rename your voice channel.")
    @FakePerms("manage_channels")
    async def vc_rename(self, ctx: Context, *, name: str):
        if not ctx.author.voice or not ctx.author.voice.channel:
            return await ctx.warn(await ctx.tr("cogs.mod.vc.not_in_voice"))

        try:
            channel = ctx.author.voice.channel
            if not author_manages(ctx, channel):
                raise UserError("You need Manage Channels in your voice channel.")
            await channel.edit(name=name)
            await ctx.approve(await ctx.tr("cogs.mod.vc.rename.success", name=name))
        except Exception:
            await ctx.error(await ctx.tr("cogs.mod.vc.rename.error"))

    @vc.command(
        name="nickall",
        brief="gamer",
        description="Change the nickname of all users in your voice channel.",
    )
    @FakePerms("manage_nicknames")
    async def vc_nickall(self, ctx: Context, *, nick: str):
        if not ctx.author.voice or not ctx.author.voice.channel:
            return await ctx.warn(await ctx.tr("cogs.mod.vc.not_in_voice"))

        channel = ctx.author.voice.channel
        if not author_manages(ctx, channel):
            raise UserError("You need Manage Channels in your voice channel.")
        failed = []
        for member in channel.members:
            if not can_act(ctx, member):
                continue
            try:
                await member.edit(nick=nick)
            except Exception as e:
                log.warning("[vc] nickall failed for %s in %s: %s", member.id, ctx.guild.id, e)
                failed.append(member.mention)

        if not failed:
            await ctx.approve(
                await ctx.tr(
                    "cogs.mod.vc.nickall.success", channel_mention=channel.mention, nick=nick
                )
            )
        else:
            await ctx.warn(
                await ctx.tr("cogs.mod.vc.nickall.partial_fail", failed=", ".join(failed))
            )

    @vc.command(name="list", description="List all users in your voice channel.")
    async def vc_list(self, ctx: Context):
        if not ctx.author.voice or not ctx.author.voice.channel:
            return await ctx.warn(await ctx.tr("cogs.mod.vc.not_in_voice"))

        channel = ctx.author.voice.channel
        if not author_manages(ctx, channel):
            raise UserError("You need Manage Channels in your voice channel.")
        members = [member.mention for member in channel.members]

        paginator = FullPaginator(
            ctx,
            entries=members,
            embed=Embed(title=await ctx.tr("cogs.mod.vc.list.title", channel_name=channel.name)),
        )
        return await paginator.start()

    @vc.command(name="status", description="Set's voice channel status", brief="chilling")
    @FakePerms("manage_channels")
    async def vc_status(self, ctx: Context, *, status: str):
        if not ctx.author.voice or not ctx.author.voice.channel:
            return await ctx.warn(await ctx.tr("cogs.mod.vc.not_in_voice"))

        channel = ctx.author.voice.channel
        if not author_manages(ctx, channel):
            raise UserError("You need Manage Channels in your voice channel.")
        try:
            await channel.edit(status=status)
            await ctx.approve(await ctx.tr("cogs.mod.vc.status.success", status=status))
        except:
            pass

    @group(name="vcban", invoke_without_command=True, description="Manage voice channel bans.")
    async def vcban(self, ctx: Context) -> Optional[Message]:
        return await ctx.send_help(ctx.command)

    @vcban.command(
        name="setup", help="Set up the vcban role and deny connect in all voice channels."
    )
    @FakePerms("manage_guild")
    async def vcban_setup(self, ctx: Context):
        existing = await self.bot.db.fetchrow(
            "SELECT role_id FROM mod.vcban_config WHERE guild_id = $1",
            ctx.guild.id,
        )
        if existing and existing["role_id"]:
            role = ctx.guild.get_role(existing["role_id"])
            if role:
                return await ctx.warn(await ctx.tr("cogs.mod.vc.already_setup"))

        msg = await ctx.send(await ctx.tr("cogs.mod.vc.setup_started"))

        try:
            role = await ctx.guild.create_role(
                name="VC Banned",
                reason=f"VCban setup by {ctx.author}",
            )
        except discord.Forbidden:
            return await msg.edit(content=await ctx.tr("cogs.mod.vc.setup_failed_role"))

        await self.bot.db.execute(
            """INSERT INTO mod.vcban_config (guild_id, role_id) VALUES ($1, $2)
               ON CONFLICT (guild_id) DO UPDATE SET role_id = EXCLUDED.role_id""",
            ctx.guild.id,
            role.id,
        )

        failed = 0
        for channel in ctx.guild.channels:
            if isinstance(channel, discord.VoiceChannel):
                try:
                    await channel.set_permissions(role, connect=False, reason="VCban setup")
                except discord.Forbidden:
                    failed += 1
                except discord.HTTPException:
                    failed += 1

        if failed:
            await msg.delete()
            await ctx.warn(await ctx.tr("cogs.mod.vc.setup_completed_with_errors", failed=failed))
        else:
            await msg.delete()
            await ctx.approve(await ctx.tr("cogs.mod.vc.setup_completed"))

    @vcban.command(
        name="add", brief="@wanderer", description="Ban a user from joining voice channels."
    )
    @check_vcban_managers()
    async def vcban_add(self, ctx: Context, target: Member) -> Optional[Message]:
        check_hierarchy(ctx, target)
        config = await self.bot.db.fetchrow(
            "SELECT role_id FROM mod.vcban_config WHERE guild_id = $1", ctx.guild.id
        )
        if not config or not config["role_id"]:
            return await ctx.error(await ctx.tr("cogs.mod.vc.not_setup"))

        role = ctx.guild.get_role(config["role_id"])
        if not role:
            return await ctx.error(await ctx.tr("cogs.mod.vc.role_deleted"))

        if role in target.roles:
            return await ctx.error(
                await ctx.tr("cogs.mod.vc.already_banned", target=target.mention)
            )

        try:
            await target.add_roles(role, reason=f"VCbanned by {ctx.author}")
            if target.voice:
                await target.move_to(None, reason="VC banned")
        except discord.Forbidden:
            return await ctx.error(await ctx.tr("cogs.mod.vc.add_role_failed"))

        await self.bot.db.execute(
            """INSERT INTO mod.vc_bans (guild_id, target_id) VALUES ($1, $2) ON CONFLICT DO NOTHING""",
            ctx.guild.id,
            target.id,
        )
        await log_case(
            self.bot, ctx.guild.id, ctx.author.id, target.id, "vcban", "No reason provided"
        )

        from bot.slug.compat import get_command_config, send_dm, send_response

        cfg = await get_command_config(self.bot.db, ctx.guild.id, "vcban")
        extras = {
            "reason": "No reason provided",
        }
        await send_dm(
            ctx, target, cfg, extras, fallback_text=f"You have been VC banned in {ctx.guild.name}."
        )
        return await send_response(
            ctx,
            target,
            cfg,
            extras,
            fallback_text=await ctx.tr(
                "cogs.mod.vc.vcban_add.success", target_mention=target.mention
            ),
        )

    @vcban.command(name="remove", brief="@wanderer", description="Remove a user from vc bans.")
    @check_vcban_managers()
    async def vcban_remove(self, ctx: Context, target: Member) -> Optional[Message]:
        check_hierarchy(ctx, target)
        config = await self.bot.db.fetchrow(
            "SELECT role_id FROM mod.vcban_config WHERE guild_id = $1", ctx.guild.id
        )

        role = None
        if config and config["role_id"]:
            role = ctx.guild.get_role(config["role_id"])

        if role and role in target.roles:
            try:
                await target.remove_roles(role, reason=f"VCban removed by {ctx.author}")
            except discord.Forbidden:
                return await ctx.error(await ctx.tr("cogs.mod.vc.remove_role_failed"))

        result = await self.bot.db.execute(
            """DELETE FROM mod.vc_bans WHERE guild_id = $1 AND target_id = $2""",
            ctx.guild.id,
            target.id,
        )

        if result == "DELETE 0" and not role:
            return await ctx.warn(
                await ctx.tr("cogs.mod.vc.vcban_remove.not_found", target_mention=target.mention)
            )

        await log_case(
            self.bot, ctx.guild.id, ctx.author.id, target.id, "unvcban", "VC Ban removed"
        )
        return await ctx.approve(
            await ctx.tr("cogs.mod.vc.vcban_remove.success", target_mention=target.mention)
        )

    @vcban.command(name="list", aliases=["ls"], description="View all VC banned users.")
    @check_vcban_managers()
    async def vcban_list(self, ctx: Context) -> Optional[Message]:
        config = await self.bot.db.fetchrow(
            "SELECT role_id FROM mod.vcban_config WHERE guild_id = $1", ctx.guild.id
        )
        role_mention = "Not setup"
        if config and config["role_id"]:
            r = ctx.guild.get_role(config["role_id"])
            role_mention = r.mention if r else f"Deleted Role ({config['role_id']})"

        rows = await self.bot.db.fetch(
            "SELECT DISTINCT target_id FROM mod.vc_bans WHERE guild_id = $1 ORDER BY target_id",
            ctx.guild.id,
        )

        entries = []
        for i, row in enumerate(rows, 1):
            target_id = row["target_id"]
            member = ctx.guild.get_member(target_id)
            label = member.mention if member else f"`{target_id}` (left server)"
            entries.append(f"`{i}.` {label}")

        embeds = []
        chunk_size = 10
        desc_prefix = f"**VCban Role:** {role_mention}\n\n**Banned Users:**\n"

        if not entries:
            embed = discord.Embed(
                title=await ctx.tr("cogs.mod.vc.vcban_list.title"),
                description=desc_prefix + await ctx.tr("cogs.mod.vc.vcban_list.empty"),
                color=COLORS.NEUTRAL,
            )
            embeds.append(embed)
        else:
            for i in range(0, len(entries), chunk_size):
                chunk = entries[i : i + chunk_size]
                embed = discord.Embed(
                    title=await ctx.tr("cogs.mod.vc.vcban_list.title"),
                    description=desc_prefix + "\n".join(chunk),
                    color=COLORS.NEUTRAL,
                )
                embed.set_footer(
                    text=f"Page {len(embeds) + 1}/{(len(entries) - 1) // chunk_size + 1}"
                )
                embeds.append(embed)

        paginator = Paginator(ctx, entries=embeds, per_page=1, counter=False)
        return await paginator.start()

    @vcban.group(
        name="managers",
        description="Manage roles and users who can use vcban commands.",
        invoke_without_command=True,
    )
    @FakePerms("manage_guild")
    async def vcban_managers(self, ctx: Context):
        rows = await self.bot.db.fetch(
            "SELECT entity_id, type FROM mod.vcban_managers WHERE guild_id = $1", ctx.guild.id
        )
        if not rows:
            return await ctx.error(await ctx.tr("cogs.mod.vc.no_managers"))

        lines = []
        for r in rows:
            if r["type"] == "user":
                user = ctx.guild.get_member(r["entity_id"])
                lines.append(f"User: {user.mention if user else r['entity_id']}")
            else:
                role = ctx.guild.get_role(r["entity_id"])
                lines.append(f"Role: {role.mention if role else r['entity_id']}")

        embeds = _chunk_embeds(lines, f"VCban Managers ({len(rows)})", 10)
        paginator = Paginator(ctx, entries=embeds, per_page=1, counter=False)
        await paginator.start()

    @vcban_managers.command(
        name="add",
        description="Add a vcban manager.",
    )
    @FakePerms("manage_guild")
    async def vcban_managers_add(self, ctx: Context, target: Union[discord.Member, discord.Role]):
        kind = "role" if isinstance(target, discord.Role) else "user"
        try:
            await self.bot.db.execute(
                "INSERT INTO mod.vcban_managers (guild_id, entity_id, type) VALUES ($1, $2, $3)",
                ctx.guild.id,
                target.id,
                kind,
            )
        except asyncpg.UniqueViolationError:
            return await ctx.error(
                await ctx.tr("cogs.mod.vc.manager_already_added", target=target.mention)
            )

        await ctx.approve(await ctx.tr("cogs.mod.vc.manager_added", target=target.mention))

    @vcban_managers.command(
        name="remove",
        description="Remove a vcban manager.",
    )
    @FakePerms("manage_guild")
    async def vcban_managers_remove(
        self, ctx: Context, target: Union[discord.Member, discord.Role]
    ):
        kind = "role" if isinstance(target, discord.Role) else "user"
        res = await self.bot.db.execute(
            "DELETE FROM mod.vcban_managers WHERE guild_id = $1 AND entity_id = $2 AND type = $3",
            ctx.guild.id,
            target.id,
            kind,
        )
        if res == "DELETE 0":
            return await ctx.error(
                await ctx.tr("cogs.mod.vc.manager_not_found", target=target.mention)
            )

        await ctx.approve(await ctx.tr("cogs.mod.vc.manager_removed", target=target.mention))
