# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

import asyncio
import io
import time
from contextlib import suppress
from datetime import datetime, timezone
from typing import Any, Optional, Sequence, Union

import discord
from discord.ext.commands import Cog

import re
from bot.slug.compat import MixinMeta
from bot.slug.compat import COLORS, EMOJIS


_webhook_cache: dict[int, discord.Webhook] = {}
_WEBHOOK_FAIL_TTL = 300.0


def _fail_until_dict(bot) -> dict[int, float]:
    """Survives cog reloads by living on the bot object."""
    d = getattr(bot, "_log_webhook_fail_until", None)
    if d is None:
        d = {}
        bot._log_webhook_fail_until = d
    return d


_MAX_QUEUE = 1000
_SEND_INTERVAL = 1.0
_BATCH_DRAIN_WAIT = 2.0
_BATCH_MAX_EMBEDS = 10
_CRITICAL_EVENTS = frozenset(
    {
        "message_bulk_delete",
        "member_ban",
        "member_unban",
        "member_update",
        "member_roles_update",
        "role_create",
        "role_delete",
        "channel_delete",
    }
)

_LOG_CFG_TTL = 30.0
_log_cfg_cache: dict[int, tuple[float, dict[str, int]]] = {}
_log_ignore_cache: dict[int, tuple[float, frozenset[int]]] = {}

_AUDIT_CACHE_TTL = 3.0
_AUDIT_FORCE_MIN = 1.0
_AUDIT_FETCH_CONCURRENCY = 4


# guild_id -> {code: (uses, max_uses, inviter_id)}; diffed on join to find the invite used.
_invite_cache: dict[int, dict[str, tuple[int, int, Optional[int]]]] = {}
_invite_locks: dict[int, asyncio.Lock] = {}


def _find_used_invite(
    before: dict[str, tuple[int, int, Optional[int]]],
    after: dict[str, tuple[int, int, Optional[int]]],
) -> Optional[str]:
    """The one invite whose use count went up, or one that vanished by hitting max uses."""
    grew = [c for c, (uses, _, _) in after.items() if uses > before.get(c, (0, 0, None))[0]]
    if grew:
        return grew[0] if len(grew) == 1 else None  # several joins at once: ambiguous
    used_up = [c for c, (uses, mx, _) in before.items() if c not in after and mx and uses + 1 >= mx]
    return used_up[0] if len(used_up) == 1 else None


def invalidate_log_cache(guild_id: int) -> None:
    _log_cfg_cache.pop(guild_id, None)
    _log_ignore_cache.pop(guild_id, None)


def _ts(dt: Optional[datetime] = None) -> str:
    if dt is None:
        dt = datetime.now(timezone.utc)
    return discord.utils.format_dt(dt, style="f")


def _short_ts(dt: Optional[datetime] = None) -> str:
    if dt is None:
        dt = datetime.now(timezone.utc)
    return discord.utils.format_dt(dt, style="R")


