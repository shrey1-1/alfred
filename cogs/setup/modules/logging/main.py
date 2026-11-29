# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

import asyncio
from typing import Optional, Union

import discord

from bot.slug.compat import MixinMeta
from bot.slug.compat import Paginator
from cogs.setup.modules._header import *
from cogs.setup.listeners.logging import invalidate_log_cache
from cogs.setup.modules.logging.constants import CATEGORY_EVENTS, CATEGORY_NAMES
from cogs.setup.modules.logging.views import MainLoggingHomeView


ALL_EVENTS: list[str] = [
    event_code for cat_events in CATEGORY_EVENTS.values() for event_code in cat_events.keys()
]

EVENT_GROUPS: dict[str, list[str]] = {
    cat: list(cat_events.keys()) for cat, cat_events in CATEGORY_EVENTS.items()
}

_GROUP_CHANNEL_NAMES: dict[str, str] = {
    "messages": "message-logs",
    "channels": "channel-logs",
    "voice": "voice-logs",
    "members": "member-logs",
    "moderation": "mod-logs",
    "roles": "role-logs",
    "server": "server-logs",
    "emojis": "emoji-logs",
    "stickers": "sticker-logs",
    "events": "event-logs",
    "automod": "automod-logs",
    "integrations": "integration-logs",
    "invites": "invite-logs",
    "soundboard": "soundboard-logs",
}

EVENT_ALIASES: dict[str, str] = {
    "message": "messages",
    "msg": "messages",
    "member": "members",
    "role": "roles",
    "channel": "channels",
    "mod": "moderation",
    "moderation": "moderation",
    "case": "mod_action",
    "cases": "mod_action",
    "guild": "server",
    "emoji": "emojis",
    "sticker": "stickers",
    "event": "events",
    "webhook": "integrations",
    "invite": "invites",
}


def _resolve_events(event: str) -> list[str]:
    if event == "all":
        return ALL_EVENTS
    event_key = EVENT_ALIASES.get(event, event)
    if event_key in EVENT_GROUPS:
        return EVENT_GROUPS[event_key]
    if event in ALL_EVENTS:
        return [event]
    return []


