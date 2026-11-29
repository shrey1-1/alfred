# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Adapted to Alfred through .compat.
# ruff: noqa: F403, F405, E501, F401, UP007, UP035, UP045, B904, B006, B008, E731, E741, F841, B007, UP006, E722
from __future__ import annotations

from bot.slug.compat import *


class ThreadMixin(MixinMeta):
    @group(
        name="thread",
        brief="lock #general spam",
        aliases=["threads"],
        description="Commands to manage threads and forum posts.",
        invoke_without_command=True,
    )
    async def thread(self, ctx: Context):
        return await ctx.send_help(ctx.command)

    @thread.command(
        name="lock", brief="#support-chat spam", description="Lock a thread or forum post."
    )
    @FakePerms("manage_threads")
    async def thread_lock(
        self,
        ctx: Context,
        thread: Thread,
        *,
        reason: str = "No reason provided",
    ):
        if thread.locked:
            return await ctx.warn(
                await ctx.tr("cogs.mod.thread.lock.already_locked", thread_mention=thread.mention)
            )

        await thread.edit(locked=True, reason=f"{ctx.author} / {reason}")
        await log_case(self.bot, ctx.guild.id, ctx.author.id, thread.id, "thread_lock", reason)

        return await ctx.approve(
            await ctx.tr("cogs.mod.thread.lock.success", thread_mention=thread.mention)
            + (f"- **{reason}** " if reason != "No reason provided" else ".")
        )

    @thread.command(
        name="unlock", brief="#support-chat resolved", description="Unlock a thread or forum post."
    )
    @FakePerms("manage_threads")
    async def thread_unlock(
        self,
        ctx: Context,
        thread: Thread,
        *,
        reason: str = "No reason provided",
    ):

        if not thread.locked:
            return await ctx.warn(
                await ctx.tr("cogs.mod.thread.unlock.not_locked", thread_mention=thread.mention)
            )

        await thread.edit(
            locked=False,
            reason=f"{ctx.author} / {reason}",
        )
        await log_case(self.bot, ctx.guild.id, ctx.author.id, thread.id, "thread_unlock", reason)

        return await ctx.approve(
            await ctx.tr("cogs.mod.thread.unlock.success", thread_mention=thread.mention)
            + (f" — **{reason}**" if reason != "No reason provided" else ".")
        )

    @thread.command(name="add", brief="@wanderer", description="Add a member to a thread.")
    async def thread_add(
        self,
        ctx: Context,
        member: Annotated[Member, ActionableMember],
    ):
        if not isinstance(ctx.channel, Thread):
            return await ctx.warn(await ctx.tr("cogs.mod.thread.add.not_in_thread"))

        await ctx.channel.add_user(member)
        return await ctx.approve(
            await ctx.tr(
                "cogs.mod.thread.add.success",
                member_mention=member.mention,
                channel_mention=ctx.channel.mention,
            )
        )

    @thread.command(
        name="remove",
        brief="#support-chat @wanderer",
        description="Remove a member from the thread.",
    )
    @FakePerms("manage_threads")
    async def thread_remove(
        self,
        ctx: Context,
        thread: Thread,
        member: Member,
    ):

        await thread.remove_user(member)
        return await ctx.approve(
            await ctx.tr(
                "cogs.mod.thread.remove.success",
                member_mention=member.mention,
                thread_mention=thread.mention,
            )
        )

    @thread.group(
        name="watch",
        brief="#important-thread",
        description="Toggle a thread being watched for archival.",
        invoke_without_command=True,
    )
    @FakePerms("manage_threads")
    async def thread_watch(
        self,
        ctx: Context,
        *,
        thread: Thread,
    ) -> Message:
        try:
            await self.bot.db.execute(
                """INSERT INTO public.thread (guild_id, thread_id) VALUES ($1, $2)""",
                ctx.guild.id,
                thread.id,
            )
        except UniqueViolationError:
            await self.bot.db.execute(
                """DELETE FROM public.thread WHERE guild_id = $1 AND thread_id = $2""",
                ctx.guild.id,
                thread.id,
            )
            return await ctx.approve(
                await ctx.tr("cogs.mod.thread.watch.disabled", thread_mention=thread.mention)
            )

        return await ctx.approve(
            await ctx.tr("cogs.mod.thread.watch.enabled", thread_mention=thread.mention)
        )

    @thread_watch.command(
        name="list", aliases=["ls"], description="View all threads in the server being watched."
    )
    @FakePerms("manage_threads")
    async def thread_watch_list(self, ctx: Context) -> Message:
        channels = [
            f"{thread.mention} (`{thread.id}`)"
            for record in await self.bot.db.fetch(
                """SELECT thread_id FROM public.thread WHERE guild_id = $1""",
                ctx.guild.id,
            )
            if (thread := ctx.guild.get_thread(record["thread_id"]))
        ]
        if not channels:
            return await ctx.warn(await ctx.tr("cogs.mod.thread.watch_list.empty"))

        entries = [f"{i}. {channel}" for i, channel in enumerate(channels, 1)]
        pages = []
        for i in range(0, len(entries), 10):
            embed = discord.Embed(
                title=await ctx.tr("cogs.mod.thread.watch_list.title"),
                description="\n".join(entries[i : i + 10]),
                color=COLORS.NEUTRAL,
            )
            pages.append(embed)

        paginator = Paginator(ctx, entries=pages, per_page=10, counter=False)
        return await paginator.start()