class LogListenersMixin(MixinMeta):
    _log_queues: dict[int, asyncio.Queue] = {}
    _log_workers: dict[int, asyncio.Task] = {}

    _audit_fetch_sem: asyncio.Semaphore = asyncio.Semaphore(_AUDIT_FETCH_CONCURRENCY)
    _audit_cache: dict[tuple[int, int], tuple[float, list[discord.AuditLogEntry]]] = {}
    _audit_locks: dict[tuple[int, int], asyncio.Lock] = {}

    async def cog_unload(self) -> None:
        for task in list(self._log_workers.values()):
            if not task.done():
                task.cancel()
        self._log_workers.clear()
        self._log_queues.clear()
        with suppress(Exception):
            await super().cog_unload()

    async def _get_log_webhook(
        self,
        channel: discord.TextChannel,
    ) -> Optional[discord.Webhook]:
        if channel.id in _webhook_cache:
            return _webhook_cache[channel.id]
        fail_until = _fail_until_dict(self.bot)
        if time.monotonic() < fail_until.get(channel.id, 0.0):
            return None
        fail_until[channel.id] = time.monotonic() + 35.0
        try:
            for wh in await channel.webhooks():
                if wh.user and wh.user.id == self.bot.user.id:
                    _webhook_cache[channel.id] = wh
                    fail_until.pop(channel.id, None)
                    return wh
            wh = await channel.create_webhook(
                name=f"{self.bot.user.name} logs",
                reason="Logging webhook",
            )
            _webhook_cache[channel.id] = wh
            fail_until.pop(channel.id, None)
            return wh
        except discord.HTTPException:
            fail_until[channel.id] = time.monotonic() + _WEBHOOK_FAIL_TTL
            return None

    async def _log_channel_worker(
        self,
        channel_id: int,
    ) -> None:
        queue = self._log_queues[channel_id]
        while True:
            try:
                first = await asyncio.wait_for(queue.get(), timeout=30.0)
            except asyncio.TimeoutError:
                if queue.empty():
                    self._log_queues.pop(channel_id, None)
                    self._log_workers.pop(channel_id, None)
                    return
                continue

            batch = [first]
            queue.task_done()
            try:
                deadline = asyncio.get_event_loop().time() + _BATCH_DRAIN_WAIT
                while len(batch) < _BATCH_MAX_EMBEDS:
                    remaining = deadline - asyncio.get_event_loop().time()
                    if remaining <= 0:
                        break
                    try:
                        more = await asyncio.wait_for(queue.get(), timeout=remaining)
                    except asyncio.TimeoutError:
                        break
                    batch.append(more)
                    queue.task_done()
            except Exception:
                pass

            embeds = [b[0] for b in batch][:10]
            files: list[discord.File] = []
            for item_entry in batch:
                file_list = item_entry[1] if len(item_entry) > 1 else []
                for file_bytes, file_name in file_list:
                    files.append(discord.File(io.BytesIO(file_bytes), filename=file_name))

            view = None
            views = [b[2] for b in batch if len(b) > 2 and b[2] is not None]
            if len(views) == 1:
                view = views[0]
            elif len(views) > 1:
                view = discord.ui.View(timeout=None)
                for v in views:
                    for child in v.children:
                        if len(view.children) < 25:
                            view.add_item(child)

            channel = self.bot.get_channel(channel_id)
            if isinstance(channel, discord.TextChannel):
                wh = await self._get_log_webhook(channel)
                if wh:
                    kwargs: dict = {
                        "embeds": embeds,
                        "username": f"{self.bot.user.name} logs",
                        "avatar_url": self.bot.user.display_avatar.url,
                    }
                    if files:
                        kwargs["files"] = files[:10]
                    if view and len(view.children) > 0:
                        kwargs["view"] = view
                    try:
                        await wh.send(**kwargs)
                    except discord.HTTPException:
                        _webhook_cache.pop(channel_id, None)
                        _fail_until_dict(self.bot)[channel_id] = (
                            time.monotonic() + _WEBHOOK_FAIL_TTL
                        )
            await asyncio.sleep(_SEND_INTERVAL)

    async def _get_log_cfg(
        self,
        guild_id: int,
    ) -> dict[str, int]:
        entry = _log_cfg_cache.get(guild_id)
        if entry and time.monotonic() < entry[0]:
            return entry[1]
        rows = await self.bot.db.fetch(
            "SELECT event, channel_id FROM public.logging WHERE guild_id = $1",
            guild_id,
        )
        cfg = {r["event"]: r["channel_id"] for r in rows}
        _log_cfg_cache[guild_id] = (time.monotonic() + _LOG_CFG_TTL, cfg)
        return cfg

    async def _get_log_ignore(
        self,
        guild_id: int,
    ) -> frozenset[int]:
        entry = _log_ignore_cache.get(guild_id)
        if entry and time.monotonic() < entry[0]:
            return entry[1]
        rows = await self.bot.db.fetch(
            "SELECT target_id FROM public.logging_ignore WHERE guild_id = $1",
            guild_id,
        )
        ids = frozenset(r["target_id"] for r in rows)
        _log_ignore_cache[guild_id] = (time.monotonic() + _LOG_CFG_TTL, ids)
        return ids

    async def _log_event(
        self,
        guild_id: int,
        event: str,
        embed: discord.Embed,
        ignore_ids: Optional[list[int]] = None,
        files: Optional[list[tuple[bytes, str]]] = None,
        view: Optional[discord.ui.View] = None,
    ) -> None:
        cfg = await self._get_log_cfg(guild_id)
        channel_id = cfg.get(event)
        if not channel_id:
            if event == "member_roles_update":
                channel_id = cfg.get("member_update") or cfg.get("member_join")
            elif event == "member_nickname_update":
                channel_id = cfg.get("member_update") or cfg.get("member_join")
        if not channel_id:
            return
        if ignore_ids:
            ignored = await self._get_log_ignore(guild_id)
            if ignored.intersection(ignore_ids):
                return
        if channel_id not in self._log_queues:
            self._log_queues[channel_id] = asyncio.Queue(maxsize=_MAX_QUEUE)
            self._log_workers[channel_id] = asyncio.create_task(
                self._log_channel_worker(channel_id)
            )
        queue = self._log_queues[channel_id]
        item = (embed, files or [], view)
        priority = bool(files) or event in _CRITICAL_EVENTS
        try:
            queue.put_nowait(item)
        except asyncio.QueueFull:
            if not priority:
                return
            # Make room by shedding the oldest routine entry, then enqueue.
            with suppress(asyncio.QueueEmpty):
                queue.get_nowait()
                queue.task_done()
            with suppress(asyncio.QueueFull):
                queue.put_nowait(item)

    def _log_embed(
        self,
        title: str,
        description: str,
        fields: Optional[list[tuple]] = None,
        footer: Optional[str] = None,
        color: int = COLORS.NEUTRAL,
        author: Optional[Union[discord.Member, discord.User]] = None,
        thumbnail: Optional[str] = None,
    ) -> discord.Embed:
        embed = discord.Embed(
            title=title,
            description=description,
            color=color,
            timestamp=datetime.now(timezone.utc),
        )
        if author is not None:
            with suppress(Exception):
                embed.set_author(
                    name=str(author),
                    icon_url=author.display_avatar.url,
                )
        if fields:
            for field in fields:
                if len(field) == 3:
                    name, value, inline = field
                else:
                    name, value = field
                    inline = False
                embed.add_field(name=name, value=str(value)[:1024], inline=inline)
        if footer:
            embed.set_footer(text=footer)
        if thumbnail:
            embed.set_thumbnail(url=thumbnail)
        return embed

    async def _audit_entries(
        self,
        guild: discord.Guild,
        action: discord.AuditLogAction,
        *,
        force: bool = False,
    ) -> list[discord.AuditLogEntry]:
        key = (guild.id, getattr(action, "value", action))
        now = time.monotonic()

        if force:
            cached = self._audit_cache.get(key)
            if cached and now - cached[0] < _AUDIT_FORCE_MIN:
                return cached[1]
        else:
            cached = self._audit_cache.get(key)
            if cached and now - cached[0] < _AUDIT_CACHE_TTL:
                return cached[1]

        lock = self._audit_locks.get(key)
        if lock is None:
            lock = asyncio.Lock()
            self._audit_locks[key] = lock
        async with lock:
            now = time.monotonic()
            cached = self._audit_cache.get(key)
            if cached:
                age = now - cached[0]
                if (force and age < _AUDIT_FORCE_MIN) or (not force and age < _AUDIT_CACHE_TTL):
                    return cached[1]

            entries: list[discord.AuditLogEntry] = []
            async with self._audit_fetch_sem:
                async for entry in guild.audit_logs(limit=6, action=action):
                    entries.append(entry)

            if len(self._audit_cache) > 2048:
                cutoff = time.monotonic() - _AUDIT_CACHE_TTL
                for stale_key, (stamp, _) in list(self._audit_cache.items()):
                    if stamp < cutoff:
                        self._audit_cache.pop(stale_key, None)

            self._audit_cache[key] = (time.monotonic(), entries)
            return entries

    async def _audit_entry(
        self,
        guild: discord.Guild,
        action: discord.AuditLogAction,
        *,
        target_id: Optional[int] = None,
        check=None,
        retries: int = 1,
    ) -> Optional[discord.AuditLogEntry]:
        """
        Return the most recent matching audit-log entry within ~12s, or None.
        Skips entirely (no API call) when we lack the View Audit Log permission.
        Fetches are shared per guild/action for a few seconds so a burst of
        gateway events cannot turn into a burst of audit-log API calls.
        """
        me = guild.me
        if me is None or not me.guild_permissions.view_audit_log:
            return None

        for attempt in range(retries + 1):
            try:
                entries = await self._audit_entries(guild, action, force=attempt > 0)
            except (discord.Forbidden, discord.HTTPException):
                return None

            now = datetime.now(timezone.utc)
            for entry in entries:
                if (now - entry.created_at).total_seconds() > 12:
                    break
                if target_id is not None and getattr(entry.target, "id", None) != target_id:
                    continue
                if check is not None and not check(entry):
                    continue
                return entry

            # Only wait/retry when the lookup returned nothing at all. If it
            # returned entries that simply do not match this target, retrying
            # would only add API calls during a flood.
            if entries or attempt >= retries:
                return None
            await asyncio.sleep(1.2)
        return None

    @staticmethod
    async def _fetch_attachment_files(
        attachments: list[discord.Attachment],
        embed: discord.Embed,
        *,
        max_files: int = 10,
        max_size: int = 8 * 1024 * 1024,
    ) -> list[tuple[bytes, str]]:
        files: list[tuple[bytes, str]] = []
        for attachment in attachments[:max_files]:
            if attachment.size > max_size:
                continue
            try:
                data = await attachment.read()
            except Exception:
                continue
            files.append((data, attachment.filename))
        if len(files) == 1 and files[0][1].lower().split(".")[-1] in (
            "png",
            "jpg",
            "jpeg",
            "gif",
            "webp",
        ):
            embed.set_image(url=f"attachment://{files[0][1]}")
        return files

    @staticmethod
    def _actor_fields(entry: Optional[discord.AuditLogEntry]) -> list[tuple]:
        if not entry or not entry.user:
            return []
        out: list[tuple] = [
            ("Moderator", f"{entry.user.mention} ( {entry.user.id} )", False),
        ]
        if entry.reason:
            out.append(("Reason", entry.reason[:1024], False))
        return out

    @Cog.listener("on_guild_channel_pins_update")
    async def _log_pins_update(
        self,
        channel: Union[discord.TextChannel, discord.Thread, discord.VoiceChannel],
        last_pin: Optional[datetime],
    ) -> None:
        if not getattr(channel, "guild", None):
            return

        def _check_pin(e: discord.AuditLogEntry) -> bool:
            extra = getattr(e, "extra", None)
            if not extra:
                return False
            extra_channel = getattr(extra, "channel", None)
            if extra_channel and getattr(extra_channel, "id", None) == channel.id:
                return True
            extra_chan_id = getattr(extra, "channel_id", None)
            if extra_chan_id and extra_chan_id == channel.id:
                return True
            return False

        entry = await self._audit_entry(
            channel.guild, discord.AuditLogAction.message_pin, check=_check_pin
        )
        if not entry:
            entry = await self._audit_entry(
                channel.guild, discord.AuditLogAction.message_unpin, check=_check_pin
            )

        actor = entry.user if entry else None
        target_msg = None
        message_id = getattr(getattr(entry, "extra", None), "message_id", None)
        if message_id and hasattr(channel, "fetch_message"):
            with suppress(Exception):
                target_msg = await channel.fetch_message(message_id)

        if not target_msg and hasattr(channel, "pins"):
            with suppress(Exception):
                pins = await channel.pins()
                if pins:
                    target_msg = pins[0]
                    if not message_id:
                        message_id = target_msg.id

        is_unpin = entry and entry.action == discord.AuditLogAction.message_unpin
        action_verb = "unpinned" if is_unpin else "pinned"
        title = "Message Unpinned" if is_unpin else "Message Pinned"

        author_user = target_msg.author if target_msg else None

        if actor and author_user:
            desc = f"{actor.mention} {action_verb} a message sent by {author_user.mention} in {channel.mention}"
        elif actor:
            desc = f"{actor.mention} {action_verb} a message in {channel.mention}"
        elif author_user:
            desc = f"A message sent by {author_user.mention} was {action_verb} in {channel.mention}"
        else:
            desc = f"Message pins were updated in {channel.mention}"

        fields = [
            ("Channel", f"{channel.mention} (`{channel.id}`)", True),
        ]
        if target_msg:
            msg_content = target_msg.content or "*[No text content]*"
            fields.append(("Message Content", msg_content[:1024], False))

        footer_id = message_id or channel.id
        embed = self._log_embed(
            title=title,
            description=desc,
            fields=fields,
            footer=f"Message ID: {footer_id} • Channel ID: {channel.id}",
            author=actor or author_user,
        )

        view = None
        if message_id:
            jump_url = f"https://discord.com/channels/{channel.guild.id}/{channel.id}/{message_id}"
            view = discord.ui.View(timeout=None)
            view.add_item(discord.ui.Button(label="Jump to Message", url=jump_url))

        await self._log_event(
            channel.guild.id, "message_pin", embed, ignore_ids=[channel.id], view=view
        )

    @Cog.listener("on_message_delete")
    async def _log_message_delete(
        self,
        message: discord.Message,
    ) -> None:
        if not message.guild or message.author.bot:
            return
        content = message.content or "*[No text content]*"
        embed = self._log_embed(
            title="Message Deleted",
            description=(
                f"Message from {message.author.mention} deleted in {message.channel.mention}\n"
                f"It was sent at {_ts(message.created_at)}"
            ),
            fields=[("Message Content", content[:1024])],
            footer=f"User ID: {message.author.id}",
        )
        files = await self._fetch_attachment_files(message.attachments, embed)
        await self._log_event(
            message.guild.id,
            "message_delete",
            embed,
            ignore_ids=[message.author.id, message.channel.id],
            files=files,
        )

    @Cog.listener("on_message_edit")
    async def _log_message_edit(
        self,
        before: discord.Message,
        after: discord.Message,
    ) -> None:
        if not before.guild or before.author.bot:
            return
        if before.content == after.content:
            return
        jump_url = after.jump_url
        view = discord.ui.View(timeout=None)
        view.add_item(discord.ui.Button(label="Jump to Message", url=jump_url))
        embed = self._log_embed(
            title="Message Edited",
            description=(
                f"Message from {before.author.mention} edited in {before.channel.mention}\n"
                f"Originally sent at {_ts(before.created_at)}"
            ),
            fields=[
                ("Before", before.content[:1024] or "*[No text content]*"),
                ("After", after.content[:1024] or "*[No text content]*"),
            ],
            footer=f"User ID: {before.author.id}",
            author=before.author,
        )
        await self._log_event(
            before.guild.id,
            "message_edit",
            embed,
            ignore_ids=[before.author.id, before.channel.id],
            view=view,
        )

    @Cog.listener("on_raw_bulk_message_delete")
    async def _log_bulk_delete(
        self,
        payload: discord.RawBulkMessageDeleteEvent,
    ) -> None:
        if not payload.guild_id:
            return
        guild = self.bot.get_guild(payload.guild_id)
        if not guild:
            return
        channel = guild.get_channel(payload.channel_id) or self.bot.get_channel(payload.channel_id)
        if channel is None:
            return

        by_id: dict[int, discord.Message] = {}
        for m in payload.cached_messages:
            by_id[m.id] = m

        slug_cache = getattr(self.bot, "_bulk_delete_cache", None)
        if slug_cache is not None:
            entry = slug_cache.pop(channel.id, None)
            if entry is not None:
                ts, cached_msgs = entry
                if time.monotonic() - ts < 15:
                    for m in cached_msgs:
                        by_id.setdefault(m.id, m)

        all_ids = set(payload.message_ids) or set(by_id)
        total = len(all_ids)
        known = sorted(
            (by_id[i] for i in all_ids if i in by_id),
            key=lambda m: m.created_at,
        )
        uncached = max(total - len(known), 0)

        authors: dict[int, Union[discord.Member, discord.User]] = {}
        lines: list[str] = []
        for m in known:
            if m.author is not None:
                authors[m.author.id] = m.author
            dt = m.created_at.astimezone(timezone.utc).strftime("%m/%d/%Y @ %H:%M:%S")
            author_s = f"{m.author} ({m.author.id})" if m.author else "Unknown"
            content = m.content
            if not content:
                if m.attachments:
                    content = "[attachments] " + ", ".join(a.url for a in m.attachments)
                elif m.embeds:
                    content = "(embed, cannot be displayed)"
                else:
                    content = "(no content)"
            lines.append(f"{dt} - {author_s}: {content}")

        text = "\n".join(lines)
        if uncached:
            text += "\n\n" if text else ""
            text += (
                "--- Uncached Messages ---\n"
                f"{uncached} message(s) were not cached, so their content is unavailable."
            )
        if not text:
            text = f"{total} message(s) deleted. No cached content available."
        file_bytes = text.encode("utf-8")
        file_name = f"messages-{channel.id}-{int(datetime.now(timezone.utc).timestamp())}.txt"

        embed = self._log_embed(
            title="Bulk Message Delete",
            description=f"**{total}** message{'s' if total != 1 else ''} deleted in {channel.mention}",
            footer=f"Channel ID: {channel.id}",
        )
        if uncached:
            embed.description += (
                f"\n-# {uncached} message{'s were' if uncached != 1 else ' was'} not cached"
            )
        if authors:
            members = list(authors.values())
            shown = members[:25]
            value = "\n".join(f"{a.mention} ( {a.id} )" for a in shown)
            if len(members) > len(shown):
                value += f"\n-# +{len(members) - len(shown)} more"
            embed.add_field(
                name=f"Members ({len(members)})",
                value=value[:1024],
                inline=False,
            )

        await self._log_event(
            guild.id,
            "message_bulk_delete",
            embed,
            ignore_ids=[channel.id],
            files=[(file_bytes, file_name)],
        )

    async def _snapshot_invites(
        self, guild: discord.Guild
    ) -> Optional[dict[str, tuple[int, int, Optional[int]]]]:
        if not guild.me or not guild.me.guild_permissions.manage_guild:
            return None
        try:
            invites = await guild.invites()
        except discord.HTTPException:
            return None
        return {
            i.code: (i.uses or 0, i.max_uses or 0, i.inviter.id if i.inviter else None)
            for i in invites
        }

    @Cog.listener("on_ready")
    async def _prime_invite_cache(self) -> None:
        # Fires again on reconnect, which refreshes the snapshot.
        for guild in self.bot.guilds:
            with suppress(Exception):
                snap = await self._snapshot_invites(guild)
                if snap is not None:
                    _invite_cache[guild.id] = snap

    async def _invited_by_line(self, member: discord.Member) -> str:
        guild = member.guild
        async with _invite_locks.setdefault(guild.id, asyncio.Lock()):
            before = _invite_cache.get(guild.id)
            after = await self._snapshot_invites(guild)
            if after is None:
                return "Invited by: unknown (Alfred needs Manage Server)"
            _invite_cache[guild.id] = after
        if before is None:
            return "Invited by: unknown (invite tracking just started)"
        code = _find_used_invite(before, after)
        inviter_id = (after.get(code) or before[code])[2] if code else None
        with suppress(Exception):
            await self.bot.db.execute(
                "INSERT INTO public.invite_joins (guild_id, member_id, inviter_id, code)"
                " VALUES ($1, $2, $3, $4) ON CONFLICT (guild_id, member_id) DO UPDATE"
                " SET inviter_id = $3, code = $4, joined_at = now()",
                guild.id,
                member.id,
                inviter_id,
                code,
            )
        if code is None:
            return "Invited by: unknown (vanity URL, expired invite, or simultaneous joins)"
        who = f"<@{inviter_id}> (`{inviter_id}`)" if inviter_id else "unknown user"
        return f"Invited by: {who} via `{code}`"

    @Cog.listener("on_member_join")
    async def _log_member_join(
        self,
        member: discord.Member,
    ) -> None:
        invited_by = await self._invited_by_line(member)  # also records it for the invites command
        if "member_join" not in await self._get_log_cfg(member.guild.id):
            return
        embed = self._log_embed(
            title="Member Joined",
            description=(
                f"{member.mention} joined the server\n"
                f"Account created {_short_ts(member.created_at)}\n"
                f"{invited_by}"
            ),
            footer=f"User ID: {member.id}",
        )
        embed.set_thumbnail(url=member.display_avatar.url)
        await self._log_event(member.guild.id, "member_join", embed)

    @Cog.listener("on_member_remove")
    async def _log_member_leave(
        self,
        member: discord.Member,
    ) -> None:
        entry = await self._audit_entry(
            member.guild, discord.AuditLogAction.kick, target_id=member.id
        )
        if entry:
            actor = entry.user
            desc = f"{member.mention} ( {member.id} ) was kicked"
            if actor:
                desc += f" by {actor.mention}"
            embed = self._log_embed(
                title="Member Kicked",
                description=desc,
                fields=self._actor_fields(entry),
                footer=f"User ID: {member.id}",
                author=actor,
            )
            embed.set_thumbnail(url=member.display_avatar.url)
            await self._log_event(member.guild.id, "member_kick", embed)
            return

        prune_entry = await self._audit_entry(member.guild, discord.AuditLogAction.member_prune)
        if prune_entry:
            actor = prune_entry.user
            desc = f"{member.mention} ( {member.id} ) was pruned"
            if actor:
                desc += f" by {actor.mention}"
            embed = self._log_embed(
                title="Member Pruned",
                description=desc,
                fields=self._actor_fields(prune_entry),
                footer=f"User ID: {member.id}",
                author=actor,
            )
            embed.set_thumbnail(url=member.display_avatar.url)
            await self._log_event(member.guild.id, "member_prune", embed)
            return

        roles = [r.mention for r in member.roles if r != member.guild.default_role]
        embed = self._log_embed(
            title="Member Left",
            description=f"{member.mention} ( {member.id} ) left the server",
            fields=[("Roles", ", ".join(roles) or "None")] if roles else None,
            footer=f"User ID: {member.id}",
        )
        embed.set_thumbnail(url=member.display_avatar.url)
        await self._log_event(member.guild.id, "member_remove", embed)

    @Cog.listener("on_member_ban")
    async def _log_member_ban(
        self,
        guild: discord.Guild,
        user: Union[discord.Member, discord.User],
    ) -> None:
        entry = await self._audit_entry(guild, discord.AuditLogAction.ban, target_id=user.id)
        actor = entry.user if entry else None
        desc = f"{user.mention} ( {user.id} ) was banned"
        if actor:
            desc += f" by {actor.mention}"
        embed = self._log_embed(
            title="Member Banned",
            description=desc,
            fields=self._actor_fields(entry),
            footer=f"User ID: {user.id}",
            author=actor,
        )
        embed.set_thumbnail(url=user.display_avatar.url)
        await self._log_event(guild.id, "member_ban", embed)

    @Cog.listener("on_member_unban")
    async def _log_member_unban(
        self,
        guild: discord.Guild,
        user: discord.User,
    ) -> None:
        entry = await self._audit_entry(guild, discord.AuditLogAction.unban, target_id=user.id)
        actor = entry.user if entry else None
        desc = f"{user.mention} ( {user.id} ) was unbanned"
        if actor:
            desc += f" by {actor.mention}"
        embed = self._log_embed(
            title="Member Unbanned",
            description=desc,
            fields=self._actor_fields(entry),
            footer=f"User ID: {user.id}",
            author=actor,
        )
        await self._log_event(guild.id, "member_unban", embed)

    @Cog.listener("on_member_update")
    async def _log_member_update(
        self,
        before: discord.Member,
        after: discord.Member,
    ) -> None:
        if before.nick != after.nick:
            entry = await self._audit_entry(
                after.guild,
                discord.AuditLogAction.member_update,
                target_id=after.id,
            )
            actor = entry.user if entry else None
            fields: list[tuple] = [
                ("Before", before.nick or "*[None]*", True),
                ("After", after.nick or "*[None]*", True),
            ]
            if actor and actor.id != after.id:
                fields.append(("Moderator", f"{actor.mention} ( {actor.id} )", False))
            embed = self._log_embed(
                title="Nickname Changed",
                description=f"{after.mention} ( {after.id} ) changed their nickname",
                fields=fields,
                footer=f"User ID: {after.id}",
                author=actor,
            )
            await self._log_event(after.guild.id, "member_nickname_update", embed)
        if (
            before.display_name != after.display_name
            or before.avatar != after.avatar
            or getattr(before, "guild_avatar", None) != getattr(after, "guild_avatar", None)
        ):
            fields: list[tuple] = []
            if before.display_name != after.display_name:
                fields.append(("Before Display Name", before.display_name, True))
                fields.append(("After Display Name", after.display_name, True))
            embed = self._log_embed(
                title="Member Profile Updated",
                description=f"{after.mention} ( {after.id} ) updated their server profile",
                fields=fields if fields else None,
                footer=f"User ID: {after.id}",
                author=after,
                thumbnail=after.display_avatar.url if after.display_avatar else None,
            )
            await self._log_event(after.guild.id, "member_update", embed)
        if set(before.roles) != set(after.roles):
            added = [r.mention for r in after.roles if r not in before.roles]
            removed = [r.mention for r in before.roles if r not in after.roles]
            if added or removed:
                entry = await self._audit_entry(
                    after.guild,
                    discord.AuditLogAction.member_role_update,
                    target_id=after.id,
                )
                actor = entry.user if entry else None
                parts: list[str] = []
                if added:
                    parts.append(f"was granted {', '.join(added)}")
                if removed:
                    parts.append(f"was removed from {', '.join(removed)}")
                embed = self._log_embed(
                    title="Member Roles Updated",
                    description=f"{after.mention} ( {after.id} ) " + " and ".join(parts),
                    fields=self._actor_fields(entry),
                    footer=f"User ID: {after.id}",
                    author=actor,
                )
                await self._log_event(after.guild.id, "member_roles_update", embed)
        if getattr(before, "timed_out_until", None) != getattr(after, "timed_out_until", None):
            entry = await self._audit_entry(
                after.guild,
                discord.AuditLogAction.member_update,
                target_id=after.id,
            )
            actor = entry.user if entry else None
            if after.timed_out_until:
                desc = f"{after.mention} ( {after.id} ) was timed out until {_ts(after.timed_out_until)}"
            else:
                desc = f"Timeout for {after.mention} ( {after.id} ) was removed"
            if actor:
                desc += f" by {actor.mention}"
            embed = self._log_embed(
                title="Member Timed Out" if after.timed_out_until else "Member Timeout Removed",
                description=desc,
                fields=self._actor_fields(entry),
                footer=f"User ID: {after.id}",
                author=actor,
            )
            await self._log_event(after.guild.id, "member_timeout", embed)

    @Cog.listener("on_user_update")
    async def _log_user_update(
        self,
        before: discord.User,
        after: discord.User,
    ) -> None:
        fields: list[tuple] = []
        if before.name != after.name or getattr(before, "discriminator", "0") != getattr(
            after, "discriminator", "0"
        ):
            b_name = (
                f"{before.name}#{before.discriminator}"
                if getattr(before, "discriminator", "0") != "0"
                else before.name
            )
            a_name = (
                f"{after.name}#{after.discriminator}"
                if getattr(after, "discriminator", "0") != "0"
                else after.name
            )
            fields.append(("Before Username", b_name, True))
            fields.append(("After Username", a_name, True))
        if getattr(before, "global_name", None) != getattr(after, "global_name", None):
            fields.append(
                ("Before Global Name", getattr(before, "global_name", None) or "*[None]*", True)
            )
            fields.append(
                ("After Global Name", getattr(after, "global_name", None) or "*[None]*", True)
            )
        if before.avatar != after.avatar:
            fields.append(("Avatar", "User updated avatar", False))

        if not fields:
            return

        embed = self._log_embed(
            title="User Profile Updated",
            description=f"{after.mention} ( {after.id} ) updated their global profile",
            fields=fields,
            footer=f"User ID: {after.id}",
            author=after,
            thumbnail=after.display_avatar.url if after.display_avatar else None,
        )
        for guild in self.bot.guilds:
            if guild.get_member(after.id):
                await self._log_event(guild.id, "member_update", embed)

    @Cog.listener("on_guild_role_create")
    async def _log_role_create(
        self,
        role: discord.Role,
    ) -> None:
        entry = await self._audit_entry(
            role.guild, discord.AuditLogAction.role_create, target_id=role.id
        )
        actor = entry.user if entry else None
        desc = f"Role {role.mention} was created"
        if actor:
            desc += f" by {actor.mention}"
        embed = self._log_embed(
            title="Role Created",
            description=desc,
            fields=[
                ("Name", role.name, True),
                ("Color", str(role.color), True),
                ("ID", str(role.id), True),
            ],
            footer=f"Member ID: {actor.id}" if actor else f"Role ID: {role.id}",
            author=actor,
        )
        await self._log_event(role.guild.id, "role_create", embed)

    @Cog.listener("on_guild_role_delete")
    async def _log_role_delete(
        self,
        role: discord.Role,
    ) -> None:
        entry = await self._audit_entry(
            role.guild, discord.AuditLogAction.role_delete, target_id=role.id
        )
        actor = entry.user if entry else None
        desc = f"Role **{role.name}** was deleted"
        if actor:
            desc += f" by {actor.mention}"
        embed = self._log_embed(
            title="Role Deleted",
            description=desc,
            fields=[
                ("Name", role.name, True),
                ("Color", str(role.color), True),
                ("ID", str(role.id), True),
            ],
            footer=f"Member ID: {actor.id}" if actor else f"Role ID: {role.id}",
            author=actor,
        )
        await self._log_event(role.guild.id, "role_delete", embed)

    @Cog.listener("on_guild_role_update")
    async def _log_role_update(
        self,
        before: discord.Role,
        after: discord.Role,
    ) -> None:
        changes: list[tuple] = []
        if before.name != after.name:
            changes.append(("Name", f"`{before.name}` → `{after.name}`"))
        if before.color != after.color:
            changes.append(("Color", f"`{before.color}` → `{after.color}`"))
        if before.permissions != after.permissions:
            changes.append(("Permissions", "Changed"))
        if not changes:
            return
        entry = await self._audit_entry(
            after.guild, discord.AuditLogAction.role_update, target_id=after.id
        )
        actor = entry.user if entry else None
        desc = f"Role {after.mention} was updated"
        if actor:
            desc += f" by {actor.mention}"
        embed = self._log_embed(
            title="Role Updated",
            description=desc,
            fields=changes + self._actor_fields(entry),
            footer=f"Role ID: {after.id}",
            author=actor,
        )
        await self._log_event(after.guild.id, "role_update", embed)

    @Cog.listener("on_guild_channel_create")
    async def _log_channel_create(
        self,
        channel: discord.abc.GuildChannel,
    ) -> None:
        entry = await self._audit_entry(
            channel.guild, discord.AuditLogAction.channel_create, target_id=channel.id
        )
        actor = entry.user if entry else None
        desc = f"Channel **{channel.name}** was created"
        if actor:
            desc += f" by {actor.mention}"
        embed = self._log_embed(
            title="Channel Created",
            description=desc,
            fields=[
                ("Name", channel.name, True),
                ("Type", str(channel.type), True),
                ("ID", str(channel.id), True),
            ]
            + self._actor_fields(entry),
            footer=f"Channel ID: {channel.id}",
            author=actor,
        )
        await self._log_event(channel.guild.id, "channel_create", embed)

    @Cog.listener("on_guild_channel_delete")
    async def _log_channel_delete(
        self,
        channel: discord.abc.GuildChannel,
    ) -> None:
        _webhook_cache.pop(channel.id, None)
        entry = await self._audit_entry(
            channel.guild, discord.AuditLogAction.channel_delete, target_id=channel.id
        )
        actor = entry.user if entry else None
        desc = f"Channel **{channel.name}** was deleted"
        if actor:
            desc += f" by {actor.mention}"
        embed = self._log_embed(
            title="Channel Deleted",
            description=desc,
            fields=[
                ("Name", channel.name, True),
                ("Type", str(channel.type), True),
                ("ID", str(channel.id), True),
            ]
            + self._actor_fields(entry),
            footer=f"Channel ID: {channel.id}",
            author=actor,
        )
        await self._log_event(channel.guild.id, "channel_delete", embed)

    @Cog.listener("on_guild_channel_update")
    async def _log_channel_update(
        self,
        before: discord.abc.GuildChannel,
        after: discord.abc.GuildChannel,
    ) -> None:
        changes: list[tuple] = []
        if before.name != after.name:
            changes.append(("Name", f"`{before.name}` → `{after.name}`"))
        if (
            isinstance(before, discord.TextChannel)
            and isinstance(after, discord.TextChannel)
            and before.topic != after.topic
        ):
            changes.append(("Topic", f"`{before.topic or 'None'}` → `{after.topic or 'None'}`"))
        if not changes:
            return
        entry = await self._audit_entry(
            after.guild, discord.AuditLogAction.channel_update, target_id=after.id
        )
        actor = entry.user if entry else None
        desc = f"Channel {after.mention} was updated"
        if actor:
            desc += f" by {actor.mention}"
        embed = self._log_embed(
            title="Channel Updated",
            description=desc,
            fields=changes + self._actor_fields(entry),
            footer=f"Channel ID: {after.id}",
            author=actor,
        )
        await self._log_event(after.guild.id, "channel_update", embed)

    @Cog.listener("on_guild_update")
    async def _log_guild_update(
        self,
        before: discord.Guild,
        after: discord.Guild,
    ) -> None:
        entry = await self._audit_entry(after, discord.AuditLogAction.guild_update)
        actor = entry.user if entry else None

        if before.icon != after.icon:
            embed = self._log_embed(
                title="Server Icon Updated",
                description=f"Server icon was updated{' by ' + actor.mention if actor else ''}",
                footer=f"Guild ID: {after.id}",
                author=actor,
                thumbnail=after.icon.url if after.icon else None,
            )
            await self._log_event(after.id, "guild_icon_update", embed)

        if before.banner != after.banner:
            embed = self._log_embed(
                title="Server Banner Updated",
                description=f"Server banner was updated{' by ' + actor.mention if actor else ''}",
                footer=f"Guild ID: {after.id}",
                author=actor,
            )
            await self._log_event(after.id, "guild_banner_update", embed)

        if before.splash != after.splash:
            embed = self._log_embed(
                title="Server Invite Splash Updated",
                description=f"Server invite splash was updated{' by ' + actor.mention if actor else ''}",
                footer=f"Guild ID: {after.id}",
                author=actor,
            )
            await self._log_event(after.id, "guild_splash_update", embed)

        if before.vanity_url_code != after.vanity_url_code:
            embed = self._log_embed(
                title="Server Vanity URL Updated",
                description=f"Vanity URL code changed: `{before.vanity_url_code}` → `{after.vanity_url_code}`",
                footer=f"Guild ID: {after.id}",
                author=actor,
            )
            await self._log_event(after.id, "guild_vanity_update", embed)

        if before.premium_subscription_count != after.premium_subscription_count:
            if before.premium_subscription_count < after.premium_subscription_count:
                embed = self._log_embed(
                    title="Server Boost Added",
                    description=f"Server boosts increased to **{after.premium_subscription_count}**",
                    footer=f"Guild ID: {after.id}",
                )
                await self._log_event(after.id, "guild_boost_add", embed)
            else:
                embed = self._log_embed(
                    title="Server Boost Removed",
                    description=f"Server boosts decreased to **{after.premium_subscription_count}**",
                    footer=f"Guild ID: {after.id}",
                )
                await self._log_event(after.id, "guild_boost_remove", embed)

        if getattr(before, "widget_enabled", None) != getattr(after, "widget_enabled", None):
            embed = self._log_embed(
                title="Server Widget Updated",
                description=f"Server Widget Enabled: `{getattr(after, 'widget_enabled', False)}`",
                footer=f"Guild ID: {after.id}",
                author=actor,
            )
            await self._log_event(after.id, "guild_widget_update", embed)

        if getattr(before, "safety_alerts_channel", None) != getattr(
            after, "safety_alerts_channel", None
        ):
            embed = self._log_embed(
                title="Safety Alerts Channel Updated",
                description="Safety Alerts channel settings were updated",
                footer=f"Guild ID: {after.id}",
                author=actor,
            )
            await self._log_event(after.id, "guild_safety_alerts_update", embed)

        if getattr(before, "features", None) != getattr(after, "features", None):
            embed = self._log_embed(
                title="Server Discovery Settings Updated",
                description="Server discovery features were updated",
                footer=f"Guild ID: {after.id}",
                author=actor,
            )
            await self._log_event(after.id, "guild_discovery_update", embed)

        if before.premium_tier != after.premium_tier:
            embed = self._log_embed(
                title="Server Boost Tier Updated",
                description=f"Server boost tier changed: Level **{before.premium_tier}** → Level **{after.premium_tier}**",
                footer=f"Guild ID: {after.id}",
            )
            await self._log_event(after.id, "guild_boost_tier_update", embed)

        if (before.afk_channel != after.afk_channel) or (before.afk_timeout != after.afk_timeout):
            embed = self._log_embed(
                title="AFK Settings Updated",
                description=(
                    f"AFK Channel: {before.afk_channel.mention if before.afk_channel else 'None'} → {after.afk_channel.mention if after.afk_channel else 'None'}\n"
                    f"AFK Timeout: `{before.afk_timeout}s` → `{after.afk_timeout}s`"
                ),
                footer=f"Guild ID: {after.id}",
                author=actor,
            )
            await self._log_event(after.id, "guild_afk_channel_update", embed)

        if before.system_channel != after.system_channel:
            embed = self._log_embed(
                title="System Channel Updated",
                description=f"System Channel: {before.system_channel.mention if before.system_channel else 'None'} → {after.system_channel.mention if after.system_channel else 'None'}",
                footer=f"Guild ID: {after.id}",
                author=actor,
            )
            await self._log_event(after.id, "guild_system_channel_update", embed)

        if before.verification_level != after.verification_level:
            embed = self._log_embed(
                title="Verification Level Updated",
                description=f"Verification Level: `{before.verification_level}` → `{after.verification_level}`",
                footer=f"Guild ID: {after.id}",
                author=actor,
            )
            await self._log_event(after.id, "guild_verification_level_update", embed)

        if before.explicit_content_filter != after.explicit_content_filter:
            embed = self._log_embed(
                title="Explicit Content Filter Updated",
                description=f"Explicit Content Filter: `{before.explicit_content_filter}` → `{after.explicit_content_filter}`",
                footer=f"Guild ID: {after.id}",
                author=actor,
            )
            await self._log_event(after.id, "guild_explicit_content_filter_update", embed)

        if before.default_notifications != after.default_notifications:
            embed = self._log_embed(
                title="Default Notifications Updated",
                description=f"Default Notifications: `{before.default_notifications}` → `{after.default_notifications}`",
                footer=f"Guild ID: {after.id}",
                author=actor,
            )
            await self._log_event(after.id, "guild_default_notifications_update", embed)

        changes: list[tuple] = []
        if before.name != after.name:
            changes.append(("Name", f"`{before.name}` → `{after.name}`"))
        if before.description != after.description:
            changes.append(
                (
                    "Description",
                    f"`{before.description or 'None'}` → `{after.description or 'None'}`",
                )
            )
        if changes:
            desc = "Server settings were changed"
            if actor:
                desc += f" by {actor.mention}"
            embed = self._log_embed(
                title="Server Updated",
                description=desc,
                fields=changes + self._actor_fields(entry),
                footer=f"Guild ID: {after.id}",
                author=actor,
            )
            await self._log_event(after.id, "guild_update", embed)

    @Cog.listener("on_invite_create")
    async def _log_invite_create(
        self,
        invite: discord.Invite,
    ) -> None:
        if not invite.guild:
            return
        if (cache := _invite_cache.get(invite.guild.id)) is not None:
            cache[invite.code] = (
                invite.uses or 0,
                invite.max_uses or 0,
                invite.inviter.id if invite.inviter else None,
            )
        embed = self._log_embed(
            title="Invite Created",
            description=(
                f"Invite `{invite.code}` created by "
                f"{invite.inviter.mention if invite.inviter else 'Unknown'}\n"
                f"Channel: {invite.channel.mention if invite.channel else 'Unknown'}"
            ),
            footer=f"Code: {invite.code}",
            author=invite.inviter,
        )
        await self._log_event(invite.guild.id, "invite_create", embed)

    @Cog.listener("on_invite_delete")
    async def _log_invite_delete(
        self,
        invite: discord.Invite,
    ) -> None:
        if not invite.guild:
            return
        embed = self._log_embed(
            title="Invite Deleted",
            description=(
                f"Invite `{invite.code}` was deleted\n"
                f"Channel: {invite.channel.mention if invite.channel else 'Unknown'}"
            ),
            footer=f"Code: {invite.code}",
        )
        await self._log_event(invite.guild.id, "invite_delete", embed)

    @Cog.listener("on_voice_state_update")
    async def _log_voice_update(
        self,
        member: discord.Member,
        before: discord.VoiceState,
        after: discord.VoiceState,
    ) -> None:
        if before.channel != after.channel:
            if before.channel is None and after.channel is not None:
                embed = self._log_embed(
                    title="Voice Joined",
                    description=f"{member.mention} joined {after.channel.mention}",
                    footer=f"User ID: {member.id}",
                )
                await self._log_event(
                    member.guild.id,
                    "voice_join",
                    embed,
                    ignore_ids=[member.id],
                )
            elif before.channel is not None and after.channel is None:
                embed = self._log_embed(
                    title="Voice Left",
                    description=f"{member.mention} left {before.channel.mention}",
                    footer=f"User ID: {member.id}",
                )
                await self._log_event(
                    member.guild.id,
                    "voice_leave",
                    embed,
                    ignore_ids=[member.id],
                )
            elif before.channel is not None and after.channel is not None:
                embed = self._log_embed(
                    title="Voice Moved",
                    description=(
                        f"{member.mention} moved from {before.channel.mention} "
                        f"to {after.channel.mention}"
                    ),
                    footer=f"User ID: {member.id}",
                )
                await self._log_event(
                    member.guild.id,
                    "voice_move",
                    embed,
                    ignore_ids=[member.id],
                )

        if (before.mute, before.deaf, before.self_mute, before.self_deaf) != (
            after.mute,
            after.deaf,
            after.self_mute,
            after.self_deaf,
        ):
            server_changes = []
            if before.mute != after.mute:
                server_changes.append(f"Server Muted: `{before.mute}` → `{after.mute}`")
            if before.deaf != after.deaf:
                server_changes.append(f"Server Deafened: `{before.deaf}` → `{after.deaf}`")
            if server_changes:
                entry = await self._audit_entry(
                    member.guild, discord.AuditLogAction.member_update, target_id=member.id
                )
                actor = entry.user if entry else None
                embed = self._log_embed(
                    title="Voice Server Mute/Deafen Updated",
                    description=f"Voice state for {member.mention} updated\n"
                    + "\n".join(server_changes),
                    fields=self._actor_fields(entry),
                    footer=f"User ID: {member.id}",
                    author=actor,
                )
                await self._log_event(
                    member.guild.id, "voice_server_mute", embed, ignore_ids=[member.id]
                )

            self_changes = []
            if before.self_mute != after.self_mute:
                self_changes.append(f"Self Muted: `{before.self_mute}` → `{after.self_mute}`")
            if before.self_deaf != after.self_deaf:
                self_changes.append(f"Self Deafened: `{before.self_deaf}` → `{after.self_deaf}`")
            if self_changes:
                embed = self._log_embed(
                    title="Voice Self Mute/Deafen Updated",
                    description=f"Voice state for {member.mention} updated\n"
                    + "\n".join(self_changes),
                    footer=f"User ID: {member.id}",
                )
                await self._log_event(member.guild.id, "voice_mute", embed, ignore_ids=[member.id])

        if (before.self_stream, before.self_video) != (after.self_stream, after.self_video):
            action = "started" if (after.self_stream or after.self_video) else "stopped"
            kind = "streaming" if after.self_stream != before.self_stream else "video"
            embed = self._log_embed(
                title="Voice Stream/Video Updated",
                description=f"{member.mention} {action} {kind} in {after.channel.mention if after.channel else 'voice'}",
                footer=f"User ID: {member.id}",
            )
            await self._log_event(member.guild.id, "voice_stream", embed, ignore_ids=[member.id])

    @Cog.listener("on_thread_create")
    async def _log_thread_create(
        self,
        thread: discord.Thread,
    ) -> None:
        embed = self._log_embed(
            title="Thread Created",
            description=f"Thread {thread.mention} was created in {thread.parent.mention if thread.parent else 'Unknown'}",
            fields=[
                ("Name", thread.name, True),
                ("ID", str(thread.id), True),
            ],
            footer=f"Thread ID: {thread.id}",
            author=thread.owner,
        )
        await self._log_event(thread.guild.id, "thread_create", embed)

    @Cog.listener("on_thread_delete")
    async def _log_thread_delete(
        self,
        thread: discord.Thread,
    ) -> None:
        embed = self._log_embed(
            title="Thread Deleted",
            description=f"Thread **{thread.name}** was deleted",
            fields=[
                ("Name", thread.name, True),
                ("ID", str(thread.id), True),
            ],
            footer=f"Thread ID: {thread.id}",
        )
        await self._log_event(thread.guild.id, "thread_delete", embed)

    @Cog.listener("on_thread_update")
    async def _log_thread_update(
        self,
        before: discord.Thread,
        after: discord.Thread,
    ) -> None:
        changes: list[tuple] = []
        if before.name != after.name:
            changes.append(("Name", f"`{before.name}` → `{after.name}`"))
        if before.archived != after.archived:
            changes.append(("Archived", f"`{before.archived}` → `{after.archived}`"))
        if before.locked != after.locked:
            changes.append(("Locked", f"`{before.locked}` → `{after.locked}`"))
        if not changes:
            return
        embed = self._log_embed(
            title="Thread Updated",
            description=f"Thread {after.mention} was updated",
            fields=changes,
            footer=f"Thread ID: {after.id}",
        )
        await self._log_event(after.guild.id, "thread_update", embed)

    @Cog.listener("on_raw_reaction_add")
    async def _log_reaction_add(
        self,
        payload: discord.RawReactionActionEvent,
    ) -> None:
        if not payload.guild_id or (payload.member and payload.member.bot):
            return
        guild = self.bot.get_guild(payload.guild_id)
        if not guild:
            return
        channel = guild.get_channel(payload.channel_id)
        user = (
            payload.member
            or guild.get_member(payload.user_id)
            or await self.bot.fetch_user(payload.user_id)
        )
        if not channel or not user or getattr(user, "bot", False):
            return
        jump_url = f"https://discord.com/channels/{payload.guild_id}/{payload.channel_id}/{payload.message_id}"
        view = discord.ui.View(timeout=None)
        view.add_item(discord.ui.Button(label="Jump to Message", url=jump_url))
        embed = self._log_embed(
            title="Reaction Added",
            description=f"{user.mention} reacted with {payload.emoji} in {channel.mention}",
            footer=f"User ID: {user.id}",
            author=user,
        )
        await self._log_event(
            payload.guild_id, "reaction_add", embed, ignore_ids=[user.id, channel.id], view=view
        )

    @Cog.listener("on_raw_reaction_remove")
    async def _log_reaction_remove(
        self,
        payload: discord.RawReactionActionEvent,
    ) -> None:
        if not payload.guild_id:
            return
        guild = self.bot.get_guild(payload.guild_id)
        if not guild:
            return
        channel = guild.get_channel(payload.channel_id)
        user = guild.get_member(payload.user_id) or await self.bot.fetch_user(payload.user_id)
        if not channel or not user or getattr(user, "bot", False):
            return
        jump_url = f"https://discord.com/channels/{payload.guild_id}/{payload.channel_id}/{payload.message_id}"
        view = discord.ui.View(timeout=None)
        view.add_item(discord.ui.Button(label="Jump to Message", url=jump_url))
        embed = self._log_embed(
            title="Reaction Removed",
            description=f"{user.mention} removed reaction {payload.emoji} in {channel.mention}",
            footer=f"User ID: {user.id}",
            author=user,
        )
        await self._log_event(
            payload.guild_id, "reaction_remove", embed, ignore_ids=[user.id, channel.id], view=view
        )

    @Cog.listener("on_guild_emojis_update")
    async def _log_emojis_update(
        self,
        guild: discord.Guild,
        before: Sequence[discord.Emoji],
        after: Sequence[discord.Emoji],
    ) -> None:
        before_set = {e.id: e for e in before}
        after_set = {e.id: e for e in after}
        added = [e for eid, e in after_set.items() if eid not in before_set]
        removed = [e for eid, e in before_set.items() if eid not in after_set]
        updated = [
            e
            for eid, e in after_set.items()
            if eid in before_set and e.name != before_set[eid].name
        ]
        for e in added:
            embed = self._log_embed(
                title="Emoji Created",
                description=f"Emoji {e} (`:{e.name}:`) was created",
                footer=f"Emoji ID: {e.id}",
                thumbnail=e.url,
            )
            await self._log_event(guild.id, "emoji_create", embed)
        for e in removed:
            embed = self._log_embed(
                title="Emoji Deleted",
                description=f"Emoji **{e.name}** was deleted",
                footer=f"Emoji ID: {e.id}",
            )
            await self._log_event(guild.id, "emoji_delete", embed)
        for e in updated:
            b_emoji = before_set[e.id]
            embed = self._log_embed(
                title="Emoji Updated",
                description=f"Emoji {e} (`:{b_emoji.name}:` → `:{e.name}:`) was renamed",
                footer=f"Emoji ID: {e.id}",
                thumbnail=e.url,
            )
            await self._log_event(guild.id, "emoji_update", embed)

    @Cog.listener("on_guild_stickers_update")
    async def _log_stickers_update(
        self,
        guild: discord.Guild,
        before: Sequence[discord.GuildSticker],
        after: Sequence[discord.GuildSticker],
    ) -> None:
        before_set = {s.id: s for s in before}
        after_set = {s.id: s for s in after}
        added = [s for sid, s in after_set.items() if sid not in before_set]
        removed = [s for sid, s in before_set.items() if sid not in after_set]
        updated = [
            s
            for sid, s in after_set.items()
            if sid in before_set
            and (
                s.name != before_set[sid].name
                or getattr(s, "description", None) != getattr(before_set[sid], "description", None)
            )
        ]
        for s in added:
            embed = self._log_embed(
                title="Sticker Created",
                description=f"Sticker **{s.name}** was created",
                footer=f"Sticker ID: {s.id}",
            )
            await self._log_event(guild.id, "sticker_create", embed)
        for s in removed:
            embed = self._log_embed(
                title="Sticker Deleted",
                description=f"Sticker **{s.name}** was deleted",
                footer=f"Sticker ID: {s.id}",
            )
            await self._log_event(guild.id, "sticker_delete", embed)
        for s in updated:
            embed = self._log_embed(
                title="Sticker Updated",
                description=f"Sticker **{s.name}** was updated",
                footer=f"Sticker ID: {s.id}",
            )
            await self._log_event(guild.id, "sticker_update", embed)

    @Cog.listener("on_scheduled_event_create")
    async def _log_scheduled_event_create(
        self,
        event: discord.ScheduledEvent,
    ) -> None:
        embed = self._log_embed(
            title="Scheduled Event Created",
            description=f"Event **{event.name}** was created",
            fields=[
                (
                    "Location",
                    event.location or (event.channel.mention if event.channel else "None"),
                    True,
                ),
                ("Start Time", _ts(event.start_time), True),
            ],
            footer=f"Event ID: {event.id}",
            author=event.creator,
        )
        await self._log_event(event.guild.id, "scheduled_event_create", embed)

    @Cog.listener("on_scheduled_event_delete")
    async def _log_scheduled_event_delete(
        self,
        event: discord.ScheduledEvent,
    ) -> None:
        embed = self._log_embed(
            title="Scheduled Event Deleted",
            description=f"Event **{event.name}** was deleted",
            footer=f"Event ID: {event.id}",
        )
        await self._log_event(event.guild.id, "scheduled_event_delete", embed)

    @Cog.listener("on_automod_rule_create")
    async def _log_automod_rule_create(
        self,
        rule: discord.AutoModRule,
    ) -> None:
        embed = self._log_embed(
            title="AutoMod Rule Created",
            description=f"Rule **{rule.name}** was created",
            footer=f"Rule ID: {rule.id}",
            author=rule.creator,
        )
        await self._log_event(rule.guild.id, "automod_rule_create", embed)

    @Cog.listener("on_automod_rule_delete")
    async def _log_automod_rule_delete(
        self,
        rule: discord.AutoModRule,
    ) -> None:
        embed = self._log_embed(
            title="AutoMod Rule Deleted",
            description=f"Rule **{rule.name}** was deleted",
            footer=f"Rule ID: {rule.id}",
        )
        await self._log_event(rule.guild.id, "automod_rule_delete", embed)

    @Cog.listener("on_automod_action_execution")
    async def _log_automod_action_execution(
        self,
        execution: Any,
    ) -> None:
        guild = getattr(execution, "guild", None)
        if not guild:
            return

        user_id = getattr(execution, "user_id", None)
        user = getattr(execution, "member", None) or (
            guild.get_member(user_id) if user_id else None
        )
        if not user and user_id:
            with suppress(Exception):
                user = await self.bot.fetch_user(user_id)

        channel_id = getattr(execution, "channel_id", None)
        channel = (
            guild.get_channel(channel_id) if channel_id else getattr(execution, "channel", None)
        )

        rule_name = "AutoMod Rule"
        with suppress(Exception):
            if hasattr(execution, "fetch_rule"):
                rule = await execution.fetch_rule()
                rule_name = rule.name
            elif hasattr(execution, "rule_trigger_type"):
                rule_name = str(execution.rule_trigger_type).replace("_", " ").title()

        content = getattr(execution, "content", None) or "*[No text content]*"
        spoiler_content = f"||{content[:1000]}||"

        user_mention = user.mention if user else f"User ID `{user_id}`"
        account_created = _short_ts(user.created_at) if user else "Unknown"

        description = (
            f"**Member:** {user} `[{user_id}]`\n"
            f"**Account Created:** {account_created}\n"
            f"**Channel:** {channel.mention if channel else 'Unknown'}\n\n"
            f"**Reported Message:**\n{spoiler_content}\n\n"
            f"**Reason:**\n> Violated Discord AutoMod Rule: **{rule_name}**"
        )

        embed = discord.Embed(
            description=description,
            color=COLORS.NEUTRAL,
            timestamp=datetime.now(timezone.utc),
        )
        embed.set_author(
            name=f"A message by {user_mention} was flagged by Discord AutoMod!",
            icon_url=user.display_avatar.url
            if isinstance(user, (discord.Member, discord.User))
            else None,
        )
        embed.set_footer(
            text=f"Reported by Discord AutoMod | Target: {user.name if user else 'Unknown'} ({user_id})",
            icon_url="https://discord.com/assets/afce11491007f19a.svg",
        )
        await self._log_event(guild.id, "automod_execution", embed)

    @Cog.listener("on_raw_reaction_clear")
    async def _log_reaction_clear(
        self,
        payload: discord.RawReactionClearEvent,
    ) -> None:
        if not payload.guild_id:
            return
        guild = self.bot.get_guild(payload.guild_id)
        if not guild:
            return
        channel = guild.get_channel(payload.channel_id)
        if not channel:
            return
        jump_url = f"https://discord.com/channels/{payload.guild_id}/{payload.channel_id}/{payload.message_id}"
        view = discord.ui.View(timeout=None)
        view.add_item(discord.ui.Button(label="Jump to Message", url=jump_url))
        embed = self._log_embed(
            title="Reactions Cleared",
            description=f"All reactions were cleared from a message in {channel.mention}",
            footer=f"Message ID: {payload.message_id} • Channel ID: {channel.id}",
        )
        await self._log_event(
            payload.guild_id, "reaction_clear", embed, ignore_ids=[channel.id], view=view
        )

    @Cog.listener("on_stage_instance_create")
    async def _log_stage_create(
        self,
        stage_instance: discord.StageInstance,
    ) -> None:
        embed = self._log_embed(
            title="Stage Started",
            description=f"Stage **{stage_instance.topic}** started in {stage_instance.channel.mention}",
            footer=f"Stage ID: {stage_instance.id}",
        )
        await self._log_event(stage_instance.guild.id, "stage_instance_create", embed)

    @Cog.listener("on_stage_instance_delete")
    async def _log_stage_delete(
        self,
        stage_instance: discord.StageInstance,
    ) -> None:
        embed = self._log_embed(
            title="Stage Ended",
            description=f"Stage **{stage_instance.topic}** ended in {stage_instance.channel.mention}",
            footer=f"Stage ID: {stage_instance.id}",
        )
        await self._log_event(stage_instance.guild.id, "stage_instance_delete", embed)

    @Cog.listener("on_scheduled_event_update")
    async def _log_scheduled_event_update(
        self,
        before: discord.ScheduledEvent,
        after: discord.ScheduledEvent,
    ) -> None:
        embed = self._log_embed(
            title="Scheduled Event Updated",
            description=f"Scheduled Event **{after.name}** was updated",
            footer=f"Event ID: {after.id}",
        )
        await self._log_event(after.guild.id, "scheduled_event_update", embed)

    @Cog.listener("on_scheduled_event_user_add")
    async def _log_scheduled_event_user_add(
        self,
        event: discord.ScheduledEvent,
        user: Union[discord.Member, discord.User],
    ) -> None:
        embed = self._log_embed(
            title="Scheduled Event Subscribed",
            description=f"{user.mention} subscribed to event **{event.name}**",
            footer=f"Event ID: {event.id}",
            author=user,
        )
        await self._log_event(event.guild.id, "scheduled_event_user_add", embed)

    @Cog.listener("on_scheduled_event_user_remove")
    async def _log_scheduled_event_user_remove(
        self,
        event: discord.ScheduledEvent,
        user: Union[discord.Member, discord.User],
    ) -> None:
        embed = self._log_embed(
            title="Scheduled Event Unsubscribed",
            description=f"{user.mention} unsubscribed from event **{event.name}**",
            footer=f"Event ID: {event.id}",
            author=user,
        )
        await self._log_event(event.guild.id, "scheduled_event_user_remove", embed)

    @Cog.listener("on_automod_rule_update")
    async def _log_automod_rule_update(
        self,
        before: discord.AutoModRule,
        after: discord.AutoModRule,
    ) -> None:
        embed = self._log_embed(
            title="AutoMod Rule Updated",
            description=f"Rule **{after.name}** was updated",
            footer=f"Rule ID: {after.id}",
        )
        await self._log_event(after.guild.id, "automod_rule_update", embed)

    @Cog.listener("on_webhooks_update")
    async def _log_webhooks_update(
        self,
        channel: discord.abc.GuildChannel,
    ) -> None:
        if not getattr(channel, "guild", None):
            return
        entry = await self._audit_entry(
            channel.guild,
            discord.AuditLogAction.webhook_create,
            check=lambda e: (
                getattr(getattr(e, "target", None), "id", None) == channel.id
                or getattr(getattr(e, "extra", None), "channel_id", None) == channel.id
            ),
        )
        if entry:
            actor = entry.user
            embed = self._log_embed(
                title="Webhook Created",
                description=f"{actor.mention if actor else 'A user'} created a webhook in {channel.mention}",
                fields=self._actor_fields(entry),
                footer=f"Channel ID: {channel.id}",
                author=actor,
            )
            await self._log_event(channel.guild.id, "webhook_create", embed)
            return

        entry = await self._audit_entry(channel.guild, discord.AuditLogAction.webhook_delete)
        if entry:
            actor = entry.user
            embed = self._log_embed(
                title="Webhook Deleted",
                description=f"{actor.mention if actor else 'A user'} deleted a webhook in {channel.mention}",
                fields=self._actor_fields(entry),
                footer=f"Channel ID: {channel.id}",
                author=actor,
            )
            await self._log_event(channel.guild.id, "webhook_delete", embed)
            return

        entry = await self._audit_entry(channel.guild, discord.AuditLogAction.webhook_update)
        actor = entry.user if entry else None
        embed = self._log_embed(
            title="Webhook Updated",
            description=f"{actor.mention if actor else 'Webhooks were'} updated in {channel.mention}",
            fields=self._actor_fields(entry),
            footer=f"Channel ID: {channel.id}",
            author=actor,
        )
        await self._log_event(channel.guild.id, "webhook_update", embed)

    @Cog.listener("on_guild_integrations_update")
    async def _log_integrations_update(
        self,
        guild: discord.Guild,
    ) -> None:
        entry = await self._audit_entry(guild, discord.AuditLogAction.integration_create)
        if entry:
            actor = entry.user
            embed = self._log_embed(
                title="Integration Added",
                description=f"Integration was added by {actor.mention if actor else 'a user'}",
                fields=self._actor_fields(entry),
                footer=f"Guild ID: {guild.id}",
                author=actor,
            )
            await self._log_event(guild.id, "integration_create", embed)
            return

        entry = await self._audit_entry(guild, discord.AuditLogAction.integration_delete)
        if entry:
            actor = entry.user
            embed = self._log_embed(
                title="Integration Removed",
                description=f"Integration was removed by {actor.mention if actor else 'a user'}",
                fields=self._actor_fields(entry),
                footer=f"Guild ID: {guild.id}",
                author=actor,
            )
            await self._log_event(guild.id, "integration_delete", embed)
            return

        entry = await self._audit_entry(guild, discord.AuditLogAction.integration_update)
        actor = entry.user if entry else None
        embed = self._log_embed(
            title="Integration Updated",
            description=f"Integrations were updated by {actor.mention if actor else 'a user'}",
            fields=self._actor_fields(entry),
            footer=f"Guild ID: {guild.id}",
            author=actor,
        )
        await self._log_event(guild.id, "integration_update", embed)

    @Cog.listener("on_soundboard_sound_create")
    async def _log_soundboard_create(
        self,
        sound: Any,
    ) -> None:
        guild = getattr(sound, "guild", None)
        if not guild:
            return
        embed = self._log_embed(
            title="Soundboard Sound Created",
            description=f"Soundboard sound **{getattr(sound, 'name', 'Sound')}** was created",
            footer=f"Sound ID: {getattr(sound, 'id', 'Unknown')}",
        )
        await self._log_event(guild.id, "soundboard_sound_create", embed)

    @Cog.listener("on_soundboard_sound_delete")
    async def _log_soundboard_delete(
        self,
        sound: Any,
    ) -> None:
        guild = getattr(sound, "guild", None)
        if not guild:
            return
        embed = self._log_embed(
            title="Soundboard Sound Deleted",
            description=f"Soundboard sound **{getattr(sound, 'name', 'Sound')}** was deleted",
            footer=f"Sound ID: {getattr(sound, 'id', 'Unknown')}",
        )
        await self._log_event(guild.id, "soundboard_sound_delete", embed)

    @Cog.listener("on_soundboard_sound_update")
    async def _log_soundboard_update(
        self,
        before: Any,
        after: Any,
    ) -> None:
        guild = getattr(after, "guild", None)
        if not guild:
            return
        embed = self._log_embed(
            title="Soundboard Sound Updated",
            description=f"Soundboard sound **{getattr(after, 'name', 'Sound')}** was updated",
            footer=f"Sound ID: {getattr(after, 'id', 'Unknown')}",
        )
        await self._log_event(guild.id, "soundboard_sound_update", embed)

    @Cog.listener("on_mod_action")
    async def _log_mod_action(
        self,
        guild: discord.Guild,
        actor: Union[discord.Member, discord.User],
        target: Any,
        action: str,
        reason: str,
        case_id: Optional[str] = None,
    ) -> None:
        if not guild:
            return
        target_str = target.mention if hasattr(target, "mention") else f"`{target}`"
        target_id = getattr(target, "id", target)
        embed = self._log_embed(
            title=f"Moderation Action" + (f" — Case #{case_id}" if case_id else ""),
            description=f"{actor.mention} executed **{action.lower()}** on {target_str}",
            fields=[
                ("Target", f"{target_str} (`{target_id}`)" if target_id else str(target), True),
                ("Moderator", f"{actor.mention} (`{actor.id}`)", True),
                ("Action", f"`{action.upper()}`", True),
                ("Reason", reason[:1024] if reason else "*No reason provided*", False),
            ],
            footer=("Case ID: " + str(case_id) + " • " if case_id else "")
            + f"Target ID: {target_id}",
            author=actor,
        )
        ignore = [actor.id]
        if hasattr(target, "id"):
            ignore.append(target.id)
        await self._log_event(guild.id, "mod_action", embed, ignore_ids=ignore)