class LogMixin(MixinMeta):
    @group(
        name="logging",
        aliases=["logs"],
        description="Configure server event logging.",
        invoke_without_command=True,
    )
    async def logs(
        self,
        ctx: Context,
    ) -> None:
        await ctx.send_help(ctx.command)

    @logs.command(
        name="panel",
        description="Open the interactive logging configuration panel.",
    )
    @FakePerms("manage_guild")
    async def logs_panel(
        self,
        ctx: Context,
    ) -> None:
        view = await MainLoggingHomeView(
            guild_id=ctx.guild.id,
            author_id=ctx.author.id,
            bot=self.bot,
        ).build_home_view(interaction=ctx)
        await ctx.send(view=view)

    @logs.command(
        name="setup",
        description="Set up logging channels in a category or open the logging panel.",
        brief="[category]",
    )
    @FakePerms("manage_guild")
    async def logs_setup(
        self,
        ctx: Context,
        *,
        category: Optional[discord.CategoryChannel] = None,
    ) -> None:
        if category is None:
            view = await MainLoggingHomeView(
                guild_id=ctx.guild.id,
                author_id=ctx.author.id,
                bot=self.bot,
            ).build_home_view(interaction=ctx)
            return await ctx.send(view=view)

        await ctx.neutral(await ctx.tr("config.logging.setup_starting", category=category.name))
        registered = 0
        skipped: list[str] = []
        for group, ch_name in _GROUP_CHANNEL_NAMES.items():
            events = EVENT_GROUPS.get(group, [])
            if not events:
                continue
            try:
                channel = discord.utils.get(category.channels, name=ch_name)
                if not isinstance(channel, discord.TextChannel):
                    overwrites = {
                        ctx.guild.default_role: discord.PermissionOverwrite(view_channel=False),
                    }
                    channel = await asyncio.wait_for(
                        category.create_text_channel(
                            name=ch_name,
                            overwrites=overwrites,
                            reason="Logging setup",
                        ),
                        timeout=20,
                    )
                    await asyncio.sleep(0.75)
                for ev in events:
                    await self.bot.db.execute(
                        """
                        INSERT INTO public.logging (guild_id, event, channel_id)
                        VALUES ($1, $2, $3)
                        ON CONFLICT (guild_id, event) DO UPDATE SET channel_id = $3
                        """,
                        ctx.guild.id,
                        ev,
                        channel.id,
                    )
                registered += len(events)
            except (discord.HTTPException, asyncio.TimeoutError, TimeoutError):
                skipped.append(ch_name)
        invalidate_log_cache(ctx.guild.id)
        msg = await ctx.tr(
            "config.logging.setup_complete", registered=registered, category=category.mention
        )
        if skipped:
            msg += "\n" + await ctx.tr(
                "config.logging.setup_skipped", names=", ".join(f"`{n}`" for n in skipped)
            )
        await ctx.approve(msg)

    @logs.group(
        name="add",
        description="Add logging for specific events.",
        brief="message #logs",
        invoke_without_command=True,
    )
    @FakePerms("manage_guild")
    async def logs_add(
        self,
        ctx: Context,
        event: str,
        channel: discord.TextChannel,
    ) -> None:
        events = _resolve_events(event.lower())
        if not events:
            return await ctx.warn(
                await ctx.tr(
                    "config.logging.invalid_event",
                    event=event,
                    groups=", ".join(f"`{g}`" for g in EVENT_GROUPS),
                )
            )
        for ev in events:
            await self.bot.db.execute(
                """
                INSERT INTO public.logging (guild_id, event, channel_id)
                VALUES ($1, $2, $3)
                ON CONFLICT (guild_id, event) DO UPDATE SET channel_id = $3
                """,
                ctx.guild.id,
                ev,
                channel.id,
            )
        invalidate_log_cache(ctx.guild.id)
        await ctx.approve(
            await ctx.tr("config.logging.added", count=len(events), channel=channel.mention)
        )

    @logs_add.command(
        name="all",
        description="Set all logging events to one channel.",
        brief="#logs",
    )
    @FakePerms("manage_guild")
    async def logs_add_all(
        self,
        ctx: Context,
        channel: discord.TextChannel,
    ) -> None:
        for ev in ALL_EVENTS:
            await self.bot.db.execute(
                """
                INSERT INTO public.logging (guild_id, event, channel_id)
                VALUES ($1, $2, $3)
                ON CONFLICT (guild_id, event) DO UPDATE SET channel_id = $3
                """,
                ctx.guild.id,
                ev,
                channel.id,
            )
        invalidate_log_cache(ctx.guild.id)
        await ctx.approve(
            await ctx.tr("config.logging.added_all", count=len(ALL_EVENTS), channel=channel.mention)
        )

    @logs.group(
        name="remove",
        description="Remove logging for specific events.",
        brief="message",
        invoke_without_command=True,
    )
    @FakePerms("manage_guild")
    async def logs_remove(
        self,
        ctx: Context,
        event: str,
    ) -> None:
        events = _resolve_events(event.lower())
        if not events:
            return await ctx.warn(await ctx.tr("config.logging.invalid_event_short", event=event))
        result = await self.bot.db.execute(
            "DELETE FROM public.logging WHERE guild_id = $1 AND event = ANY($2::text[])",
            ctx.guild.id,
            events,
        )
        removed = int(result.split()[-1])
        if not removed:
            return await ctx.warn(await ctx.tr("config.logging.none_for", event=event))
        invalidate_log_cache(ctx.guild.id)
        await ctx.approve(await ctx.tr("config.logging.removed", count=removed))

    @logs_remove.command(
        name="all",
        description="Stop logging all events.",
    )
    @FakePerms("manage_guild")
    async def logs_remove_all(
        self,
        ctx: Context,
    ) -> None:
        result = await self.bot.db.execute(
            "DELETE FROM public.logging WHERE guild_id = $1",
            ctx.guild.id,
        )
        removed = int(result.split()[-1])
        if not removed:
            return await ctx.warn(await ctx.tr("config.logging.none_configured"))
        invalidate_log_cache(ctx.guild.id)
        await ctx.approve(await ctx.tr("config.logging.removed_all", count=removed))

    async def _remove_group(
        self,
        ctx: Context,
        group: str,
    ) -> None:
        events = EVENT_GROUPS.get(group, [])
        result = await self.bot.db.execute(
            "DELETE FROM public.logging WHERE guild_id = $1 AND event = ANY($2::text[])",
            ctx.guild.id,
            events,
        )
        removed = int(result.split()[-1])
        if not removed:
            return await ctx.warn(await ctx.tr("config.logging.none_for_group", group=group))
        invalidate_log_cache(ctx.guild.id)
        await ctx.approve(await ctx.tr("config.logging.removed_group", count=removed, group=group))

    @logs.command(
        name="list",
        description="List all configured logging channels.",
    )
    @FakePerms("manage_guild")
    async def logs_list(
        self,
        ctx: Context,
    ) -> None:
        rows = await self.bot.db.fetch(
            "SELECT event, channel_id FROM public.logging WHERE guild_id = $1 ORDER BY event",
            ctx.guild.id,
        )
        if not rows:
            return await ctx.neutral(await ctx.tr("config.logging.none_configured"))
        lines = [f"`{row['event']}` → <#{row['channel_id']}>" for row in rows]
        title = await ctx.tr("config.logging.list_title")
        embeds = []
        for chunk in discord.utils.as_chunks(lines, 15):
            embeds.append(
                discord.Embed(
                    title=title,
                    description="\n".join(chunk),
                    color=COLORS.NEUTRAL,
                )
            )
        await Paginator(ctx, entries=embeds).start()

    @logs.group(
        name="ignore",
        description="Manage the logging ignore list.",
        invoke_without_command=True,
    )
    @FakePerms("manage_guild")
    async def logs_ignore(
        self,
        ctx: Context,
    ) -> None:
        await ctx.send_help(ctx.command)

    @logs_ignore.command(
        name="add",
        description="Add a user, role or channel to the logging ignore list.",
        brief="@wanderer/@owners/#pvt",
    )
    @FakePerms("manage_guild")
    async def logs_ignore_add(
        self,
        ctx: Context,
        target: Union[discord.Member, discord.Role, discord.TextChannel],
    ) -> None:
        await self.bot.db.execute(
            "INSERT INTO public.logging_ignore (guild_id, target_id) VALUES ($1, $2) ON CONFLICT DO NOTHING",
            ctx.guild.id,
            target.id,
        )
        invalidate_log_cache(ctx.guild.id)
        await ctx.approve(await ctx.tr("config.logging.ignore_added", target=target))

    @logs_ignore.command(
        name="remove",
        description="Remove a user, role or channel from the logging ignore list.",
        brief="@wanderer/@owners/#pvt",
    )
    @FakePerms("manage_guild")
    async def logs_ignore_remove(
        self,
        ctx: Context,
        target: Union[discord.Member, discord.Role, discord.TextChannel],
    ) -> None:
        result = await self.bot.db.execute(
            "DELETE FROM public.logging_ignore WHERE guild_id = $1 AND target_id = $2",
            ctx.guild.id,
            target.id,
        )
        if result == "DELETE 0":
            return await ctx.warn(await ctx.tr("config.logging.ignore_not_on", target=target))
        invalidate_log_cache(ctx.guild.id)
        await ctx.approve(await ctx.tr("config.logging.ignore_removed", target=target))

    @logs_ignore.command(
        name="list",
        description="View the logging ignore list.",
    )
    @FakePerms("manage_guild")
    async def logs_ignore_list(
        self,
        ctx: Context,
    ) -> None:
        rows = await self.bot.db.fetch(
            "SELECT target_id FROM public.logging_ignore WHERE guild_id = $1",
            ctx.guild.id,
        )
        if not rows:
            return await ctx.neutral(await ctx.tr("config.logging.ignore_list_empty"))
        lines = []
        for row in rows:
            tid = row["target_id"]
            target = (
                ctx.guild.get_member(tid) or ctx.guild.get_role(tid) or ctx.guild.get_channel(tid)
            )
            lines.append(target.mention if target else f"<@{tid}>")
        title = await ctx.tr("config.logging.ignore_list_title")
        embeds = []
        for chunk in discord.utils.as_chunks(lines, 15):
            embeds.append(
                discord.Embed(
                    title=title,
                    description="\n".join(chunk),
                    color=COLORS.NEUTRAL,
                )
            )
        await Paginator(ctx, entries=embeds).start()
