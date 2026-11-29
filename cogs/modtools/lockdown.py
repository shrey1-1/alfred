# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Adapted to Alfred through .compat.
# ruff: noqa: F403, F405, E501, F401, UP007, UP035, UP045, B904, B006, B008, E731, E741, F841, B007, UP006, E722
from __future__ import annotations

import asyncio

from bot.slug.compat import *


class LockdownMixin(MixinMeta):
    @group(
        aliases=["lock"],
        invoke_without_command=True,
        brief="#chat locked",
        description="Prevent members from sending messages.",
    )
    @FakePerms("manage_roles")
    async def lockdown(
        self,
        ctx: Context,
        channel: Optional[TextChannel | Thread],
        *,
        reason: str = "No reason provided",
    ) -> Message:
        channel = cast(TextChannel | Thread, channel or ctx.channel)
        lock_role = ctx.guild.get_role(ctx.settings.lock_role_id) or ctx.guild.default_role

        if (
            isinstance(channel, Thread)
            and channel.locked
            or isinstance(channel, TextChannel)
            and channel.overwrites_for(lock_role).send_messages is False
        ):
            return await ctx.warn(
                await ctx.tr("cogs.mod.lockdown.already_locked", channel=channel.mention)
            )

        if isinstance(channel, Thread):
            await channel.edit(
                locked=True,
                reason=f"{ctx.author.name} / {reason}",
            )
        else:
            overwrite = channel.overwrites_for(lock_role)
            overwrite.send_messages = False
            try:
                await channel.set_permissions(
                    lock_role,
                    overwrite=overwrite,
                    reason=f"{ctx.author.name} / {reason}",
                )
            except HTTPException as exc:
                if exc.code in (350003, 350005):
                    return await ctx.warn(
                        await ctx.tr(
                            "cogs.mod.lockdown.onboarding_channel", channel=channel.mention
                        )
                    )
                raise

        await log_case(
            self.bot,
            ctx.guild.id,
            ctx.author.id,
            channel.id,
            "lock",
            reason or "No reason provided",
        )
        return await ctx.approve(
            await ctx.tr("cogs.mod.lockdown.locked_success", channel=channel.mention)
        )

    @lockdown.command(
        name="all",
        brief="for fun",
        description="Prevent members from sending messages in all channels.",
    )
    @FakePerms("manage_roles")
    @max_concurrency(1, BucketType.guild)
    @cooldown(1, 30, BucketType.guild)
    async def lockdown_all(
        self,
        ctx: Context,
        *,
        reason: Optional[str] = None,
    ) -> Message:
        if not ctx.settings.lock_ignore:
            if not await ctx.prompt(
                await ctx.tr("cogs.mod.lockdown_all.confirm_title"),
                await ctx.tr("cogs.mod.lockdown_all.confirm_desc"),
                user=ctx.author,
            ):
                return

        reason_str = (
            f"{ctx.author.name} | {reason} (SERVER LOCKDOWN)"
            if reason
            else f"{ctx.author.name} (SERVER LOCKDOWN)"
        )

        to_lock = [
            ch
            for ch in ctx.guild.text_channels + ctx.guild.voice_channels
            if ch not in ctx.settings.lock_ignore
            and author_manages(ctx, ch)
            and not (
                ch.overwrites_for(ctx.settings.lock_role).send_messages is False
                or (
                    ch.overwrites_for(ctx.settings.lock_role).send_messages is None
                    and ch.category
                    and ch.category.overwrites_for(ctx.settings.lock_role).send_messages is False
                )
            )
        ]

        if not to_lock:
            return await ctx.warn("All channels are already locked.")

        initial_message = await ctx.neutral(await ctx.tr("cogs.mod.lockdown_all.in_progress"))

        async def _apply(ch) -> None:
            overwrite = ch.overwrites_for(ctx.settings.lock_role)
            overwrite.send_messages = False
            try:
                await ch.set_permissions(
                    ctx.settings.lock_role, overwrite=overwrite, reason=reason_str
                )
            except HTTPException:
                pass

        async with ctx.typing():
            start = perf_counter()
            chunks = [to_lock[i : i + 5] for i in range(0, len(to_lock), 5)]
            for i, chunk in enumerate(chunks):
                await asyncio.gather(*[_apply(ch) for ch in chunk])
                if i < len(chunks) - 1:
                    await asyncio.sleep(1.0)

        await log_case(
            self.bot,
            ctx.guild.id,
            ctx.author.id,
            ctx.guild.id,
            "lockdown_all",
            reason or "Server lockdown",
        )

        return await ctx.approve(
            await ctx.tr(
                "cogs.mod.lockdown_all.success",
                count=f"{plural(len(to_lock), md='`'):channel}",
                duration=f"{perf_counter() - start:.2f}",
            ),
            patch=initial_message,
        )

    @lockdown.command(
        name="role",
        brief="@Locked",
        description="Set the role which will be locked from sending messages.",
    )
    @FakePerms("manage_roles")
    async def lockdown_role(
        self,
        ctx: Context,
        *,
        role: Annotated[
            Role,
            SafeRole(
                check_integrated=False,
                allow_default=True,
            ),
        ],
    ) -> Message:
        await ctx.settings.update(lock_role_id=role.id)
        return await ctx.approve(
            await ctx.tr("cogs.mod.lockdown_role.set_success", role=role.mention)
        )

    @lockdown.group(
        name="ignore",
        invoke_without_command=True,
        brief="#notice",
        description="Ignore a channel from being unintentionally locked.",
    )
    @FakePerms("manage_roles")
    async def lockdown_ignore(
        self,
        ctx: Context,
        *,
        channel: TextChannel,
    ) -> Message:
        if channel in ctx.settings.lock_ignore:
            return await ctx.warn(
                await ctx.tr("cogs.mod.lockdown_ignore.already_ignored", channel=channel.mention)
            )

        ctx.settings.lock_ignore_ids.append(channel.id)
        await ctx.settings.update()
        return await ctx.approve(
            await ctx.tr("cogs.mod.lockdown_ignore.added", channel=channel.mention)
        )

    @lockdown_ignore.command(
        name="remove",
        aliases=["delete", "del", "rm"],
        brief="#announcements",
        description="Remove a channel from being ignored.",
    )
    @FakePerms("manage_roles")
    async def lockdown_ignore_remove(
        self,
        ctx: Context,
        *,
        channel: TextChannel,
    ) -> Message:
        if channel not in ctx.settings.lock_ignore:
            return await ctx.warn(
                await ctx.tr("cogs.mod.lockdown_ignore_remove.not_found", channel=channel.mention)
            )

        ctx.settings.lock_ignore_ids.remove(channel.id)
        await ctx.settings.update()
        return await ctx.approve(
            await ctx.tr("cogs.mod.lockdown_ignore_remove.success", channel=channel.mention)
        )

    @lockdown_ignore.command(
        name="list", aliases=["ls"], description="View all channels being ignored."
    )
    @FakePerms("manage_roles")
    async def lockdown_ignore_list(self, ctx: Context) -> Message:
        if not ctx.settings.lock_ignore:
            return await ctx.warn(await ctx.tr("cogs.mod.lockdown_ignore_list.empty"))
        entries = [
            f"`{i}.` {channel.mention} (`{channel.id}`)"
            for i, channel in enumerate(ctx.settings.lock_ignore, 1)
        ]
        pages = []
        for i in range(0, len(entries), 10):
            embed = Embed(
                title=await ctx.tr("cogs.mod.lockdown_ignore_list.title"),
                color=COLORS.NEUTRAL,
                description="\n".join(entries[i : i + 10]),
            )
            pages.append(embed)
        paginator = Paginator(ctx, entries=pages, per_page=1, counter=False)
        return await paginator.start()

    @group(
        aliases=["unlock"],
        invoke_without_command=True,
        brief="#chat unlocked",
        description="Allow members to send messages.",
    )
    @FakePerms("manage_roles")
    async def unlockdown(
        self,
        ctx: Context,
        channel: Optional[TextChannel | Thread],
        *,
        reason: str = "No reason provided",
    ) -> Message:
        channel = cast(TextChannel | Thread, channel or ctx.channel)
        if not isinstance(channel, (TextChannel | Thread)):
            return await ctx.warn(await ctx.tr("cogs.mod.unlockdown.invalid_channel"))

        if (
            isinstance(channel, Thread)
            and not channel.locked
            or isinstance(channel, TextChannel)
            and channel.overwrites_for(ctx.settings.lock_role).send_messages is True
        ):
            return await ctx.warn(
                await ctx.tr("cogs.mod.unlockdown.not_locked", channel=channel.mention)
            )

        if isinstance(channel, Thread):
            await channel.edit(
                locked=False,
                reason=f"{ctx.author.name} / {reason}",
            )
        else:
            overwrite = channel.overwrites_for(ctx.settings.lock_role)
            overwrite.send_messages = True
            await channel.set_permissions(
                ctx.settings.lock_role,
                overwrite=overwrite,
                reason=f"{ctx.author.name} | {reason}",
            )

        await log_case(
            self.bot,
            ctx.guild.id,
            ctx.author.id,
            channel.id,
            "unlock",
            reason or "No reason provided",
        )
        return await ctx.approve(
            await ctx.tr("cogs.mod.unlockdown.success", channel=channel.mention)
        )

    @unlockdown.command(
        name="all", brief="idk why", description="Allow members to send messages in all channels."
    )
    @FakePerms("manage_roles")
    @max_concurrency(1, BucketType.guild)
    @cooldown(1, 30, BucketType.guild)
    async def unlockdown_all(
        self,
        ctx: Context,
        *,
        reason: str = "No reason provided",
    ) -> Message:
        if not ctx.settings.lock_ignore:
            if not await ctx.prompt(
                title=None,
                description=await ctx.tr("cogs.mod.unlockdown_all.confirm"),
                user=ctx.author,
            ):
                return

        initial_message = await ctx.neutral(await ctx.tr("cogs.mod.unlockdown_all.in_progress"))
        async with ctx.typing():
            start = perf_counter()
            for channel in ctx.guild.text_channels + ctx.guild.voice_channels:
                if (
                    channel.id in ctx.settings.lock_ignore_ids
                    or not author_manages(ctx, channel)
                    or channel.overwrites_for(ctx.settings.lock_role).send_messages is True
                    or (
                        channel.overwrites_for(ctx.settings.lock_role).send_messages is None
                        and channel.category
                        and channel.category.overwrites_for(ctx.settings.lock_role).send_messages
                        is True
                    )
                ):
                    continue

                overwrite = channel.overwrites_for(ctx.settings.lock_role)
                overwrite.send_messages = True
                try:
                    await channel.set_permissions(
                        ctx.settings.lock_role,
                        overwrite=overwrite,
                        reason=f"{ctx.author.name} | {reason}",
                    )
                except HTTPException:
                    pass
                await asyncio.sleep(1.5)

        await log_case(
            self.bot,
            ctx.guild.id,
            ctx.author.id,
            ctx.guild.id,
            "unlockdown_all",
            reason or "Lifted server lockdown",
        )

        return await ctx.approve(
            await ctx.tr(
                "cogs.mod.unlockdown_all.success",
                count=f"{plural(len(ctx.guild.text_channels + ctx.guild.voice_channels) - len(ctx.settings.lock_ignore), md='`'):channel}",
                duration=f"{perf_counter() - start:.2f}",
            ),
            patch=initial_message,
        )

    @group(
        aliases=["private"],
        invoke_without_command=True,
        brief="#chat dont look",
        description="Hide a channel from a member or role.",
    )
    @FakePerms("manage_roles")
    async def hide(
        self,
        ctx: Context,
        channel: Optional[TextChannel | VoiceChannel],
        target: Optional[Member | Role],
        *,
        reason: str = "No reason provided",
    ) -> Message:
        channel = cast(TextChannel, channel or ctx.channel)
        if not author_manages(ctx, channel):
            raise UserError("You need Manage Channels in that channel.")
        if not isinstance(channel, (TextChannel, VoiceChannel)):
            return await ctx.warn(await ctx.tr("cogs.mod.hide.invalid_channel"))

        target = target or ctx.settings.lock_role
        await guard_target(ctx, target)

        if channel.overwrites_for(target).read_messages is False:
            return await ctx.warn(
                await ctx.tr(
                    "cogs.mod.hide.already_hidden_targeted",
                    channel=channel.mention,
                    target=target.mention,
                )
                if target != ctx.settings.lock_role
                else await ctx.tr("cogs.mod.hide.already_hidden", channel=channel.mention)
            )

        overwrite = channel.overwrites_for(target)
        overwrite.read_messages = False
        try:
            await channel.set_permissions(
                target,
                overwrite=overwrite,
                reason=f"{ctx.author.name} / {reason}",
            )
        except HTTPException as exc:
            if exc.code in (350003, 350005):
                return await ctx.warn(
                    await ctx.tr("cogs.mod.hide.onboarding_channel", channel=channel.mention)
                )
            raise

        await log_case(
            self.bot,
            ctx.guild.id,
            ctx.author.id,
            channel.id,
            "hide",
            reason or "No reason provided",
        )
        return await ctx.approve(
            await ctx.tr(
                "cogs.mod.hide.success_targeted", channel=channel.mention, target=target.mention
            )
            if target != ctx.settings.lock_role
            else await ctx.tr("cogs.mod.hide.success", channel=channel.mention)
        )

    @hide.command(
        name="all", brief="hide everything", description="Hide all channels from a member or role."
    )
    @FakePerms("manage_roles")
    @max_concurrency(1, BucketType.guild)
    @cooldown(1, 30, BucketType.guild)
    async def hide_all(
        self,
        ctx: Context,
        target: Optional[Member | Role] = None,
        *,
        reason: Optional[str] = None,
    ) -> Message:
        if not ctx.settings.lock_ignore:
            if not await ctx.prompt(
                title=None,
                description=await ctx.tr("cogs.mod.hide_all.confirm"),
                user=ctx.author,
            ):
                return

        target = target or ctx.settings.lock_role
        await guard_target(ctx, target)
        reason_str = f"{ctx.author.name} | {reason}" if reason else ctx.author.name

        to_hide = [
            ch
            for ch in ctx.guild.text_channels + ctx.guild.voice_channels
            if ch not in ctx.settings.lock_ignore
            and author_manages(ctx, ch)
            and not (
                ch.overwrites_for(target).read_messages is False
                or (
                    ch.overwrites_for(target).read_messages is None
                    and ch.category
                    and ch.category.overwrites_for(target).read_messages is False
                )
            )
        ]

        if not to_hide:
            return await ctx.warn("All channels are already hidden.")

        initial_message = await ctx.neutral(await ctx.tr("cogs.mod.hide_all.in_progress"))

        async def _apply(ch) -> None:
            overwrite = ch.overwrites_for(target)
            overwrite.read_messages = False
            try:
                await ch.set_permissions(target, overwrite=overwrite, reason=reason_str)
            except HTTPException:
                pass

        async with ctx.typing():
            start = perf_counter()
            chunks = [to_hide[i : i + 5] for i in range(0, len(to_hide), 5)]
            for i, chunk in enumerate(chunks):
                await asyncio.gather(*[_apply(ch) for ch in chunk])
                if i < len(chunks) - 1:
                    await asyncio.sleep(1.0)

        await log_case(
            self.bot,
            ctx.guild.id,
            ctx.author.id,
            ctx.guild.id,
            "hide_all",
            reason or "Hidden all channels",
        )

        return await ctx.approve(
            await ctx.tr(
                "cogs.mod.hide_all.success",
                count=f"{plural(len(to_hide), md='`'):channel}",
                target=target.mention,
                duration=f"{perf_counter() - start:.2f}",
            ),
            patch=initial_message,
        )

    @group(
        aliases=["unhide"],
        invoke_without_command=True,
        brief="#general",
        description="Unhide a channel from a member or role.",
    )
    @FakePerms("manage_roles")
    async def reveal(
        self,
        ctx: Context,
        channel: Optional[TextChannel | VoiceChannel],
        target: Optional[Member | Role],
        *,
        reason: str = "No reason provided",
    ) -> Message:
        channel = cast(TextChannel, channel or ctx.channel)
        if not author_manages(ctx, channel):
            raise UserError("You need Manage Channels in that channel.")
        if not isinstance(channel, (TextChannel, VoiceChannel)):
            return await ctx.warn(await ctx.tr("cogs.mod.reveal.invalid_channel"))

        target = target or ctx.settings.lock_role
        await guard_target(ctx, target)

        if channel.overwrites_for(target).read_messages is True:
            return await ctx.warn(
                await ctx.tr(
                    "cogs.mod.reveal.already_revealed_targeted",
                    channel=channel.mention,
                    target=target.mention,
                )
                if target != ctx.settings.lock_role
                else await ctx.tr("cogs.mod.reveal.already_revealed", channel=channel.mention)
            )

        overwrite = channel.overwrites_for(target)
        overwrite.read_messages = True
        await channel.set_permissions(
            target,
            overwrite=overwrite,
            reason=f"{ctx.author.name} | {reason}",
        )

        await log_case(
            self.bot,
            ctx.guild.id,
            ctx.author.id,
            channel.id,
            "reveal",
            reason or "No reason provided",
        )
        return await ctx.approve(
            await ctx.tr(
                "cogs.mod.reveal.success_targeted", channel=channel.mention, target=target.mention
            )
            if target != ctx.settings.lock_role
            else await ctx.tr("cogs.mod.reveal.success", channel=channel.mention)
        )

    @reveal.command(
        name="all",
        brief="reveal everything",
        description="Reveal all channels to a member or role.",
    )
    @FakePerms("manage_roles")
    @max_concurrency(1, BucketType.guild)
    @cooldown(1, 30, BucketType.guild)
    async def reveal_all(
        self,
        ctx: Context,
        target: Optional[Member | Role] = None,
        *,
        reason: Optional[str] = None,
    ) -> Message:
        if not ctx.settings.lock_ignore:
            if not await ctx.prompt(
                title=None,
                description=await ctx.tr("cogs.mod.reveal_all.confirm"),
                user=ctx.author,
            ):
                return

        target = target or ctx.settings.lock_role
        await guard_target(ctx, target)
        reason_str = f"{ctx.author.name} | {reason}" if reason else ctx.author.name

        to_reveal = [
            ch
            for ch in ctx.guild.text_channels + ctx.guild.voice_channels
            if ch not in ctx.settings.lock_ignore
            and author_manages(ctx, ch)
            and not (
                ch.overwrites_for(target).read_messages is True
                or (
                    ch.overwrites_for(target).read_messages is None
                    and ch.category
                    and ch.category.overwrites_for(target).read_messages is True
                )
            )
        ]

        if not to_reveal:
            return await ctx.warn("All channels are already visible.")

        initial_message = await ctx.neutral(await ctx.tr("cogs.mod.reveal_all.in_progress"))

        async def _apply(ch) -> None:
            overwrite = ch.overwrites_for(target)
            overwrite.read_messages = True
            try:
                await ch.set_permissions(target, overwrite=overwrite, reason=reason_str)
            except HTTPException:
                pass

        async with ctx.typing():
            start = perf_counter()
            chunks = [to_reveal[i : i + 5] for i in range(0, len(to_reveal), 5)]
            for i, chunk in enumerate(chunks):
                await asyncio.gather(*[_apply(ch) for ch in chunk])
                if i < len(chunks) - 1:
                    await asyncio.sleep(1.0)

        await log_case(
            self.bot,
            ctx.guild.id,
            ctx.author.id,
            ctx.guild.id,
            "reveal_all",
            reason or "Revealed all channels",
        )

        return await ctx.approve(
            await ctx.tr(
                "cogs.mod.reveal_all.success",
                count=f"{plural(len(to_reveal), md='`'):channel}",
                target=target.mention,
                duration=f"{perf_counter() - start:.2f}",
            ),
            patch=initial_message,
        )
