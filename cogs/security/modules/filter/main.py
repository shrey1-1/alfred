# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

import re
from typing import Literal, Optional

import discord

from cogs.security.modules._header import *
from cogs.security.modules.filter.helpers import FilterHelpers


class FilterMixin(FilterHelpers):
    @group(
        name="filter",
        aliases=["automod"],
        description="View a variety of options to help clean chat.",
        brief="",
        invoke_without_command=True,
    )
    async def filter_group(
        self,
        ctx: Context,
    ) -> None:
        await ctx.send_help(ctx.command)

    @filter_group.command(
        name="config",
        description="View the configuration of every filter module.",
    )
    @fakePerms("manage_channels")
    async def filter_config(
        self,
        ctx: Context,
    ) -> None:
        cfg = {
            r["module"]: r
            for r in await self.bot.db.fetch(
                "SELECT module, enabled, log_channel, threshold, window_seconds FROM public.filter_config WHERE guild_id = $1",
                ctx.guild.id,
            )
        }
        exempt = {
            r["module"]: r["n"]
            for r in await self.bot.db.fetch(
                "SELECT module, COUNT(*) AS n FROM public.filter_exempt WHERE guild_id = $1 GROUP BY module",
                ctx.guild.id,
            )
        }
        words = (
            await self.bot.db.fetchval(
                "SELECT COUNT(*) FROM public.filter_words WHERE guild_id = $1",
                ctx.guild.id,
            )
            or 0
        )

        on, off = EMOJIS.CONTEXT.APPROVE, EMOJIS.CONTEXT.DENY
        modules = [
            "words",
            "caps",
            "invites",
            "links",
            "spam",
            "spoilers",
            "musicfiles",
            "massmention",
            "emoji",
            "chatspam",
        ]
        labels = {
            "musicfiles": "music files",
            "massmention": "mass mention",
            "chatspam": "chat spam",
        }
        thresholded = {"caps", "spam", "spoilers", "massmention", "emoji", "chatspam"}

        lines = []
        for m in modules:
            row = cfg.get(m)
            enabled = (words > 0) if m == "words" else bool(row and row["enabled"])

            extras = []
            if row and row["log_channel"]:
                ch = ctx.guild.get_channel(row["log_channel"])
                extras.append(ch.mention if ch else f"`#{row['log_channel']}`")
            if row and m in thresholded:
                if m == "spam":
                    w = row.get("window_seconds") or 5
                    extras.append(f"`{row['threshold']} msg/{w}s`")
                else:
                    extras.append(f"`{row['threshold']}{'%' if m == 'caps' else ''}`")
            if exempt.get(m):
                extras.append(f"`{exempt[m]}` exempt")
            if m == "words" and words:
                extras.append(f"`{words}` words")

            line = f"{on if enabled else off} **{labels.get(m, m)}**"
            if extras:
                line += " — " + " · ".join(extras)
            lines.append(line)

        header = ""
        glog = cfg.get("_global")
        if glog and glog["log_channel"]:
            gcid = glog["log_channel"]
            ch = ctx.guild.get_channel(gcid)
            header = f"fallback log → {ch.mention if ch else f'`#{gcid}`'}\n\n"

        embed = discord.Embed(description=header + "\n".join(lines), color=COLORS.NEUTRAL)
        embed.set_author(name=f"{ctx.guild.name} filter", icon_url=ctx.guild.icon)
        await ctx.send(embed=embed)

    @filter_group.group(
        name="globallog",
        description="Set a fallback log channel used by every filter without one of its own.",
        aliases=["alllogs"],
        brief="#mod-log",
        invoke_without_command=True,
    )
    @fakePerms("manage_channels")
    async def filter_globallog(
        self,
        ctx: Context,
        channel: Optional[discord.TextChannel] = None,
    ) -> None:
        if channel is None:
            row = await self.bot.db.fetchval(
                "SELECT log_channel FROM public.filter_config WHERE guild_id = $1 AND module = '_global'",
                ctx.guild.id,
            )
            if not row:
                return await ctx.neutral(await ctx.tr("cogs.security.filter.globallog.none_set"))
            ch = ctx.guild.get_channel(row)
            return await ctx.neutral(
                await ctx.tr(
                    "cogs.security.filter.globallog.current",
                    channel=ch.mention if ch else f"`#{row}`",
                )
            )
        await self.bot.db.execute(
            """
            INSERT INTO public.filter_config (guild_id, module, enabled, log_channel, threshold)
            VALUES ($1, '_global', FALSE, $2, 0)
            ON CONFLICT (guild_id, module) DO UPDATE SET log_channel = $2
            """,
            ctx.guild.id,
            channel.id,
        )
        self._filter_invalidate(ctx.guild.id)
        await ctx.approve(
            await ctx.tr(
                "cogs.security.filter.globallog.set",
                channel=channel.mention,
            )
        )

    @filter_globallog.command(
        name="remove",
        description="Clear the global filter log channel.",
    )
    @fakePerms("manage_channels")
    async def filter_globallog_remove(
        self,
        ctx: Context,
    ) -> None:
        cleared = await self.bot.db.fetchval(
            "UPDATE public.filter_config SET log_channel = NULL WHERE guild_id = $1 AND module = '_global' RETURNING guild_id",
            ctx.guild.id,
        )
        if not cleared:
            return await ctx.warn(await ctx.tr("cogs.security.filter.globallog.none_to_remove"))
        self._filter_invalidate(ctx.guild.id)
        await ctx.approve(await ctx.tr("cogs.security.filter.globallog.removed"))

    @filter_group.command(
        name="snipe",
        description="Toggle whether deleted, edited, or purged messages are stored for snipe.",
        brief="delete",
    )
    @fakePerms("manage_channels")
    async def filter_snipe(
        self,
        ctx: Context,
        type: Literal["delete", "edit", "purge"],
    ) -> None:
        current = await self.bot.db.fetchval(
            "SELECT enabled FROM public.filter_snipe WHERE guild_id = $1 AND type = $2",
            ctx.guild.id,
            type,
        )
        new = False if current is None else not current
        await self.bot.db.execute(
            """
            INSERT INTO public.filter_snipe (guild_id, type, enabled)
            VALUES ($1, $2, $3)
            ON CONFLICT (guild_id, type) DO UPDATE SET enabled = $3
            """,
            ctx.guild.id,
            type,
            new,
        )
        await ctx.approve(
            await ctx.tr(
                "cogs.security.filter.snipe.toggled",
                type=type,
                state="enabled" if new else "disabled",
            )
        )

    @filter_group.command(
        name="add",
        description="Add a word to the filter.",
        brief="badword",
    )
    @fakePerms("manage_guild")
    async def filter_add(
        self,
        ctx: Context,
        *,
        word: str,
    ) -> None:
        word = word.lower().strip()
        exists = await self.bot.db.fetchval(
            "SELECT 1 FROM public.filter_words WHERE guild_id = $1 AND word = $2",
            ctx.guild.id,
            word,
        )
        if exists:
            return await ctx.warn(
                await ctx.tr("cogs.security.filter.add.already_exists", word=word)
            )
        await self.bot.db.execute(
            "INSERT INTO public.filter_words (guild_id, word, is_regex) VALUES ($1, $2, FALSE)",
            ctx.guild.id,
            word,
        )
        await self.bot.db.execute(
            """
            INSERT INTO public.filter_config (guild_id, module, enabled, log_channel, threshold)
            VALUES ($1, 'words', TRUE, NULL, 5)
            ON CONFLICT (guild_id, module) DO UPDATE SET enabled = TRUE
            """,
            ctx.guild.id,
        )
        self._filter_invalidate(ctx.guild.id)
        await ctx.approve(await ctx.tr("cogs.security.filter.add.success", word=word))

    @filter_group.command(
        name="remove",
        description="Remove a word from the filter.",
        brief="badword",
    )
    @fakePerms("manage_guild")
    async def filter_remove(
        self,
        ctx: Context,
        *,
        word: str,
    ) -> None:
        word = word.lower().strip()
        deleted = await self.bot.db.fetchval(
            "DELETE FROM public.filter_words WHERE guild_id = $1 AND word = $2 RETURNING word",
            ctx.guild.id,
            word,
        )
        if not deleted:
            return await ctx.warn(await ctx.tr("cogs.security.filter.remove.not_found", word=word))
        self._filter_invalidate(ctx.guild.id)
        await ctx.approve(await ctx.tr("cogs.security.filter.remove.success", word=word))

    @filter_group.command(
        name="list",
        description="View a list of filtered words in guild.",
        brief="",
    )
    @fakePerms("manage_channels")
    async def filter_list(
        self,
        ctx: Context,
    ) -> None:
        rows = await self.bot.db.fetch(
            "SELECT word, is_regex FROM public.filter_words WHERE guild_id = $1 ORDER BY word",
            ctx.guild.id,
        )
        if not rows:
            return await ctx.neutral(await ctx.tr("cogs.security.filter.list.empty"))
        lines = [
            f"`{i}.` **{row['word']}**" + ("  `regex`" if row["is_regex"] else "")
            for i, row in enumerate(rows, 1)
        ]
        per_page = 10
        embeds = [
            discord.Embed(
                title=await ctx.tr("cogs.security.filter.list.title", count=len(rows)),
                description="\n".join(chunk),
                color=COLORS.NEUTRAL,
            )
            for chunk in discord.utils.as_chunks(lines, per_page)
        ]
        await Paginator(ctx, entries=embeds).start()

    @filter_group.command(
        name="regex",
        description="Add a regex pattern to the word filter.",
        brief="(discord|dsc)\\.gg/[a-z]+",
    )
    @fakePerms("manage_guild")
    async def filter_regex(
        self,
        ctx: Context,
        *,
        pattern: str,
    ) -> None:
        try:
            re.compile(pattern)
        except re.error as exc:
            return await ctx.warn(await ctx.tr("cogs.security.filter.regex.invalid", error=exc))
        exists = await self.bot.db.fetchval(
            "SELECT 1 FROM public.filter_words WHERE guild_id = $1 AND word = $2",
            ctx.guild.id,
            pattern,
        )
        if exists:
            return await ctx.warn(await ctx.tr("cogs.security.filter.regex.already_exists"))
        await self.bot.db.execute(
            "INSERT INTO public.filter_words (guild_id, word, is_regex) VALUES ($1, $2, TRUE)",
            ctx.guild.id,
            pattern,
        )
        await self.bot.db.execute(
            """
            INSERT INTO public.filter_config (guild_id, module, enabled, log_channel, threshold)
            VALUES ($1, 'words', TRUE, NULL, 5)
            ON CONFLICT (guild_id, module) DO UPDATE SET enabled = TRUE
            """,
            ctx.guild.id,
        )
        self._filter_invalidate(ctx.guild.id)
        await ctx.approve(await ctx.tr("cogs.security.filter.regex.success"))

    @filter_group.command(
        name="whitelist",
        description="Remove a word or pattern from the word filter.",
        brief="badword",
    )
    @fakePerms("manage_guild")
    async def filter_whitelist_word(
        self,
        ctx: Context,
        *,
        word: str,
    ) -> None:
        word = word.lower().strip()
        deleted = await self.bot.db.fetchval(
            "DELETE FROM public.filter_words WHERE guild_id = $1 AND word = $2 RETURNING word",
            ctx.guild.id,
            word,
        )
        if not deleted:
            return await ctx.warn(
                await ctx.tr("cogs.security.filter.whitelist.not_found", word=word)
            )
        self._filter_invalidate(ctx.guild.id)
        await ctx.approve(await ctx.tr("cogs.security.filter.whitelist.success", word=word))

    @filter_group.command(
        name="reset",
        description="Reset all legacy filtered words.",
        brief="",
    )
    @fakePerms("manage_guild")
    async def filter_reset(
        self,
        ctx: Context,
    ) -> None:
        count = (
            await self.bot.db.fetchval(
                "SELECT COUNT(*) FROM public.filter_words WHERE guild_id = $1",
                ctx.guild.id,
            )
            or 0
        )
        if not count:
            return await ctx.warn(await ctx.tr("cogs.security.filter.reset.empty"))
        await self.bot.db.execute(
            "DELETE FROM public.filter_words WHERE guild_id = $1",
            ctx.guild.id,
        )
        await ctx.approve(
            await ctx.tr(
                "cogs.security.filter.reset.success",
                count=count,
                plural="s" if count != 1 else "",
            )
        )

    @filter_group.command(
        name="wordmigrate",
        description="Migrate your filtered words to Discord's Automod.",
        brief="",
    )
    @fakePerms("manage_guild")
    async def filter_wordmigrate(
        self,
        ctx: Context,
    ) -> None:
        rows = await self.bot.db.fetch(
            "SELECT word FROM public.filter_words WHERE guild_id = $1 AND is_regex = FALSE",
            ctx.guild.id,
        )
        if not rows:
            return await ctx.warn(await ctx.tr("cogs.security.filter.wordmigrate.none"))
        words = [r["word"] for r in rows]
        try:
            rules = await ctx.guild.fetch_automod_rules()
            existing = next(
                (r for r in rules if r.trigger.type == discord.AutoModRuleTriggerType.keyword),
                None,
            )
            if existing:
                merged = list(set((existing.trigger.keyword_filter or []) + words))
                await existing.edit(
                    trigger=discord.AutoModTrigger(
                        type=discord.AutoModRuleTriggerType.keyword,
                        keyword_filter=merged,
                    )
                )
            else:
                await ctx.guild.create_automod_rule(
                    name="slug word filter",
                    event_type=discord.AutoModRuleEventType.message_send,
                    trigger=discord.AutoModTrigger(
                        type=discord.AutoModRuleTriggerType.keyword,
                        keyword_filter=words,
                    ),
                    actions=[
                        discord.AutoModRuleAction(
                            type=discord.AutoModRuleActionType.block_message,
                        )
                    ],
                    enabled=True,
                )
        except discord.HTTPException as exc:
            return await ctx.warn(
                await ctx.tr("cogs.security.filter.wordmigrate.failed", error=exc)
            )
        await ctx.approve(
            await ctx.tr(
                "cogs.security.filter.wordmigrate.success",
                count=len(words),
                plural="s" if len(words) != 1 else "",
            )
        )

    @filter_group.group(
        name="exempt",
        description="Exempt roles from the word filter.",
        brief="@Moderators",
        invoke_without_command=True,
    )
    @fakePerms("manage_channels")
    async def filter_exempt_group(
        self,
        ctx: Context,
        role: Optional[discord.Role] = None,
    ) -> None:
        if role is None:
            return await ctx.send_help(ctx.command)
        await self._filter_toggle_exempt(ctx, "words", role)

    @filter_exempt_group.command(
        name="list",
        description="View list of roles exempted from word filter.",
        brief="",
    )
    @fakePerms("manage_channels")
    async def filter_exempt_list(
        self,
        ctx: Context,
    ) -> None:
        await self._filter_list_exempt(ctx, "words")

    @filter_group.group(
        name="logs",
        description="Configure log channel for the words filter.",
        brief="#mod-log",
        invoke_without_command=True,
    )
    @fakePerms("manage_channels")
    async def filter_logs(
        self,
        ctx: Context,
        channel: Optional[discord.TextChannel] = None,
    ) -> None:
        if channel is None:
            return await ctx.send_help(ctx.command)
        await self._filter_set_log(ctx, "words", channel)

    @filter_logs.command(
        name="remove",
        description="Remove the log channel for the words filter.",
        brief="",
    )
    @fakePerms("manage_channels")
    async def filter_logs_remove(
        self,
        ctx: Context,
    ) -> None:
        await self._filter_remove_log(ctx, "words")

    @filter_logs.command(
        name="view",
        description="View the log channel for the words filter.",
        brief="",
    )
    @fakePerms("manage_channels")
    async def filter_logs_view(
        self,
        ctx: Context,
    ) -> None:
        await self._filter_view_log(ctx, "words")

    @filter_group.group(
        name="caps",
        description="Delete messages that contain too many uppercase characters.",
        brief="#mod-log on 70",
        invoke_without_command=True,
    )
    @fakePerms("manage_channels")
    async def filter_caps(
        self,
        ctx: Context,
        channel: Optional[discord.TextChannel] = None,
        setting: Optional[Literal["on", "off"]] = None,
        threshold: int = 70,
    ) -> None:
        if setting is None:
            return await ctx.send_help(ctx.command)
        if not 1 <= threshold <= 100:
            return await ctx.warn(await ctx.tr("cogs.security.filter.caps.threshold_range"))
        enabled = setting == "on"
        await self._filter_configure(ctx, "caps", enabled, channel, threshold)
        log_note = f", logging to {channel.mention}" if channel else ""
        await ctx.approve(
            await ctx.tr(
                "cogs.security.filter.caps.configured",
                state="enabled" if enabled else "disabled",
                log_note=log_note,
                threshold=threshold,
            )
        )

    @filter_caps.group(
        name="exempt",
        description="Exempt roles from the caps filter.",
        brief="@Moderators",
        invoke_without_command=True,
    )
    @fakePerms("manage_channels")
    async def filter_caps_exempt(
        self,
        ctx: Context,
        role: Optional[discord.Role] = None,
    ) -> None:
        if role is None:
            return await ctx.send_help(ctx.command)
        await self._filter_toggle_exempt(ctx, "caps", role)

    @filter_caps_exempt.command(
        name="list",
        description="View list of roles exempted from caps filter.",
        brief="",
    )
    @fakePerms("manage_channels")
    async def filter_caps_exempt_list(
        self,
        ctx: Context,
    ) -> None:
        await self._filter_list_exempt(ctx, "caps")

    @filter_caps.group(
        name="logs",
        description="Configure log channel for the caps filter.",
        brief="#mod-log",
        invoke_without_command=True,
    )
    @fakePerms("manage_channels")
    async def filter_caps_logs(
        self,
        ctx: Context,
        channel: Optional[discord.TextChannel] = None,
    ) -> None:
        if channel is None:
            return await ctx.send_help(ctx.command)
        await self._filter_set_log(ctx, "caps", channel)

    @filter_caps_logs.command(
        name="remove",
        description="Remove the log channel for the caps filter.",
        brief="",
    )
    @fakePerms("manage_channels")
    async def filter_caps_logs_remove(
        self,
        ctx: Context,
    ) -> None:
        await self._filter_remove_log(ctx, "caps")

    @filter_caps_logs.command(
        name="view",
        description="View the log channel for the caps filter.",
        brief="",
    )
    @fakePerms("manage_channels")
    async def filter_caps_logs_view(
        self,
        ctx: Context,
    ) -> None:
        await self._filter_view_log(ctx, "caps")

    @filter_group.group(
        name="invites",
        description="Delete any message that contains a server link.",
        brief="#mod-log on",
        invoke_without_command=True,
    )
    @fakePerms("manage_channels")
    async def filter_invites(
        self,
        ctx: Context,
        channel: Optional[discord.TextChannel] = None,
        setting: Optional[Literal["on", "off"]] = None,
    ) -> None:
        if setting is None:
            return await ctx.send_help(ctx.command)
        enabled = setting == "on"
        await self._filter_configure(ctx, "invites", enabled, channel, None)
        log_note = f", logging to {channel.mention}" if channel else ""
        await ctx.approve(
            await ctx.tr(
                "cogs.security.filter.invites.configured",
                state="enabled" if enabled else "disabled",
                log_note=log_note,
            )
        )

    @filter_invites.group(
        name="exempt",
        description="Exempt roles from the invite filter.",
        brief="@Moderators",
        invoke_without_command=True,
    )
    @fakePerms("manage_channels")
    async def filter_invites_exempt(
        self,
        ctx: Context,
        role: Optional[discord.Role] = None,
    ) -> None:
        if role is None:
            return await ctx.send_help(ctx.command)
        await self._filter_toggle_exempt(ctx, "invites", role)

    @filter_invites_exempt.command(
        name="list",
        description="View list of roles exempted from invites filter.",
        brief="",
    )
    @fakePerms("manage_channels")
    async def filter_invites_exempt_list(
        self,
        ctx: Context,
    ) -> None:
        await self._filter_list_exempt(ctx, "invites")

    @filter_invites.group(
        name="logs",
        description="Configure log channel for the invites filter.",
        brief="#mod-log",
        invoke_without_command=True,
    )
    @fakePerms("manage_channels")
    async def filter_invites_logs(
        self,
        ctx: Context,
        channel: Optional[discord.TextChannel] = None,
    ) -> None:
        if channel is None:
            return await ctx.send_help(ctx.command)
        await self._filter_set_log(ctx, "invites", channel)

    @filter_invites_logs.command(
        name="remove",
        description="Remove the log channel for the invites filter.",
        brief="",
    )
    @fakePerms("manage_channels")
    async def filter_invites_logs_remove(
        self,
        ctx: Context,
    ) -> None:
        await self._filter_remove_log(ctx, "invites")

    @filter_invites_logs.command(
        name="view",
        description="View the log channel for the invites filter.",
        brief="",
    )
    @fakePerms("manage_channels")
    async def filter_invites_logs_view(
        self,
        ctx: Context,
    ) -> None:
        await self._filter_view_log(ctx, "invites")

    @filter_group.group(
        name="links",
        description="Delete any message that contains a link.",
        brief="#mod-log on",
        invoke_without_command=True,
    )
    @fakePerms("manage_channels")
    async def filter_links(
        self,
        ctx: Context,
        channel: Optional[discord.TextChannel] = None,
        setting: Optional[Literal["on", "off"]] = None,
    ) -> None:
        if setting is None:
            return await ctx.send_help(ctx.command)
        enabled = setting == "on"
        await self._filter_configure(ctx, "links", enabled, channel, None)
        log_note = f", logging to {channel.mention}" if channel else ""
        await ctx.approve(
            await ctx.tr(
                "cogs.security.filter.links.configured",
                state="enabled" if enabled else "disabled",
                log_note=log_note,
            )
        )

    @filter_links.group(
        name="exempt",
        description="Exempt roles from the links filter.",
        brief="@Moderators",
        invoke_without_command=True,
    )
    @fakePerms("manage_channels")
    async def filter_links_exempt(
        self,
        ctx: Context,
        role: Optional[discord.Role] = None,
    ) -> None:
        if role is None:
            return await ctx.send_help(ctx.command)
        await self._filter_toggle_exempt(ctx, "links", role)

    @filter_links_exempt.command(
        name="list",
        description="View list of roles exempted from links filter.",
        brief="",
    )
    @fakePerms("manage_channels")
    async def filter_links_exempt_list(
        self,
        ctx: Context,
    ) -> None:
        await self._filter_list_exempt(ctx, "links")

    @filter_links.group(
        name="logs",
        description="Configure log channel for the links filter.",
        brief="#mod-log",
        invoke_without_command=True,
    )
    @fakePerms("manage_channels")
    async def filter_links_logs(
        self,
        ctx: Context,
        channel: Optional[discord.TextChannel] = None,
    ) -> None:
        if channel is None:
            return await ctx.send_help(ctx.command)
        await self._filter_set_log(ctx, "links", channel)

    @filter_links_logs.command(
        name="remove",
        description="Remove the log channel for the links filter.",
        brief="",
    )
    @fakePerms("manage_channels")
    async def filter_links_logs_remove(
        self,
        ctx: Context,
    ) -> None:
        await self._filter_remove_log(ctx, "links")

    @filter_links_logs.command(
        name="view",
        description="View the log channel for the links filter.",
        brief="",
    )
    @fakePerms("manage_channels")
    async def filter_links_logs_view(
        self,
        ctx: Context,
    ) -> None:
        await self._filter_view_log(ctx, "links")

    @filter_links.command(
        name="whitelist",
        description="Whitelist links from the links filter.",
        brief="#mod-log discord.com",
    )
    @fakePerms("manage_channels")
    async def filter_links_whitelist_cmd(
        self,
        ctx: Context,
        channel: Optional[discord.TextChannel] = None,
        *,
        url: str,
    ) -> None:
        url = url.lower().strip()
        if channel:
            await self.bot.db.execute(
                """
                INSERT INTO public.filter_config (guild_id, module, enabled, log_channel, threshold)
                VALUES ($1, 'links', FALSE, $2, 5)
                ON CONFLICT (guild_id, module) DO UPDATE SET log_channel = $2
                """,
                ctx.guild.id,
                channel.id,
            )
            self._filter_invalidate(ctx.guild.id)
        exists = await self.bot.db.fetchval(
            "SELECT 1 FROM public.filter_link_whitelist WHERE guild_id = $1 AND url = $2",
            ctx.guild.id,
            url,
        )
        if exists:
            return await ctx.warn(
                await ctx.tr("cogs.security.filter.links_whitelist.already_exists", url=url)
            )
        await self.bot.db.execute(
            "INSERT INTO public.filter_link_whitelist (guild_id, url) VALUES ($1, $2)",
            ctx.guild.id,
            url,
        )
        log_note = f", log channel set to {channel.mention}" if channel else ""
        await ctx.approve(
            await ctx.tr(
                "cogs.security.filter.links_whitelist.success",
                url=url,
                log_note=log_note,
            )
        )

    @filter_group.group(
        name="spam",
        description="Delete messages from users that send messages too fast.",
        brief="#mod-log on 10 10",
        invoke_without_command=True,
    )
    @fakePerms("manage_channels")
    async def filter_spam(
        self,
        ctx: Context,
        channel: Optional[discord.TextChannel] = None,
        setting: Optional[Literal["on", "off"]] = None,
        threshold: int = 10,
        window: int = 10,
    ) -> None:
        if setting is None:
            return await ctx.send_help(ctx.command)
        if not 2 <= threshold <= 100:
            return await ctx.warn(await ctx.tr("cogs.security.filter.spam.threshold_range"))
        if not 1 <= window <= 300:
            return await ctx.warn(await ctx.tr("cogs.security.filter.spam.window_range"))
        enabled = setting == "on"
        await self._filter_configure(ctx, "spam", enabled, channel, threshold, window)
        log_note = f", logging to {channel.mention}" if channel else ""
        await ctx.approve(
            await ctx.tr(
                "cogs.security.filter.spam.configured",
                state="enabled" if enabled else "disabled",
                log_note=log_note,
                threshold=threshold,
                window=window,
                plural="s" if window != 1 else "",
            )
        )

    @filter_group.command(
        name="punishment",
        aliases=["punish"],
        description="Set what a filter module does when it trips (delete/timeout/warn/kick/ban/none).",
    )
    @fakePerms("manage_guild")
    async def filter_punishment(
        self,
        ctx: Context,
        module: str,
        punishment: Literal["delete", "timeout", "warn", "kick", "ban", "none"],
        duration: Optional[int] = None,
    ) -> None:
        module = module.lower()
        valid = {
            "caps",
            "spam",
            "spoilers",
            "massmention",
            "emoji",
            "invites",
            "links",
            "musicfiles",
            "chatspam",
            "words",
        }
        if module not in valid:
            return await ctx.warn(f"Unknown filter module `{module}`.")
        if punishment == "none":
            await self.bot.db.execute(
                """UPDATE public.filter_config SET punishment = NULL, punish_duration = NULL WHERE guild_id = $1 AND module = $2""",
                ctx.guild.id,
                module,
            )
            self._filter_invalidate(ctx.guild.id)
            return await ctx.approve(f"The `{module}` filter will no longer punish offenders.")
        await self.bot.db.execute(
            """INSERT INTO public.filter_config (guild_id, module, punishment, punish_duration)
               VALUES ($1, $2, $3, $4)
               ON CONFLICT (guild_id, module) DO UPDATE
                   SET punishment = $3, punish_duration = $4""",
            ctx.guild.id,
            module,
            punishment,
            duration,
        )
        self._filter_invalidate(ctx.guild.id)
        extra = f" for {duration}s" if punishment == "timeout" and duration else ""
        await ctx.approve(f"The `{module}` filter will now **{punishment}**{extra} offenders.")

    @filter_group.group(
        name="chatspam",
        description="Punish users who flood low-effort messages without engaging.",
        brief="#mod-log on 10 15",
        invoke_without_command=True,
    )
    @fakePerms("manage_channels")
    async def filter_chatspam(
        self,
        ctx: Context,
        channel: Optional[discord.TextChannel] = None,
        setting: Optional[Literal["on", "off"]] = None,
        threshold: int = 10,
        window: int = 15,
    ) -> None:
        if setting is None:
            return await ctx.send_help(ctx.command)
        if not 4 <= threshold <= 100:
            return await ctx.warn("Threshold must be between 4 and 100 messages.")
        if not 5 <= window <= 300:
            return await ctx.warn("Window must be between 5 and 300 seconds.")
        enabled = setting == "on"
        await self._filter_configure(ctx, "chatspam", enabled, channel, threshold, window)
        log_note = f", logging to {channel.mention}" if channel else ""
        await ctx.approve(
            f"Chat-spam filter {'enabled' if enabled else 'disabled'}{log_note} "
            f"(**{threshold}** low-effort msgs / **{window}s** without engaging)."
        )

    @filter_spam.group(
        name="exempt",
        description="Exempt roles from the antispam filter.",
        brief="@Moderators",
        invoke_without_command=True,
    )
    @fakePerms("manage_channels")
    async def filter_spam_exempt(
        self,
        ctx: Context,
        role: Optional[discord.Role] = None,
    ) -> None:
        if role is None:
            return await ctx.send_help(ctx.command)
        await self._filter_toggle_exempt(ctx, "spam", role)

    @filter_spam_exempt.command(
        name="list",
        description="View list of roles exempted from spam filter.",
        brief="",
    )
    @fakePerms("manage_channels")
    async def filter_spam_exempt_list(
        self,
        ctx: Context,
    ) -> None:
        await self._filter_list_exempt(ctx, "spam")

    @filter_spam.group(
        name="logs",
        description="Configure log channel for the spam filter.",
        brief="#mod-log",
        invoke_without_command=True,
    )
    @fakePerms("manage_channels")
    async def filter_spam_logs(
        self,
        ctx: Context,
        channel: Optional[discord.TextChannel] = None,
    ) -> None:
        if channel is None:
            return await ctx.send_help(ctx.command)
        await self._filter_set_log(ctx, "spam", channel)

    @filter_spam_logs.command(
        name="remove",
        description="Remove the log channel for the spam filter.",
        brief="",
    )
    @fakePerms("manage_channels")
    async def filter_spam_logs_remove(
        self,
        ctx: Context,
    ) -> None:
        await self._filter_remove_log(ctx, "spam")

    @filter_spam_logs.command(
        name="view",
        description="View the log channel for the spam filter.",
        brief="",
    )
    @fakePerms("manage_channels")
    async def filter_spam_logs_view(
        self,
        ctx: Context,
    ) -> None:
        await self._filter_view_log(ctx, "spam")

    @filter_group.group(
        name="spoilers",
        description="Delete any message exceeding the threshold for spoilers.",
        brief="#mod-log on 3",
        invoke_without_command=True,
    )
    @fakePerms("manage_channels")
    async def filter_spoilers(
        self,
        ctx: Context,
        channel: Optional[discord.TextChannel] = None,
        setting: Optional[Literal["on", "off"]] = None,
        threshold: int = 3,
    ) -> None:
        if setting is None:
            return await ctx.send_help(ctx.command)
        if not 1 <= threshold <= 20:
            return await ctx.warn(await ctx.tr("cogs.security.filter.spoilers.threshold_range"))
        enabled = setting == "on"
        await self._filter_configure(ctx, "spoilers", enabled, channel, threshold)
        log_note = f", logging to {channel.mention}" if channel else ""
        await ctx.approve(
            await ctx.tr(
                "cogs.security.filter.spoilers.configured",
                state="enabled" if enabled else "disabled",
                log_note=log_note,
                threshold=threshold,
            )
        )

    @filter_spoilers.group(
        name="exempt",
        description="Exempt roles from the spoilers filter.",
        brief="@Moderators",
        invoke_without_command=True,
    )
    @fakePerms("manage_channels")
    async def filter_spoilers_exempt(
        self,
        ctx: Context,
        role: Optional[discord.Role] = None,
    ) -> None:
        if role is None:
            return await ctx.send_help(ctx.command)
        await self._filter_toggle_exempt(ctx, "spoilers", role)

    @filter_spoilers_exempt.command(
        name="list",
        description="View list of roles exempted from spoilers filter.",
        brief="",
    )
    @fakePerms("manage_channels")
    async def filter_spoilers_exempt_list(
        self,
        ctx: Context,
    ) -> None:
        await self._filter_list_exempt(ctx, "spoilers")

    @filter_spoilers.group(
        name="logs",
        description="Configure log channel for the spoilers filter.",
        brief="#mod-log",
        invoke_without_command=True,
    )
    @fakePerms("manage_channels")
    async def filter_spoilers_logs(
        self,
        ctx: Context,
        channel: Optional[discord.TextChannel] = None,
    ) -> None:
        if channel is None:
            return await ctx.send_help(ctx.command)
        await self._filter_set_log(ctx, "spoilers", channel)

    @filter_spoilers_logs.command(
        name="remove",
        description="Remove the log channel for the spoilers filter.",
        brief="",
    )
    @fakePerms("manage_channels")
    async def filter_spoilers_logs_remove(
        self,
        ctx: Context,
    ) -> None:
        await self._filter_remove_log(ctx, "spoilers")

    @filter_spoilers_logs.command(
        name="view",
        description="View the log channel for the spoilers filter.",
        brief="",
    )
    @fakePerms("manage_channels")
    async def filter_spoilers_logs_view(
        self,
        ctx: Context,
    ) -> None:
        await self._filter_view_log(ctx, "spoilers")

    @filter_group.group(
        name="musicfiles",
        description="Delete any message that contains a music file.",
        brief="#mod-log on",
        invoke_without_command=True,
    )
    @fakePerms("manage_channels")
    async def filter_musicfiles(
        self,
        ctx: Context,
        channel: Optional[discord.TextChannel] = None,
        setting: Optional[Literal["on", "off"]] = None,
    ) -> None:
        if setting is None:
            return await ctx.send_help(ctx.command)
        enabled = setting == "on"
        await self._filter_configure(ctx, "musicfiles", enabled, channel, None)
        log_note = f", logging to {channel.mention}" if channel else ""
        await ctx.approve(
            await ctx.tr(
                "cogs.security.filter.musicfiles.configured",
                state="enabled" if enabled else "disabled",
                log_note=log_note,
            )
        )

    @filter_musicfiles.group(
        name="exempt",
        description="Exempt roles from the music files filter.",
        brief="@Moderators",
        invoke_without_command=True,
    )
    @fakePerms("manage_channels")
    async def filter_musicfiles_exempt(
        self,
        ctx: Context,
        role: Optional[discord.Role] = None,
    ) -> None:
        if role is None:
            return await ctx.send_help(ctx.command)
        await self._filter_toggle_exempt(ctx, "musicfiles", role)

    @filter_musicfiles_exempt.command(
        name="list",
        description="View list of roles exempted from musicfiles filter.",
        brief="",
    )
    @fakePerms("manage_channels")
    async def filter_musicfiles_exempt_list(
        self,
        ctx: Context,
    ) -> None:
        await self._filter_list_exempt(ctx, "musicfiles")

    @filter_musicfiles.group(
        name="logs",
        description="Configure log channel for the musicfiles filter.",
        brief="#mod-log",
        invoke_without_command=True,
    )
    @fakePerms("manage_channels")
    async def filter_musicfiles_logs(
        self,
        ctx: Context,
        channel: Optional[discord.TextChannel] = None,
    ) -> None:
        if channel is None:
            return await ctx.send_help(ctx.command)
        await self._filter_set_log(ctx, "musicfiles", channel)

    @filter_musicfiles_logs.command(
        name="remove",
        description="Remove the log channel for the musicfiles filter.",
        brief="",
    )
    @fakePerms("manage_channels")
    async def filter_musicfiles_logs_remove(
        self,
        ctx: Context,
    ) -> None:
        await self._filter_remove_log(ctx, "musicfiles")

    @filter_musicfiles_logs.command(
        name="view",
        description="View the log channel for the musicfiles filter.",
        brief="",
    )
    @fakePerms("manage_channels")
    async def filter_musicfiles_logs_view(
        self,
        ctx: Context,
    ) -> None:
        await self._filter_view_log(ctx, "musicfiles")

    @filter_group.group(
        name="massmention",
        description="Delete any message exceeding the threshold for user mentions.",
        brief="#mod-log on 5",
        invoke_without_command=True,
    )
    @fakePerms("manage_channels")
    async def filter_massmention(
        self,
        ctx: Context,
        channel: Optional[discord.TextChannel] = None,
        setting: Optional[Literal["on", "off"]] = None,
        threshold: int = 5,
    ) -> None:
        if setting is None:
            return await ctx.send_help(ctx.command)
        if not 1 <= threshold <= 30:
            return await ctx.warn(await ctx.tr("cogs.security.filter.massmention.threshold_range"))
        enabled = setting == "on"
        await self._filter_configure(ctx, "massmention", enabled, channel, threshold)
        log_note = f", logging to {channel.mention}" if channel else ""
        await ctx.approve(
            await ctx.tr(
                "cogs.security.filter.massmention.configured",
                state="enabled" if enabled else "disabled",
                log_note=log_note,
                threshold=threshold,
            )
        )

    @filter_massmention.group(
        name="exempt",
        description="Exempt roles from the mass mention filter.",
        brief="@Moderators",
        invoke_without_command=True,
    )
    @fakePerms("manage_channels")
    async def filter_massmention_exempt(
        self,
        ctx: Context,
        role: Optional[discord.Role] = None,
    ) -> None:
        if role is None:
            return await ctx.send_help(ctx.command)
        await self._filter_toggle_exempt(ctx, "massmention", role)

    @filter_massmention_exempt.command(
        name="list",
        description="View list of roles exempted from massmention filter.",
        brief="",
    )
    @fakePerms("manage_channels")
    async def filter_massmention_exempt_list(
        self,
        ctx: Context,
    ) -> None:
        await self._filter_list_exempt(ctx, "massmention")

    @filter_massmention.group(
        name="logs",
        description="Configure log channel for the massmention filter.",
        brief="#mod-log",
        invoke_without_command=True,
    )
    @fakePerms("manage_channels")
    async def filter_massmention_logs(
        self,
        ctx: Context,
        channel: Optional[discord.TextChannel] = None,
    ) -> None:
        if channel is None:
            return await ctx.send_help(ctx.command)
        await self._filter_set_log(ctx, "massmention", channel)

    @filter_massmention_logs.command(
        name="remove",
        description="Remove the log channel for the massmention filter.",
        brief="",
    )
    @fakePerms("manage_channels")
    async def filter_massmention_logs_remove(
        self,
        ctx: Context,
    ) -> None:
        await self._filter_remove_log(ctx, "massmention")

    @filter_massmention_logs.command(
        name="view",
        description="View the log channel for the massmention filter.",
        brief="",
    )
    @fakePerms("manage_channels")
    async def filter_massmention_logs_view(
        self,
        ctx: Context,
    ) -> None:
        await self._filter_view_log(ctx, "massmention")

    @filter_group.group(
        name="emoji",
        description="Delete any message exceeding the threshold for emojis.",
        brief="#mod-log on 10",
        invoke_without_command=True,
    )
    @fakePerms("manage_channels")
    async def filter_emoji(
        self,
        ctx: Context,
        channel: Optional[discord.TextChannel] = None,
        setting: Optional[Literal["on", "off"]] = None,
        threshold: int = 10,
    ) -> None:
        if setting is None:
            return await ctx.send_help(ctx.command)
        if not 1 <= threshold <= 50:
            return await ctx.warn(await ctx.tr("cogs.security.filter.emoji.threshold_range"))
        enabled = setting == "on"
        await self._filter_configure(ctx, "emoji", enabled, channel, threshold)
        log_note = f", logging to {channel.mention}" if channel else ""
        await ctx.approve(
            await ctx.tr(
                "cogs.security.filter.emoji.configured",
                state="enabled" if enabled else "disabled",
                log_note=log_note,
                threshold=threshold,
            )
        )

    @filter_emoji.group(
        name="exempt",
        description="Exempt roles from the emoji filter.",
        brief="@Moderators",
        invoke_without_command=True,
    )
    @fakePerms("manage_channels")
    async def filter_emoji_exempt(
        self,
        ctx: Context,
        role: Optional[discord.Role] = None,
    ) -> None:
        if role is None:
            return await ctx.send_help(ctx.command)
        await self._filter_toggle_exempt(ctx, "emoji", role)

    @filter_emoji_exempt.command(
        name="list",
        description="View list of roles exempted from emoji filter.",
        brief="",
    )
    @fakePerms("manage_channels")
    async def filter_emoji_exempt_list(
        self,
        ctx: Context,
    ) -> None:
        await self._filter_list_exempt(ctx, "emoji")

    @filter_emoji.group(
        name="logs",
        description="Configure log channel for the emoji filter.",
        brief="#mod-log",
        invoke_without_command=True,
    )
    @fakePerms("manage_channels")
    async def filter_emoji_logs(
        self,
        ctx: Context,
        channel: Optional[discord.TextChannel] = None,
    ) -> None:
        if channel is None:
            return await ctx.send_help(ctx.command)
        await self._filter_set_log(ctx, "emoji", channel)

    @filter_emoji_logs.command(
        name="remove",
        description="Remove the log channel for the emoji filter.",
        brief="",
    )
    @fakePerms("manage_channels")
    async def filter_emoji_logs_remove(
        self,
        ctx: Context,
    ) -> None:
        await self._filter_remove_log(ctx, "emoji")

    @filter_emoji_logs.command(
        name="view",
        description="View the log channel for the emoji filter.",
        brief="",
    )
    @fakePerms("manage_channels")
    async def filter_emoji_logs_view(
        self,
        ctx: Context,
    ) -> None:
        await self._filter_view_log(ctx, "emoji")

    @filter_group.group(
        name="heat",
        description="Configure heat-based automod.",
        invoke_without_command=True,
    )
    @fakePerms("manage_channels")
    async def filter_heat(
        self,
        ctx: Context,
    ) -> None:
        cfg = await self.bot.db.fetchrow(
            "SELECT * FROM public.filter_heat_config WHERE guild_id = $1", ctx.guild.id
        )
        if not cfg:
            return await ctx.neutral("Heat automod is not configured.")
        status = "Enabled" if cfg["enabled"] else "Disabled"
        await ctx.neutral(
            f"**Heat Automod:** {status}\n"
            f"**Max Heat:** {cfg['max_heat']}\n"
            f"**Decay Rate:** {cfg['decay_rate']}/10s\n"
            f"**Strikes Cap:** {cfg['strikes_cap']}"
        )

    @filter_heat.command(
        name="enable",
        description="Enable heat-based automod.",
        brief="",
    )
    @fakePerms("manage_channels")
    async def filter_heat_enable(
        self,
        ctx: Context,
    ) -> None:
        await self.bot.db.execute(
            "INSERT INTO public.filter_heat_config (guild_id, enabled) VALUES ($1, TRUE) ON CONFLICT (guild_id) DO UPDATE SET enabled = TRUE",
            ctx.guild.id,
        )
        await ctx.approve("Heat automod enabled.")

    @filter_heat.command(
        name="disable",
        description="Disable heat-based automod.",
        brief="",
    )
    @fakePerms("manage_channels")
    async def filter_heat_disable(
        self,
        ctx: Context,
    ) -> None:
        await self.bot.db.execute(
            "INSERT INTO public.filter_heat_config (guild_id, enabled) VALUES ($1, FALSE) ON CONFLICT (guild_id) DO UPDATE SET enabled = FALSE",
            ctx.guild.id,
        )
        await ctx.approve("Heat automod disabled.")

    @filter_heat.command(
        name="config",
        description="Configure heat automod settings.",
        brief="",
    )
    @fakePerms("manage_channels")
    async def filter_heat_config_cmd(
        self,
        ctx: Context,
        max_heat: Optional[int] = None,
        decay_rate: Optional[int] = None,
        strikes_cap: Optional[int] = None,
    ) -> None:
        if max_heat is None and decay_rate is None and strikes_cap is None:
            return await ctx.send_help(ctx.command)
        await self.bot.db.execute(
            """
            INSERT INTO public.filter_heat_config (guild_id, max_heat, decay_rate, strikes_cap)
            VALUES ($1, COALESCE($2, 100), COALESCE($3, 10), COALESCE($4, 3))
            ON CONFLICT (guild_id) DO UPDATE
                SET max_heat    = COALESCE($2, filter_heat_config.max_heat),
                    decay_rate  = COALESCE($3, filter_heat_config.decay_rate),
                    strikes_cap = COALESCE($4, filter_heat_config.strikes_cap)
            """,
            ctx.guild.id,
            max_heat,
            decay_rate,
            strikes_cap,
        )
        await ctx.approve("Heat config updated.")
