# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

import io
import time
from contextlib import suppress
from typing import Optional

import discord

from bot.slug.compat import resolve_locale, tr
from bot.slug.log_buffer import LogBuffer
from cogs.security.modules._header import *
from cogs.security.modules.filter.models import (
    FilterConfig,
    GuildFilterState,
)

_filter_cache: dict[int, tuple[float, GuildFilterState]] = {}
_CACHE_TTL: float = 30.0
_LOG_COOLDOWN: dict[int, float] = {}
_LOG_SUPPRESSED: dict[int, int] = {}
_LOG_RATE: float = 1.0
_FILTER_LOG_WINDOW = 4.0
_filter_log_buffer: Optional[LogBuffer] = None


class FilterHelpers(MixinMeta):
    _spam_store: dict[tuple[int, int], list[tuple[float, discord.Message]]] = {}
    _spam_cooldown: dict[tuple[int, int], float] = {}
    _heat_store: dict[tuple[int, int], float] = {}
    _heat_strikes: dict[tuple[int, int], int] = {}
    _heat_last: dict[tuple[int, int], float] = {}

    @staticmethod
    async def _flush_filter_log(key, entries: list) -> None:
        guild, log_ch, module = key
        by_author: dict[int, int] = {}
        by_channel: dict[int, int] = {}
        reasons: list[str] = []
        for e in entries:
            by_author[e["author_id"]] = by_author.get(e["author_id"], 0) + 1
            by_channel[e["channel_id"]] = by_channel.get(e["channel_id"], 0) + 1
            if e["reason"] not in reasons:
                reasons.append(e["reason"])

        bot = guild._state._get_client()
        locale = await resolve_locale(bot, guild_id=guild.id)
        embed = discord.Embed(
            title=await tr("cogs.security.filter.embed_title", locale=locale),
            color=discord.Color.red(),
        )
        embed.add_field(
            name=await tr("cogs.security.filter.module_field", locale=locale),
            value=f"`{module}`",
            inline=True,
        )
        embed.add_field(
            name=await tr("cogs.security.filter.violations_field", locale=locale),
            value=f"`{len(entries)}`",
            inline=True,
        )
        top_authors = sorted(by_author.items(), key=lambda x: -x[1])[:10]
        embed.add_field(
            name=await tr(
                "cogs.security.filter.authors_field", locale=locale, count=len(by_author)
            ),
            value="\n".join(f"<@{uid}> · `{n}`" for uid, n in top_authors)[:1024] or "*none*",
            inline=False,
        )
        top_channels = sorted(by_channel.items(), key=lambda x: -x[1])[:10]
        embed.add_field(
            name=await tr(
                "cogs.security.filter.channels_field", locale=locale, count=len(by_channel)
            ),
            value=" ".join(f"<#{cid}>×{n}" for cid, n in top_channels)[:1024] or "*none*",
            inline=False,
        )
        embed.add_field(
            name=await tr("cogs.security.filter.reasons_field", locale=locale),
            value="\n".join(f"• {r}" for r in reasons[:6])[:1024],
            inline=False,
        )
        deleted_lines: list[str] = []
        for e in entries:
            raw = (e.get("content") or "").replace("\n", " ").strip()
            if raw:
                snippet = discord.utils.escape_markdown(discord.utils.escape_mentions(raw))
                if len(snippet) > 120:
                    snippet = snippet[:120] + "…"
            elif e.get("attachments"):
                snippet = await tr(
                    "cogs.security.filter.deleted_attachments",
                    locale=locale,
                    count=e["attachments"],
                )
            else:
                snippet = await tr("cogs.security.filter.deleted_no_text", locale=locale)
            deleted_lines.append(f"<@{e['author_id']}>: {snippet}")
        if deleted_lines:
            shown = deleted_lines[:8]
            value = "\n".join(shown)
            if len(deleted_lines) > len(shown):
                value += "\n" + await tr(
                    "cogs.security.filter.deleted_more",
                    locale=locale,
                    count=len(deleted_lines) - len(shown),
                )
            embed.add_field(
                name=await tr("cogs.security.filter.deleted_field", locale=locale),
                value=value[:1024],
                inline=False,
            )
        embed.set_footer(text=f"Guild: {guild.id} · window {_FILTER_LOG_WINDOW:g}s")
        embed.timestamp = discord.utils.utcnow()

        collected: list[tuple[bytes, str]] = []
        for e in entries:
            collected.extend(e.get("files") or [])
        collected = collected[:10]
        files = [discord.File(io.BytesIO(data), filename=name) for data, name in collected]
        if len(collected) == 1 and collected[0][1].lower().split(".")[-1] in (
            "png",
            "jpg",
            "jpeg",
            "gif",
            "webp",
        ):
            embed.set_image(url=f"attachment://{collected[0][1]}")

        with suppress(discord.HTTPException):
            await log_ch.send(embed=embed, files=files)

    @staticmethod
    def _get_filter_log_buffer() -> LogBuffer:
        global _filter_log_buffer
        if _filter_log_buffer is None:
            _filter_log_buffer = LogBuffer(
                FilterHelpers._flush_filter_log,
                window_seconds=_FILTER_LOG_WINDOW,
            )
        return _filter_log_buffer

    async def _filter_get_state(self, guild_id: int) -> GuildFilterState:
        entry = _filter_cache.get(guild_id)
        if entry and time.monotonic() < entry[0]:
            return entry[1]
        rows = await self.bot.db.fetch(
            "SELECT module, enabled, log_channel, threshold, window_seconds, punishment, punish_duration FROM public.filter_config WHERE guild_id = $1",
            guild_id,
        )
        exempt_rows = await self.bot.db.fetch(
            "SELECT module, role_id FROM public.filter_exempt WHERE guild_id = $1",
            guild_id,
        )
        configs = {
            row["module"]: FilterConfig(
                module=row["module"],
                enabled=row["enabled"],
                log_channel=row["log_channel"],
                threshold=row["threshold"],
                window_seconds=row["window_seconds"] or 5,
                punishment=row["punishment"]
                if "punishment" in row.keys() and row["punishment"]
                else "delete",
                punish_duration=row["punish_duration"] if "punish_duration" in row.keys() else None,
            )
            for row in rows
        }
        exempt: dict[str, set[int]] = {}
        for row in exempt_rows:
            exempt.setdefault(row["module"], set()).add(row["role_id"])
        state = GuildFilterState(configs=configs, exempt=exempt)
        _filter_cache[guild_id] = (time.monotonic() + _CACHE_TTL, state)
        return state

    def _filter_invalidate(self, guild_id: int) -> None:
        _filter_cache.pop(guild_id, None)

    def _filter_is_exempt(
        self,
        module: str,
        member_roles: set[int],
        exempt: dict[str, set[int]],
    ) -> bool:
        return bool(member_roles & exempt.get(module, set()))

    def _sweep_filter_state(self) -> None:
        """Evict stale entries from the in-memory spam/heat caches."""
        now = time.monotonic()

        stale_cooldowns = [k for k, expires in self._spam_cooldown.items() if expires < now]
        for k in stale_cooldowns:
            self._spam_cooldown.pop(k, None)

        stale_buckets = [
            k for k, bucket in self._spam_store.items() if not bucket or (now - bucket[-1][0]) > 120
        ]
        for k in stale_buckets:
            self._spam_store.pop(k, None)

        chatspam_store = getattr(self, "_chatspam_store", None)
        if chatspam_store:
            stale_cs = [
                k
                for k, bucket in chatspam_store.items()
                if not bucket or (now - bucket[-1][0]) > 120
            ]
            for k in stale_cs:
                chatspam_store.pop(k, None)

        stale_heat = [k for k, ts in self._heat_last.items() if now - ts > 3600]
        for k in stale_heat:
            self._heat_last.pop(k, None)
            self._heat_store.pop(k, None)
            self._heat_strikes.pop(k, None)

    async def _heat_add(self, message: discord.Message, amount: int = 20) -> None:
        guild_id = message.guild.id
        user_id = message.author.id
        key = (guild_id, user_id)

        cfg = await self.bot.db.fetchrow(
            "SELECT * FROM public.filter_heat_config WHERE guild_id = $1",
            guild_id,
        )
        if not cfg or not cfg["enabled"]:
            return

        now = time.monotonic()
        elapsed = now - self._heat_last.get(key, now)
        self._heat_last[key] = now

        current = self._heat_store.get(key, 0.0)
        decay = cfg["decay_rate"] * (elapsed / 10.0)
        current = max(0.0, current - decay)
        current += amount
        self._heat_store[key] = current

        if current >= cfg["max_heat"]:
            self._heat_store.pop(key, None)
            strikes = self._heat_strikes.get(key, 0) + 1
            self._heat_strikes[key] = strikes
            if strikes >= cfg["strikes_cap"]:
                self._heat_strikes.pop(key, None)
                timeout_duration = discord.utils.utcnow() + discord.timedelta(minutes=10)
                try:
                    await message.author.timeout(
                        timeout_duration, reason=f"Heat automod: {int(current)} heat reached"
                    )
                except (discord.Forbidden, discord.HTTPException):
                    pass
            else:
                try:
                    await message.delete()
                except (discord.Forbidden, discord.HTTPException):
                    pass

    async def _filter_act_spam(
        self,
        triggering: discord.Message,
        spam_messages: list[discord.Message],
        reason: str,
        configs: dict[str, FilterConfig],
        module: str = "spam",
    ) -> None:
        await self._heat_add(triggering, 25)
        by_channel: dict[int, list[discord.Message]] = {}
        for msg in spam_messages:
            by_channel.setdefault(msg.channel.id, []).append(msg)

        for ch_msgs in by_channel.values():
            channel = ch_msgs[0].channel
            bulk = [
                m
                for m in ch_msgs
                if (discord.utils.utcnow() - m.created_at).total_seconds() < 14 * 86400
            ]
            singles = [m for m in ch_msgs if m not in bulk]
            if isinstance(channel, discord.TextChannel) and len(bulk) >= 2:
                with suppress(discord.HTTPException):
                    await channel.delete_messages(bulk)
            else:
                singles += bulk
            for m in singles:
                with suppress(discord.NotFound, discord.Forbidden, discord.HTTPException):
                    await m.delete()

        await self._filter_log(triggering, module, reason, configs)
        await self._filter_punish(triggering, module, configs, reason)

    async def _filter_act(
        self,
        message: discord.Message,
        module: str,
        reason: str,
        configs: dict[str, FilterConfig],
    ) -> None:
        await self._heat_add(message, 25)
        attachment_files: list[tuple[bytes, str]] = []
        for attachment in message.attachments[:10]:
            if attachment.size > 8 * 1024 * 1024:
                continue
            try:
                data = await attachment.read()
            except (discord.HTTPException, discord.NotFound):
                continue
            attachment_files.append((data, attachment.filename))
        with suppress(discord.NotFound, discord.Forbidden, discord.HTTPException):
            await message.delete()
        await self._filter_log(message, module, reason, configs, attachment_files)
        await self._filter_punish(message, module, configs, reason)

    async def _filter_punish(
        self,
        message: discord.Message,
        module: str,
        configs: dict[str, FilterConfig],
        reason: str,
    ) -> None:
        cfg = configs.get(module)
        punishment = (cfg.punishment if cfg else "delete") or "delete"
        if punishment == "delete":
            return
        member = message.author
        if not isinstance(member, discord.Member):
            return
        audit = f"Automod ({module}): {reason}"
        try:
            if punishment == "warn":
                from bot.slug.compat import apply_warn

                result = await apply_warn(self.bot, message.guild, member, self.bot.user.id, audit)
                try:
                    await member.send(
                        f"You were warned in **{message.guild.name}**. Reason: {reason}"
                    )
                except (discord.Forbidden, discord.HTTPException):
                    pass
                if result.get("escalated"):
                    try:
                        await message.channel.send(
                            f"{member.mention} was **{result['escalated']}** (warn threshold reached).",
                            delete_after=15,
                        )
                    except (discord.Forbidden, discord.HTTPException):
                        pass
            elif punishment == "timeout":
                secs = cfg.punish_duration if cfg and cfg.punish_duration else 600
                until = discord.utils.utcnow() + discord.timedelta(seconds=secs)
                await member.timeout(until, reason=audit)
            elif punishment == "kick":
                await member.kick(reason=audit)
            elif punishment == "ban":
                await member.ban(reason=audit, delete_message_days=0)
        except (discord.Forbidden, discord.HTTPException):
            pass

    async def _filter_log(
        self,
        message: discord.Message,
        module: str,
        reason: str,
        configs: dict[str, FilterConfig],
        attachment_files: Optional[list[tuple[bytes, str]]] = None,
    ) -> None:
        cfg = configs.get(module)
        log_id = cfg.log_channel if cfg and cfg.log_channel else None
        if not log_id:
            glog = configs.get("_global")
            log_id = glog.log_channel if glog else None
        if not log_id:
            return
        log_ch = message.guild.get_channel(log_id)
        if not isinstance(log_ch, discord.TextChannel):
            return
        self._get_filter_log_buffer().push(
            (message.guild, log_ch, module),
            {
                "author_id": message.author.id,
                "channel_id": message.channel.id,
                "reason": reason,
                "content": message.content or "",
                "attachments": len(message.attachments),
                "files": attachment_files or [],
            },
        )

    async def _filter_toggle_exempt(
        self,
        ctx: Context,
        module: str,
        role: discord.Role,
    ) -> None:
        exists = await self.bot.db.fetchval(
            "SELECT 1 FROM public.filter_exempt WHERE guild_id = $1 AND module = $2 AND role_id = $3",
            ctx.guild.id,
            module,
            role.id,
        )
        if exists:
            await self.bot.db.execute(
                "DELETE FROM public.filter_exempt WHERE guild_id = $1 AND module = $2 AND role_id = $3",
                ctx.guild.id,
                module,
                role.id,
            )
            await ctx.approve(
                await ctx.tr(
                    "cogs.security.filter.exempt_removed", role=role.mention, module=module
                )
            )
        else:
            await self.bot.db.execute(
                "INSERT INTO public.filter_exempt (guild_id, module, role_id) VALUES ($1, $2, $3)",
                ctx.guild.id,
                module,
                role.id,
            )
            await ctx.approve(
                await ctx.tr("cogs.security.filter.exempt_added", role=role.mention, module=module)
            )
        self._filter_invalidate(ctx.guild.id)

    async def _filter_list_exempt(
        self,
        ctx: Context,
        module: str,
    ) -> None:
        rows = await self.bot.db.fetch(
            "SELECT role_id FROM public.filter_exempt WHERE guild_id = $1 AND module = $2",
            ctx.guild.id,
            module,
        )
        if not rows:
            return await ctx.neutral(await ctx.tr("cogs.security.filter.no_exempt", module=module))
        lines = [f"`{i}.` <@&{row['role_id']}>" for i, row in enumerate(rows, 1)]
        embed_title = await ctx.tr(
            "cogs.security.filter.exempt_roles_title", module_title=module.title()
        )
        embeds = [
            discord.Embed(
                title=embed_title,
                description="\n".join(chunk),
                color=COLORS.NEUTRAL,
            )
            for chunk in discord.utils.as_chunks(lines, 15)
        ]
        await Paginator(ctx, entries=embeds).start()

    async def _filter_configure(
        self,
        ctx: Context,
        module: str,
        enabled: bool,
        channel: Optional[discord.TextChannel],
        threshold: Optional[int],
        window_seconds: Optional[int] = None,
    ) -> None:
        await self.bot.db.execute(
            """
            INSERT INTO public.filter_config (guild_id, module, enabled, log_channel, threshold, window_seconds)
            VALUES ($1, $2, $3, $4, COALESCE($5, 5), COALESCE($6, 5))
            ON CONFLICT (guild_id, module) DO UPDATE
                SET enabled = $3,
                    log_channel = COALESCE($4, filter_config.log_channel),
                    threshold = COALESCE($5, filter_config.threshold),
                    window_seconds = COALESCE($6, filter_config.window_seconds)
            """,
            ctx.guild.id,
            module,
            enabled,
            channel.id if channel else None,
            threshold,
            window_seconds,
        )
        self._filter_invalidate(ctx.guild.id)

    async def _filter_set_log(
        self,
        ctx: Context,
        module: str,
        channel: discord.TextChannel,
    ) -> None:
        await self.bot.db.execute(
            """
            INSERT INTO public.filter_config (guild_id, module, enabled, log_channel, threshold)
            VALUES ($1, $2, FALSE, $3, 5)
            ON CONFLICT (guild_id, module) DO UPDATE SET log_channel = $3
            """,
            ctx.guild.id,
            module,
            channel.id,
        )
        self._filter_invalidate(ctx.guild.id)
        await ctx.approve(
            await ctx.tr(
                "cogs.security.filter.log_set", module_title=module.title(), channel=channel.mention
            )
        )

    async def _filter_remove_log(
        self,
        ctx: Context,
        module: str,
    ) -> None:
        updated = await self.bot.db.fetchval(
            "UPDATE public.filter_config SET log_channel = NULL WHERE guild_id = $1 AND module = $2 RETURNING guild_id",
            ctx.guild.id,
            module,
        )
        if not updated:
            return await ctx.warn(
                await ctx.tr("cogs.security.filter.no_log_channel", module=module)
            )
        self._filter_invalidate(ctx.guild.id)
        await ctx.approve(await ctx.tr("cogs.security.filter.log_removed", module=module))

    async def _filter_view_log(
        self,
        ctx: Context,
        module: str,
    ) -> None:
        channel_id = await self.bot.db.fetchval(
            "SELECT log_channel FROM public.filter_config WHERE guild_id = $1 AND module = $2",
            ctx.guild.id,
            module,
        )
        if not channel_id:
            return await ctx.neutral(f"No log channel configured for **{module}** filter.")
        ch = ctx.guild.get_channel(channel_id)
        if ch:
            await ctx.neutral(
                await ctx.tr(
                    "cogs.security.filter.log_view", module_title=module.title(), channel=ch.mention
                )
            )
        else:
            await ctx.neutral(
                await ctx.tr(
                    "cogs.security.filter.log_not_found",
                    module_title=module.title(),
                    channel_id=channel_id,
                )
            )
