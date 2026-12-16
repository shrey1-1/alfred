# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Adapted to Alfred through .compat.
# ruff: noqa: F403, F405, E501, F401, UP007, UP035, UP045, B904, B006, B008, E731, E741, F841, B007, UP006, E722
from __future__ import annotations

from bot.slug.compat import *


class ChannelMixin(MixinMeta):
    @group(
        aliases=["slowmo", "slow"],
        invoke_without_command=True,
        brief="#general 1m",
        description="Set the slowmode for a channel.",
    )
    @FakePerms("manage_channels")
    async def slowmode(
        self,
        ctx: Context,
        channel: Optional[TextChannel],
        delay: timedelta = parameter(
            converter=Duration(
                min=timedelta(seconds=0),
                max=timedelta(hours=6),
            ),
        ),
    ) -> Message:

        channel = cast(TextChannel, channel or ctx.channel)
        if not isinstance(channel, TextChannel):
            return await ctx.warn(await ctx.tr("cogs.mod.channel.text_only"))

        if channel.slowmode_delay == delay.seconds:
            return await ctx.warn(
                await ctx.tr(
                    "cogs.mod.channel.slowmode_already_set",
                    channel=channel.mention,
                    delay=precisedelta(delay),
                )
            )

        await channel.edit(slowmode_delay=delay.seconds)
        await log_case(
            self.bot,
            ctx.guild.id,
            ctx.author.id,
            channel.id,
            "slowmode",
            f"Set slowmode to {precisedelta(delay)}",
        )
        return await ctx.approve(
            await ctx.tr(
                "cogs.mod.channel.slowmode_set", channel=channel.mention, delay=precisedelta(delay)
            )
        )

    @slowmode.command(
        name="disable",
        aliases=["off"],
        brief="#info",
        description="Disable slowmode for a channel.",
    )
    @FakePerms("manage_channels")
    async def slowmode_disable(
        self,
        ctx: Context,
        channel: Optional[TextChannel],
    ) -> Message:

        channel = cast(TextChannel, channel or ctx.channel)
        if not isinstance(channel, TextChannel):
            return await ctx.warn("This command can only be used in text channels.")

        if channel.slowmode_delay == 0:
            return await ctx.warn(
                await ctx.tr("cogs.mod.channel.slowmode_not_enabled", channel=channel.mention)
            )

        await channel.edit(slowmode_delay=0)
        await log_case(
            self.bot,
            ctx.guild.id,
            ctx.author.id,
            channel.id,
            "slowmode_disable",
            "Disabled slowmode",
        )
        return await ctx.approve(
            await ctx.tr("cogs.mod.channel.slowmode_disabled", channel=channel.mention)
        )

    @command(
        aliases=["naughty", "sfw"], brief="#corn", description="Mark a channel as NSFW or SFW."
    )
    @FakePerms("manage_channels")
    async def nsfw(
        self,
        ctx: Context,
        channel: Optional[TextChannel],
    ) -> Message:

        channel = cast(TextChannel, channel or ctx.channel)
        if not isinstance(channel, TextChannel):
            return await ctx.warn("This command can only be used in text channels.")

        new_status = not channel.is_nsfw()
        await channel.edit(
            nsfw=new_status,
            reason=f"Changed by {ctx.author.name} ({ctx.author.id})",
        )
        await log_case(
            self.bot, ctx.guild.id, ctx.author.id, channel.id, "nsfw", f"Set NSFW to {new_status}"
        )
        return await ctx.approve(
            await ctx.tr(
                "cogs.mod.channel.nsfw_status_changed",
                channel=channel.mention,
                status="NSFW" if new_status else "SFW",
            )
        )

    @group(invoke_without_command=True, brief="#general hi", description="Set a channel's topic.")
    @FakePerms("manage_channels")
    async def topic(
        self,
        ctx: Context,
        channel: Optional[TextChannel],
        *,
        text: Range[str, 1, 1024],
    ) -> Message:

        channel = cast(TextChannel, channel or ctx.channel)
        if not isinstance(channel, TextChannel):
            return await ctx.warn("This command can only be used in text channels.")

        try:
            await channel.edit(topic=text, reason=f"Changed by {ctx.author.name} ({ctx.author.id})")
            await log_case(
                self.bot,
                ctx.guild.id,
                ctx.author.id,
                channel.id,
                "topic",
                f"Set topic to: {text[:100]}",
            )
        except RateLimited as exc:
            retry_after = timedelta(seconds=exc.retry_after)
            return await ctx.warn(
                await ctx.tr(
                    "cogs.mod.channel.topic_rate_limited", retry_after=precisedelta(retry_after)
                )
            )

        except HTTPException as exc:
            return await ctx.warn(
                await ctx.tr("cogs.mod.channel.topic_update_failed", channel=channel.mention),
                codeblock(exc.text),
            )

        return await ctx.approve(
            await ctx.tr("cogs.mod.channel.topic_updated", channel=channel.mention, text=text)
        )

    @topic.command(
        name="remove",
        aliases=["delete", "del"],
        brief="#general",
        description="Remove a channel's topic.",
    )
    @FakePerms("manage_channels")
    async def topic_remove(
        self,
        ctx: Context,
        channel: Optional[TextChannel],
    ) -> Message:

        channel = cast(TextChannel, channel or ctx.channel)
        if not isinstance(channel, TextChannel):
            return await ctx.warn("This command can only be used in text channels.")

        if not channel.topic:
            return await ctx.warn(
                await ctx.tr("cogs.mod.channel.topic_not_set", channel=channel.mention)
            )

        try:
            await channel.edit(topic="", reason=f"Changed by {ctx.author.name} ({ctx.author.id})")
            await log_case(
                self.bot, ctx.guild.id, ctx.author.id, channel.id, "topic_remove", "Removed topic"
            )
        except RateLimited as exc:
            retry_after = timedelta(seconds=exc.retry_after)
            return await ctx.warn(
                await ctx.tr(
                    "cogs.mod.channel.topic_rate_limited", retry_after=precisedelta(retry_after)
                )
            )

        except HTTPException as exc:
            return await ctx.warn(
                await ctx.tr("cogs.mod.channel.topic_update_failed", channel=channel.mention),
                codeblock(exc.text),
            )

        return await ctx.approve(
            await ctx.tr("cogs.mod.channel.topic_removed", channel=channel.mention)
        )

    @group(
        invoke_without_command=True,
        brief="@wanderer #voice-1",
        description="Drag member(s) to the voice channel.",
    )
    @FakePerms("manage_channels")
    async def drag(
        self,
        ctx: Context,
        *,
        args: str = "",
    ) -> Message:

        raw = (args or "").strip()

        channel: Optional[VoiceChannel | StageChannel] = None
        remaining = raw

        mention = re.search(r"<#(\d+)>", remaining)
        if mention:
            cand = ctx.guild.get_channel(int(mention.group(1)))
            if isinstance(cand, (VoiceChannel, StageChannel)):
                channel = cand
                remaining = (remaining[: mention.start()] + remaining[mention.end() :]).strip()

        if channel is None and remaining:
            voice_channels = [
                c for c in ctx.guild.channels if isinstance(c, (VoiceChannel, StageChannel))
            ]
            lowered = remaining.lower()
            best = None
            best_len = 0
            for vc in voice_channels:
                vname = (vc.name or "").lower()
                if not vname:
                    continue
                if lowered == vname or lowered.endswith(vname) or lowered.endswith(f"#{vname}"):
                    if len(vname) > best_len:
                        best = vc
                        best_len = len(vname)
            if best is not None:
                channel = best
                idx = remaining.lower().rfind(best.name.lower())
                if idx != -1:
                    remaining = (
                        (remaining[:idx] + remaining[idx + len(best.name) :])
                        .strip()
                        .rstrip("#")
                        .strip()
                    )
            else:
                parts = remaining.split()
                if parts and parts[-1].isdigit():
                    cand = ctx.guild.get_channel(int(parts[-1]))
                    if isinstance(cand, (VoiceChannel, StageChannel)):
                        channel = cand
                        remaining = " ".join(parts[:-1]).strip()

        members: list[Member] = []
        seen: set[int] = set()
        converter = ActionableMember()

        async def _try_convert(token: str):
            try:
                return await converter.convert(ctx, token)
            except Exception:
                return None

        if remaining:
            tokens = remaining.split()
            failed: list[str] = []
            for tok in tokens:
                if re.fullmatch(r"<#\d+>", tok):
                    continue
                m = await _try_convert(tok)
                if m is None:
                    failed.append(tok)
                    continue
                if m.id not in seen:
                    seen.add(m.id)
                    members.append(m)
            if not members and failed:
                m = await _try_convert(remaining)
                if m is not None:
                    members = [m]
                    failed = []

            if not members:
                return await ctx.send_help(ctx.command)

        if not channel:
            if not ctx.author.voice or not ctx.author.voice.channel:
                return await ctx.warn(await ctx.tr("cogs.mod.channel.voice_required_or_target"))

            channel = ctx.author.voice.channel

        if not members:
            return await ctx.send_help(ctx.command)

        me = ctx.guild.me
        if me and not channel.permissions_for(me).move_members:
            return await ctx.warn(await ctx.tr("cogs.mod.channel.drag_no_permission"))
        if me and not channel.permissions_for(me).connect:
            return await ctx.warn(
                await ctx.tr("cogs.mod.channel.drag_no_connect", channel=channel.mention)
            )
        if channel.user_limit and len(channel.members) >= channel.user_limit:
            return await ctx.warn(
                await ctx.tr("cogs.mod.channel.drag_channel_full", channel=channel.mention)
            )

        moved: int = 0
        for member in members:
            if member in channel.members:
                continue

            if await is_immune(self.bot, ctx, member):
                continue

            try:
                await member.move_to(
                    channel,
                    reason=f"{ctx.author} dragged member",
                )
            except (NotFound, HTTPException):
                continue

            moved += 1

        return await ctx.approve(
            await ctx.tr(
                "cogs.mod.channel.members_moved",
                count=moved,
                total=len(members),
                plural="s" if moved != 1 else "",
                channel=channel.mention,
            )
        )

    @drag.command(
        name="all",
        aliases=["everyone"],
        brief="#voice",
        description="Move all members to another voice channel.",
    )
    @FakePerms("manage_channels")
    @max_concurrency(1, BucketType.member)
    @cooldown(1, 10, BucketType.member)
    async def drag_all(
        self,
        ctx: Context,
        *,
        channel: VoiceChannel | StageChannel,
    ) -> Message:

        source = ctx.author.voice.channel if ctx.author.voice else None
        if not source:
            return await ctx.warn(await ctx.tr("cogs.mod.channel.voice_required"))

        if source == channel:
            return await ctx.warn(
                await ctx.tr("cogs.mod.channel.already_in_channel", channel=channel.mention)
            )

        me = ctx.guild.me
        if not channel.permissions_for(me).move_members:
            return await ctx.warn(await ctx.tr("cogs.mod.channel.drag_no_permission"))
        if not channel.permissions_for(me).connect:
            return await ctx.warn(
                await ctx.tr("cogs.mod.channel.drag_no_connect", channel=channel.mention)
            )
        if channel.user_limit and len(channel.members) >= channel.user_limit:
            return await ctx.warn(
                await ctx.tr("cogs.mod.channel.drag_channel_full", channel=channel.mention)
            )

        members = [m for m in source.members if m not in channel.members]
        if not members:
            return await ctx.warn(
                await ctx.tr("cogs.mod.channel.already_in_channel", channel=channel.mention)
            )

        moved = 0
        for member in members:
            try:
                await member.move_to(
                    channel,
                    reason=f"{ctx.author} moved all members",
                )
            except NotFound:
                continue
            except HTTPException:
                continue

            moved += 1

        if moved == 0:
            return await ctx.warn(
                await ctx.tr(
                    "cogs.mod.channel.drag_all_failed", total=len(members), channel=channel.mention
                )
            )

        return await ctx.approve(
            await ctx.tr(
                "cogs.mod.channel.members_moved",
                count=moved,
                total=len(members),
                plural="s" if moved != 1 else "",
                channel=channel.mention,
            )
        )

    @command(
        aliases=["mvall"],
        description="Move all members to another voice channel.",
        brief="#Voice 2",
    )
    @FakePerms("manage_channels")
    async def moveall(
        self,
        ctx: Context,
        *,
        channel: VoiceChannel | StageChannel,
    ) -> Message:

        return await ctx.invoke(self.drag_all, channel=channel)

    @command(description="View server audit log entries.", brief="@wanderer channel_create")
    @FakePerms("view_audit_log")
    async def audit(
        self,
        ctx: Context,
        user: Optional[Member | User],
        action: Optional[str],
    ) -> Message:

        _action = (action or "").lower().replace(" ", "_")
        if action and not actions().get(_action):
            text = await ctx.tr("cogs.mod.channel.invalid_audit_action", action=action)
            return await ctx.warn(text)

        entries = []
        async for entry in ctx.guild.audit_logs(
            limit=100,
            user=user or MISSING,
            action=getattr(AuditLogAction, _action, MISSING),
        ):
            target: Optional[str] = None
            try:
                target_obj = entry.target
            except (TypeError, AttributeError):
                target_obj = None
            target_id = getattr(entry, "target_id", None)
            if target_id is None:
                target_id = getattr(entry, "_target_id", None)
            if target_obj is not None:
                with suppress(TypeError):
                    if isinstance(target_obj, GuildChannel):
                        target = f"[#{target_obj}]({target_obj.jump_url})"
                    elif isinstance(target_obj, Role):
                        target = f"@{target_obj}"
                    elif isinstance(target_obj, Object):
                        target = f"`{target_obj.id}`"
                    else:
                        target = str(target_obj)
            elif target_id is not None:
                target = f"`{target_id}`"

            action_text = actions().get(entry.action.name, entry.action.name.replace("_", " "))
            target_text = f"**{target}**" if target and "`" not in target else target or ""
            entries.append(f"**{entry.user}** {action_text} {target_text}".strip())

        if not entries:
            user_text = f" by {user}" if user else ""
            action_text = f" for `{action}`" if action else ""
            text = await ctx.tr(
                "cogs.mod.channel.no_audit_entries", user_text=user_text, action_text=action_text
            )
            return await ctx.warn(text)
        entries_text = [f"`{i}.` {entry}" for i, entry in enumerate(entries, 1)]

        pages = []
        title = await ctx.tr("cogs.mod.channel.audit_log_title")
        for i in range(0, len(entries), 10):
            embed = Embed(
                title=title, color=COLORS.NEUTRAL, description="\n".join(entries_text[i : i + 10])
            )
            pages.append(embed)

        paginator = Paginator(ctx, entries=pages, per_page=1, counter=False)
        return await paginator.start()

    @command(
        brief="@wanderer",
        description="See who invited a member and everyone they invited (tracked since invite logging began).",
    )
    @FakePerms("manage_guild")
    async def invites(self, ctx: Context, *, member: Union[Member, User] = None) -> Message:
        member = member or ctx.author
        row = await self.bot.db.fetchrow(
            "SELECT inviter_id, code, joined_at FROM public.invite_joins"
            " WHERE guild_id = $1 AND member_id = $2",
            ctx.guild.id,
            member.id,
        )
        invited = await self.bot.db.fetch(
            "SELECT member_id, code, joined_at FROM public.invite_joins"
            " WHERE guild_id = $1 AND inviter_id = $2 ORDER BY joined_at DESC",
            ctx.guild.id,
            member.id,
        )
        if row is None:
            by = "Not recorded (joined before tracking began)"
        elif row["inviter_id"]:
            by = f"<@{row['inviter_id']}> (`{row['inviter_id']}`) via `{row['code']}` {format_dt(row['joined_at'], 'R')}"
        else:
            by = "Unknown (vanity URL, expired invite, or simultaneous joins)"
        lines = [
            f"`{i}.` <@{r['member_id']}> (`{r['member_id']}`)"
            f"{'' if ctx.guild.get_member(r['member_id']) else ' · left'}"
            f" · `{r['code']}` {format_dt(r['joined_at'], 'R')}"
            for i, r in enumerate(invited, 1)
        ] or ["Nobody yet."]
        pages = [
            Embed(
                title=f"Invites: {member}",
                color=COLORS.NEUTRAL,
                description=f"**Invited by:** {by}\n\n**Invited ({len(invited)}):**\n"
                + "\n".join(lines[i : i + 10]),
            )
            for i in range(0, len(lines), 10)
        ]
        return await Paginator(ctx, entries=pages, per_page=1, counter=False).start()

    @command(aliases=["newmembers"], brief="10", description="View a list of the newest members.")
    async def newusers(
        self,
        ctx: Context,
        *,
        amount: Range[int, 5, 100] = 10,
    ) -> Message:

        all_members = (
            list(ctx.guild.members) if ctx.guild.chunked else await ctx.guild.chunk(cache=False)
        )

        members = sorted(
            all_members,
            key=lambda member: member.joined_at or ctx.guild.created_at,
            reverse=True,
        )[:amount]

        entries = [
            f"`{i}.` {member.mention} joined {format_dt(member.joined_at or ctx.guild.created_at, 'R')}"
            for i, member in enumerate(members, 1)
        ]

        pages = []
        new_members_title = await ctx.tr("cogs.mod.channel.new_members_title", amount=amount)
        for i in range(0, len(entries), 10):
            embed = Embed(
                title=new_members_title,
                color=COLORS.NEUTRAL,
                description="\n".join(entries[i : i + 10]),
            )
            pages.append(embed)
        paginator = Paginator(ctx, entries=pages, per_page=10, counter=False)
        return await paginator.start()

    @group(
        brief="@wanderer dev",
        aliases=["nick", "n"],
        invoke_without_command=True,
        description="Change a member's nickname.",
    )
    @FakePerms("manage_nicknames")
    async def nickname(
        self,
        ctx: Context,
        member: Annotated[
            Member,
            ActionableMember(
                allow_author=True,
            ),
        ],
        *,
        nickname: Range[str, 1, 32] = None,
    ) -> Optional[Message]:
        if nickname is None:
            return await self.nickname_remove.callback(self, ctx, member)

        if await is_immune(self.bot, ctx, member):
            return

        forcenick = await self.bot.db.fetchval(
            """
            SELECT EXISTS(
                SELECT 1
                FROM forcenick
                WHERE guild_id = $1
                AND user_id = $2
            )
            """,
            ctx.guild.id,
            member.id,
        )
        if forcenick:
            text = await ctx.tr(
                "cogs.mod.channel.nickname_forced", member=member.mention, prefix=ctx.prefix
            )
            return await ctx.warn(text)

        reason = f"Nickname set to {nickname}"
        await log_case(self.bot, ctx.guild.id, ctx.author.id, member.id, "nickname", reason)

        await member.edit(
            nick=nickname,
            reason=f"{ctx.author} ({ctx.author.id})",
        )
        try:
            await ctx.message.add_reaction(EMOJIS.CONTEXT.APPROVE)
        except Exception:
            pass

    @nickname.command(
        brief="@user",
        name="remove",
        aliases=["reset", "rm"],
        description="Reset a member's nickname.",
    )
    @FakePerms("manage_nicknames")
    async def nickname_remove(
        self,
        ctx: Context,
        member: Annotated[
            Member,
            ActionableMember,
        ],
    ) -> None:

        if await is_immune(self.bot, ctx, member):
            return

        reason = "Nickname reset"
        await log_case(self.bot, ctx.guild.id, ctx.author.id, member.id, "nickname_remove", reason)

        await self.bot.db.execute(
            """DELETE FROM public.forcenick WHERE guild_id = $1 AND user_id = $2""",
            ctx.guild.id,
            member.id,
        )

        await member.edit(
            nick=None,
            reason=f"{ctx.author} ({ctx.author.id})",
        )

        await ctx.message.add_reaction(EMOJIS.CONTEXT.APPROVE)

    @nickname.group(
        brief="@zecryon a$$ hole",
        name="force",
        aliases=["lock"],
        invoke_without_command=True,
        description="Force a member's nickname.",
    )
    @FakePerms("manage_nicknames")
    async def nickname_force(
        self,
        ctx: Context,
        member: Annotated[
            Member,
            ActionableMember,
        ],
        *,
        nickname: Range[str, 1, 32] = None,
    ) -> None:
        if nickname is None:
            return await self.nickname_force_cancel.callback(self, ctx, member)

        if await is_immune(self.bot, ctx, member):
            return

        reason = f"Forced nickname to {nickname}"
        await log_case(self.bot, ctx.guild.id, ctx.author.id, member.id, "nickname_force", reason)

        await self.bot.db.execute(
            """INSERT INTO public.forcenick (guild_id, user_id, nickname) VALUES ($1, $2, $3) ON CONFLICT (guild_id, user_id) DO UPDATE SET nickname = EXCLUDED.nickname""",
            ctx.guild.id,
            member.id,
            nickname,
        )

        await member.edit(
            nick=nickname,
            reason=f"{ctx.author} ({ctx.author.id})",
        )

        await ctx.message.add_reaction(EMOJIS.CONTEXT.APPROVE)

    @nickname_force.command(
        name="cancel",
        aliases=["stop"],
        brief="@inturder",
        description="Cancel a member's forced nickname.",
    )
    @FakePerms("manage_nicknames")
    async def nickname_force_cancel(
        self,
        ctx: Context,
        member: Annotated[
            Member,
            ActionableMember,
        ],
    ) -> Optional[Message]:

        reason = "Forced nickname removed"
        await log_case(
            self.bot, ctx.guild.id, ctx.author.id, member.id, "nickname_force_cancel", reason
        )

        await self.bot.db.execute(
            """DELETE FROM public.forcenick WHERE guild_id = $1 AND user_id = $2""",
            ctx.guild.id,
            member.id,
        )

        await member.edit(
            nick=None,
            reason=f"{ctx.author} ({ctx.author.id})",
        )

        await ctx.message.add_reaction(EMOJIS.CONTEXT.APPROVE)
