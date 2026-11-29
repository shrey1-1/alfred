# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

import asyncio
import json
import time
from contextlib import suppress
from typing import (
    TYPE_CHECKING,
    Optional,
)

import aiohttp
import discord
from discord import (
    AuditLogAction,
    AuditLogEntry,
    Guild,
    Member,
    Permissions,
)

from bot.slug.compat import log
from bot.slug.compat import is_dangerous
from bot.slug.compat import resolve_locale, tr
from bot.slug.log_buffer import LogBuffer
from bot.slug.squall_client import get_client as _antitls
from cogs.security.cache import AntiNukeCache
from cogs.security.models import AntiNukeConfig, AntiNukeModule

if TYPE_CHECKING:
    from bot.slug.compat import Slug


_DANGEROUS_PERMS: int = Permissions(
    administrator=True,
    ban_members=True,
    kick_members=True,
    manage_guild=True,
    manage_roles=True,
    manage_channels=True,
    manage_webhooks=True,
    manage_expressions=True,
    manage_nicknames=True,
).value

_ACTION_MODULE: dict[AuditLogAction, str] = {
    AuditLogAction.ban: "ban",
    AuditLogAction.kick: "kick",
    AuditLogAction.bot_add: "botadd",
    AuditLogAction.channel_create: "channelcreate",
    AuditLogAction.channel_delete: "channeldelete",
    AuditLogAction.role_create: "rolecreate",
    AuditLogAction.role_delete: "roledelete",
    AuditLogAction.role_update: "editrole",
    AuditLogAction.member_role_update: "giverole",
    AuditLogAction.emoji_create: "emoji_add",
    AuditLogAction.emoji_delete: "emoji_remove",
    AuditLogAction.emoji_update: "emoji_update",
    AuditLogAction.member_update: "mute",
    AuditLogAction.webhook_create: "webhook",
    AuditLogAction.guild_update: "vanity",
}

_MODULE_BUCKET: dict[str, str] = {
    "emoji_add": "emoji",
    "emoji_remove": "emoji",
    "emoji_update": "emoji",
}

_CFG_TTL = 30.0
_AN_LOG_WINDOW = 10.0

_ACTION_DISPLAY: dict[str, str] = {
    "ban": "Member Ban",
    "kick": "Member Kick",
    "botadd": "Bot Added",
    "channelcreate": "Channel Create",
    "channeldelete": "Channel Delete",
    "rolecreate": "Role Create",
    "roledelete": "Role Delete",
    "editrole": "Role Edit",
    "giverole": "Role Grant",
    "emoji": "Emoji Modify",
    "emoji_add": "Emoji Create",
    "emoji_remove": "Emoji Delete",
    "emoji_update": "Emoji Edit",
    "mute": "Member Mute",
    "webhook": "Webhook Create",
    "vanity": "Vanity URL",
}

_PUNISHMENT_DISPLAY: dict[str, str] = {
    "ban": "Ban",
    "kick": "Kick",
    "strip": "Strip Roles",
    "softban": "Soft Ban",
}

_cfg_store: dict[int, tuple[float, Optional[AntiNukeConfig]]] = {}
_mod_store: dict[int, tuple[float, dict[str, AntiNukeModule]]] = {}
_an_log_buffer: Optional["LogBuffer"] = None


async def _flush_antinuke_log(key, entries: list) -> None:
    guild, channel = key
    by_actor: dict[int, dict] = {}
    for e in entries:
        a = by_actor.setdefault(
            e["actor_id"],
            {
                "actor_mention": e["actor_mention"],
                "actions": {},
                "punishments": set(),
                "ts": e.get("ts"),
                "punish_ms": e.get("punish_ms"),
                "punish_executed": e.get("punish_executed", False),
            },
        )
        a["actions"][e["action"]] = a["actions"].get(e["action"], 0) + e["count"]
        a["punishments"].add(e["punishment"])
        if e.get("punish_executed"):
            a["punish_executed"] = True
        if e.get("punish_ms") is not None and a["punish_ms"] is None:
            a["punish_ms"] = e["punish_ms"]

    now = discord.utils.utcnow()
    embeds: list[discord.Embed] = []

    for actor_id, info in list(by_actor.items())[:10]:
        actions = info["actions"]
        punishments = sorted(info["punishments"])
        ts = info.get("ts")
        punish_ms = info.get("punish_ms")
        punish_executed = info.get("punish_executed", False)

        action_lines = "\n".join(
            f"`{_ACTION_DISPLAY.get(a, a.title())}` ×{n}" for a, n in actions.items()
        )
        punish_line = " · ".join(_PUNISHMENT_DISPLAY.get(p, p.title()) for p in punishments)
        total_triggers = sum(actions.values())

        detail_lines = [
            f"Triggers: `{total_triggers}`",
            f"Punishment: `{punish_line}`",
        ]
        if ts:
            detail_lines.append(f"Detected: <t:{ts}:R> (<t:{ts}:T>)")
        if punish_executed and punish_ms is not None:
            detail_lines.append(f"Punished in: `{punish_ms / 1000:.2f}s`")
        elif not punish_executed:
            detail_lines.append("Status: `Recovery only`")

        desc = (
            f"**Moderator**\n{info['actor_mention']} `[{actor_id}]`\n"
            f"​\n"
            f"**Action**\n{action_lines}\n"
            f"​\n"
            f"**Details**\n" + "\n".join(detail_lines)
        )

        embed = discord.Embed(
            title="AntiNuke Event",
            description=desc,
            color=discord.Color.red(),
        )
        embed.set_footer(text=f"Guild: {guild.id} · window {_AN_LOG_WINDOW:g}s")
        embed.timestamp = now
        embeds.append(embed)

    if not embeds:
        return

    for _attempt in range(3):
        try:
            await channel.send(embeds=embeds)
            break
        except discord.HTTPException as exc:
            if exc.status == 429:
                retry_after = getattr(exc, "retry_after", None) or 2.0
                await asyncio.sleep(min(float(retry_after), 5.0))
            else:
                break


def _get_antinuke_log_buffer() -> "LogBuffer":
    global _an_log_buffer
    if _an_log_buffer is None:
        _an_log_buffer = LogBuffer(
            _flush_antinuke_log,
            window_seconds=_AN_LOG_WINDOW,
        )
    return _an_log_buffer


def _cache_get(
    store: dict,
    key: int,
) -> tuple[bool, object]:
    entry = store.get(key)
    if entry and time.monotonic() < entry[0]:
        return True, entry[1]
    return False, None


def invalidate_guild(guild_id: int) -> None:
    _cfg_store.pop(guild_id, None)
    _mod_store.pop(guild_id, None)


class AntiNukeGuardian:
    def __init__(
        self,
        bot: "Slug",
    ) -> None:
        self.bot = bot
        self.redis = bot.redis
        self.an_cache = AntiNukeCache(bot.redis)
        self._guild_sems: dict[int, asyncio.Semaphore] = {}
        self._revert_sems: dict[int, asyncio.Semaphore] = {}
        self._actor_locks: dict[tuple[int, int], asyncio.Lock] = {}
        self._audit_fetch_sem: asyncio.Semaphore = asyncio.Semaphore(4)
        self._gateway_last: dict[tuple[int, AuditLogAction], float] = {}
        self._loose_last: dict[tuple[int, AuditLogAction], float] = {}
        self._handled: dict[tuple[int, int], float] = {}
        self._revert_tasks: dict[tuple[int, str], asyncio.Task] = {}
        self._suppress_capture: dict[int, float] = {}
        self._episodes: dict[int, dict] = {}

    def _guild_sem(self, guild_id: int) -> asyncio.Semaphore:
        if guild_id not in self._guild_sems:
            self._guild_sems[guild_id] = asyncio.Semaphore(3)
        return self._guild_sems[guild_id]

    def _revert_sem(self, guild_id: int) -> asyncio.Semaphore:
        if guild_id not in self._revert_sems:
            self._revert_sems[guild_id] = asyncio.Semaphore(4)
        return self._revert_sems[guild_id]

    def _actor_lock(self, guild_id: int, actor_id: int) -> asyncio.Lock:
        key = (guild_id, actor_id)
        if key not in self._actor_locks:
            self._actor_locks[key] = asyncio.Lock()
        return self._actor_locks[key]

    @staticmethod
    async def _can_punish(
        guild: Guild,
        actor: object,
        punishment: str,
    ) -> bool:
        me = guild.me
        if me is None:
            return False
        perms = me.guild_permissions
        if punishment in ("ban", "softban"):
            if not perms.ban_members:
                return False
        elif punishment == "kick":
            if not perms.kick_members:
                return False
        elif punishment == "strip":
            if not perms.manage_roles:
                return False
        if not isinstance(actor, Member):
            try:
                actor = await guild.fetch_member(getattr(actor, "id", None) or 0)
            except (discord.NotFound, discord.HTTPException):
                return False
            if actor is None:
                return False
        if actor.id == guild.owner_id:
            return False
        if actor.top_role >= me.top_role:
            return False
        return True

    _HANDLED_TTL = 200.0
    _PUNISH_WINDOW = 30.0
    _RECOVERY_MAX = 180.0
    _HOLD = 600.0

    def _episode_start(
        self,
        guild_id: int,
    ) -> dict:
        now = time.monotonic()
        ep = self._episodes.get(guild_id)
        if ep is None or (ep["hold_until"] and now > ep["hold_until"]):
            ep = {
                "start": now,
                "punish_closed": False,
                "recovery_closed": False,
                "hold_until": 0.0,
            }
            self._episodes[guild_id] = ep
        return ep

    def _on_hold(self, guild_id: int) -> bool:
        ep = self._episodes.get(guild_id)
        return bool(ep and ep["hold_until"] and time.monotonic() < ep["hold_until"])

    def _mark_handled(self, guild_id: int, actor_id: int) -> bool:
        key = (guild_id, actor_id)
        ts = self._handled.get(key)
        newly = ts is None or (time.monotonic() - ts > self._HANDLED_TTL)
        self._handled[key] = time.monotonic()
        return newly

    def _clear_handled(self, guild_id: int, actor_id: int) -> None:
        self._handled.pop((guild_id, actor_id), None)

    def _is_handled(self, guild_id: int, actor_id: int) -> bool:
        ts = self._handled.get((guild_id, actor_id))
        if ts is None:
            return False
        if time.monotonic() - ts > self._HANDLED_TTL:
            self._handled.pop((guild_id, actor_id), None)
            return False
        return True

    def _ensure_revert(self, key: tuple[int, str], factory) -> None:
        existing = self._revert_tasks.get(key)
        if existing and not existing.done():
            return

        task: asyncio.Task | None = None

        async def _run() -> None:
            try:
                await factory()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                log.warning("[antinuke] revert task %s failed: %s", key, exc)
            finally:
                if self._revert_tasks.get(key) is task:
                    self._revert_tasks.pop(key, None)

        task = asyncio.create_task(_run())
        self._revert_tasks[key] = task

    def _cancel_recovery(self, guild_id: int) -> None:
        for key, task in list(self._revert_tasks.items()):
            if key[0] == guild_id and not task.done():
                task.cancel()

    def shutdown(self) -> None:
        for task in list(self._revert_tasks.values()):
            if not task.done():
                task.cancel()
        self._revert_tasks.clear()

    def prune(self) -> None:
        now = time.monotonic()
        for raw_id in [k for k, ts in self._handled.items() if now - ts > self._HANDLED_TTL]:
            self._handled.pop(raw_id, None)
        for obj_id in [
            k for k, ts in self._suppress_capture.items() if now - ts > self._SUPPRESS_TTL
        ]:
            self._suppress_capture.pop(obj_id, None)
        cutoff = self._HOLD + self._RECOVERY_MAX
        for gid in [
            g
            for g, ep in self._episodes.items()
            if (ep["hold_until"] and now > ep["hold_until"]) or (now - ep["start"] > cutoff)
        ]:
            self._episodes.pop(gid, None)

    _SUPPRESS_TTL = 15.0

    @staticmethod
    def _capture_enabled(guild_id: int) -> bool:
        entry = _cfg_store.get(guild_id)
        if entry is None or time.monotonic() >= entry[0]:
            return True
        cfg = entry[1]
        return bool(cfg and cfg.enabled)

    def _suppress_capture_id(self, obj_id: int) -> None:
        self._suppress_capture[obj_id] = time.monotonic()

    def _capture_suppressed(self, obj_id: int) -> bool:
        ts = self._suppress_capture.get(obj_id)
        if ts is None:
            return False
        if time.monotonic() - ts > self._SUPPRESS_TTL:
            self._suppress_capture.pop(obj_id, None)
            return False
        return True

    def _recover(
        self,
        guild: Guild,
        action: str,
        actor_id: int,
    ) -> bool:
        """Fire a deduped recovery task for high-volume nuke actions.

        Returns True when the action was a recoverable high-volume type
        (caller should short-circuit), False otherwise. Recovery is bounded:
        once an episode has run for _RECOVERY_MAX it is abandoned and the
        guild is put on a _HOLD cooldown for both punish and recovery.
        """
        gid = guild.id
        if action not in ("channelcreate", "rolecreate", "channeldelete", "roledelete"):
            return False

        ep = self._episodes.get(gid)
        if ep is not None:
            now = time.monotonic()
            if ep["hold_until"] and now < ep["hold_until"]:
                return True
            if ep["recovery_closed"]:
                return True
            if now - ep["start"] >= self._RECOVERY_MAX:
                ep["recovery_closed"] = True
                ep["hold_until"] = now + self._HOLD
                self._cancel_recovery(gid)
                log.warning(
                    "[antinuke] recovery exceeded %.0fs in %s — abandoning, "
                    "holding punish+recovery for %.0fm",
                    self._RECOVERY_MAX,
                    gid,
                    self._HOLD / 60,
                )
                return True

        if action in ("channelcreate", "rolecreate"):
            self._ensure_revert(
                (gid, action),
                lambda: self._revert_creates(guild, action, actor_id),
            )
        elif action == "channeldelete":
            self._ensure_revert(
                (gid, "channeldelete"),
                lambda: self._revert_deletes(guild, actor_id),
            )
        elif action == "roledelete":
            self._ensure_revert(
                (gid, "roledelete"),
                lambda: self._revert_role_deletes(guild, actor_id),
            )
        return True

    async def get_config(
        self,
        guild_id: int,
    ) -> Optional[AntiNukeConfig]:
        hit, val = _cache_get(_cfg_store, guild_id)
        if hit:
            return val
        row = await self.bot.db.fetchrow(
            "SELECT * FROM antinuke.config WHERE guild_id = $1",
            guild_id,
        )
        cfg = AntiNukeConfig.model_validate(dict(row)) if row else None
        _cfg_store[guild_id] = (time.monotonic() + _CFG_TTL, cfg)
        return cfg

    async def get_modules(
        self,
        guild_id: int,
    ) -> dict[str, AntiNukeModule]:
        hit, val = _cache_get(_mod_store, guild_id)
        if hit:
            return val
        rows = await self.bot.db.fetch(
            "SELECT * FROM antinuke.modules WHERE guild_id = $1",
            guild_id,
        )
        modules = {r["module"]: AntiNukeModule.model_validate(dict(r)) for r in rows}
        _mod_store[guild_id] = (time.monotonic() + _CFG_TTL, modules)
        return modules

    async def capture_channel_snapshot(
        self,
        channel: discord.abc.GuildChannel,
    ) -> None:
        if self._capture_suppressed(channel.id) or not self._capture_enabled(channel.guild.id):
            return
        guild = channel.guild
        cat = getattr(channel, "category", None)
        snapshot = json.dumps(
            {
                "name": channel.name,
                "type": channel.type.value,
                "topic": getattr(channel, "topic", None),
                "bitrate": getattr(channel, "bitrate", None),
                "user_limit": getattr(channel, "user_limit", None),
                "category_id": cat.id if cat else None,
            }
        )
        buf_key = f"an:snap:channeldelete:{guild.id}"
        await self.redis.rpush(buf_key, snapshot)
        await self.redis.expire(buf_key, 300)

    async def capture_channel_creation(
        self,
        channel: discord.abc.GuildChannel,
    ) -> None:
        if self._capture_suppressed(channel.id) or not self._capture_enabled(channel.guild.id):
            return
        buf_key = f"an:snap:channelcreate:{channel.guild.id}"
        await self.redis.sadd(buf_key, channel.id)
        await self.redis.expire(buf_key, 300)

    async def capture_role_snapshot(
        self,
        role: discord.Role,
    ) -> None:
        if self._capture_suppressed(role.id) or not self._capture_enabled(role.guild.id):
            return
        snapshot = json.dumps(
            {
                "name": role.name,
                "permissions": role.permissions.value,
                "color": role.colour.value,
                "hoist": role.hoist,
                "mentionable": role.mentionable,
            }
        )
        buf_key = f"an:snap:roledelete:{role.guild.id}"
        await self.redis.rpush(buf_key, snapshot)
        await self.redis.expire(buf_key, 300)

    async def capture_role_creation(
        self,
        role: discord.Role,
    ) -> None:
        if self._capture_suppressed(role.id) or not self._capture_enabled(role.guild.id):
            return
        buf_key = f"an:snap:rolecreate:{role.guild.id}"
        await self.redis.sadd(buf_key, role.id)
        await self.redis.expire(buf_key, 300)

    async def _revert_deletes(
        self,
        guild: Guild,
        actor_id: int,
    ) -> None:
        await asyncio.sleep(1.0)
        buf_key = f"an:snap:channeldelete:{guild.id}"
        raw_list = await self.redis.lrange(buf_key, 0, -1)
        await self.redis.delete(buf_key)
        undo_key = f"an:undo:{guild.id}:channeldelete:{actor_id}"
        undo_list = await self.redis.lrange(undo_key, 0, -1)
        await self.redis.delete(undo_key)
        if not raw_list:
            raw_list = undo_list
        client = _antitls()
        for raw in raw_list:
            if self._on_hold(guild.id):
                break
            await asyncio.sleep(0.4)
            data = json.loads(raw)
            ch_type = data["type"]
            payload: dict = {"name": data["name"], "type": ch_type}
            category_id = data.get("category_id")
            if category_id:
                cat = guild.get_channel(category_id)
                if isinstance(cat, discord.CategoryChannel):
                    payload["parent_id"] = str(category_id)
            if ch_type in (
                discord.ChannelType.text.value,
                discord.ChannelType.forum.value,
            ):
                payload["topic"] = data.get("topic") or ""
            elif ch_type in (
                discord.ChannelType.voice.value,
                discord.ChannelType.stage_voice.value,
            ):
                if data.get("bitrate"):
                    payload["bitrate"] = data["bitrate"]
                if data.get("user_limit") is not None:
                    payload["user_limit"] = data["user_limit"]
            try:
                status, body = await client.create_channel(
                    guild.id,
                    payload,
                    reason="AntiNuke: channeldelete rollback",
                )
                if isinstance(body, dict) and body.get("id"):
                    self._suppress_capture_id(int(body["id"]))
                if not (200 <= status < 300):
                    log.warning(
                        "[antinuke] _revert_deletes: recreate %r returned %s",
                        data.get("name"),
                        status,
                    )
            except Exception as exc:
                log.warning(
                    "[antinuke] _revert_deletes: could not recreate channel %r: %s",
                    data.get("name"),
                    exc,
                )

    async def _revert_role_deletes(
        self,
        guild: Guild,
        actor_id: int,
    ) -> None:
        await asyncio.sleep(1.0)
        buf_key = f"an:snap:roledelete:{guild.id}"
        raw_list = await self.redis.lrange(buf_key, 0, -1)
        await self.redis.delete(buf_key)
        undo_key = f"an:undo:{guild.id}:roledelete:{actor_id}"
        undo_list = await self.redis.lrange(undo_key, 0, -1)
        await self.redis.delete(undo_key)
        if not raw_list:
            raw_list = undo_list
        client = _antitls()
        for raw in raw_list:
            if self._on_hold(guild.id):
                break
            await asyncio.sleep(0.4)
            data = json.loads(raw)
            payload = {
                "name": data["name"],
                "permissions": str(data["permissions"]),
                "color": data["color"],
                "hoist": data.get("hoist", False),
                "mentionable": data.get("mentionable", False),
            }
            try:
                status, body = await client.create_role(
                    guild.id,
                    payload,
                    reason="AntiNuke: roledelete rollback",
                )
                if isinstance(body, dict) and body.get("id"):
                    self._suppress_capture_id(int(body["id"]))
                if not (200 <= status < 300):
                    log.warning(
                        "[antinuke] _revert_role_deletes: recreate %r returned %s",
                        data.get("name"),
                        status,
                    )
            except Exception as exc:
                log.warning(
                    "[antinuke] _revert_role_deletes: could not recreate role %r: %s",
                    data.get("name"),
                    exc,
                )

    async def _revert_editrole(
        self,
        guild: Guild,
        role_id: int,
        before_perms: int,
    ) -> None:
        await asyncio.sleep(1.0)
        role = guild.get_role(role_id)
        if not role:
            return
        with suppress(discord.HTTPException, discord.Forbidden):
            await role.edit(
                permissions=discord.Permissions(before_perms),
                reason="AntiNuke: editrole rollback",
            )

    async def _revert_creates(
        self,
        guild: Guild,
        action: str,
        actor_id: int,
    ) -> None:
        await asyncio.sleep(1.0)
        if action == "channelcreate":
            getter = guild.get_channel
        elif action == "rolecreate":
            getter = guild.get_role
        else:
            return

        sem = self._revert_sem(guild.id)
        client = _antitls()

        async def _delete(target_id: int) -> None:
            obj = getter(target_id)
            if not obj:
                return
            self._suppress_capture_id(target_id)
            async with sem:
                try:
                    if action == "channelcreate":
                        status, _ = await client.delete_channel(
                            target_id,
                            reason=f"AntiNuke: {action} rollback",
                        )
                    else:
                        status, _ = await client.delete_role(
                            guild.id,
                            target_id,
                            reason=f"AntiNuke: {action} rollback",
                        )
                except Exception as exc:
                    log.warning(
                        "[antinuke] _revert_creates: could not delete %s %s: %s",
                        action,
                        target_id,
                        exc,
                    )
                    return
                if status == 404:
                    log.debug(
                        "[antinuke] _revert_creates: %s %s already deleted",
                        action,
                        target_id,
                    )
                elif not (200 <= status < 300):
                    log.warning(
                        "[antinuke] _revert_creates: delete %s %s returned %s",
                        action,
                        target_id,
                        status,
                    )

        buf_key = f"an:snap:{action}:{guild.id}"
        claimed_any = False
        while True:
            if self._on_hold(guild.id):
                break
            batch = await self.redis.spop(buf_key, 20)
            if not batch:
                break
            claimed_any = True
            await asyncio.gather(*(_delete(int(raw_id)) for raw_id in batch))
            await asyncio.sleep(0.4)

        if not claimed_any:
            undo_key = f"an:undo:{guild.id}:{action}:{actor_id}"
            while True:
                if self._on_hold(guild.id):
                    break
                batch = await self.redis.spop(undo_key, 20)
                if not batch:
                    break
                await asyncio.gather(*(_delete(int(raw_id)) for raw_id in batch))
                await asyncio.sleep(0.4)

    async def _revert_giverole(self, guild: Guild, actor_id: int) -> None:
        await asyncio.sleep(1.0)
        undo_key = f"an:undo:{guild.id}:giverole:{actor_id}"
        snapshots = await self.redis.lrange(undo_key, 0, -1)
        await self.redis.delete(undo_key)
        client = _antitls()
        for raw in snapshots:
            data = json.loads(raw)
            target_id = data["target_id"]
            role_ids_to_remove = set(data["role_ids"])
            try:
                member = guild.get_member(target_id) or await guild.fetch_member(target_id)
                keep_ids = [
                    r.id
                    for r in member.roles
                    if r.id != guild.id and r.id not in role_ids_to_remove
                ]
                await client.edit_member_roles(
                    guild.id,
                    target_id,
                    keep_ids,
                    reason="AntiNuke: giverole rollback",
                )
            except (discord.NotFound, discord.HTTPException, discord.Forbidden) as exc:
                log.warning(
                    "[antinuke] _revert_giverole: failed for member %s: %s",
                    target_id,
                    exc,
                )

    async def _revert_emoji_creates(self, guild: Guild, actor_id: int) -> None:
        await asyncio.sleep(1.0)
        undo_key = f"an:undo:{guild.id}:emoji_add:{actor_id}"
        ids = await self.redis.smembers(undo_key)
        await self.redis.delete(undo_key)
        for raw_id in ids:
            emoji = guild.get_emoji(int(raw_id))
            if emoji:
                with suppress(discord.HTTPException, discord.Forbidden):
                    await emoji.delete(reason="AntiNuke: emoji_add rollback")

    async def _revert_emoji_deletes(self, guild: Guild, actor_id: int) -> None:
        await asyncio.sleep(1.0)
        undo_key = f"an:undo:{guild.id}:emoji_remove:{actor_id}"
        snapshots = await self.redis.lrange(undo_key, 0, -1)
        await self.redis.delete(undo_key)
        async with aiohttp.ClientSession() as session:
            for raw in snapshots:
                data = json.loads(raw)
                ext = "gif" if data.get("animated") else "png"
                url = f"https://cdn.discordapp.com/emojis/{data['id']}.{ext}"
                try:
                    async with session.get(url) as resp:
                        if resp.status == 200:
                            image_bytes = await resp.read()
                            await guild.create_custom_emoji(
                                name=data["name"],
                                image=image_bytes,
                                reason="AntiNuke: emoji_remove rollback",
                            )
                except (discord.HTTPException, discord.Forbidden) as exc:
                    log.warning(
                        "[antinuke] _revert_emoji_deletes: failed for %r: %s",
                        data.get("name"),
                        exc,
                    )
                except Exception as exc:
                    log.warning(
                        "[antinuke] _revert_emoji_deletes: unexpected error for %r: %s",
                        data.get("name"),
                        exc,
                    )

    async def _revert_emoji_updates(self, guild: Guild, actor_id: int) -> None:
        await asyncio.sleep(1.0)
        undo_key = f"an:undo:{guild.id}:emoji_update:{actor_id}"
        snapshots = await self.redis.lrange(undo_key, 0, -1)
        await self.redis.delete(undo_key)
        for raw in snapshots:
            data = json.loads(raw)
            emoji = guild.get_emoji(data["id"])
            if emoji:
                with suppress(discord.HTTPException, discord.Forbidden):
                    await emoji.edit(name=data["name"], reason="AntiNuke: emoji_update rollback")

    async def _punish_id(
        self,
        guild_id: int,
        user_id: int,
        punishment: str,
        reason: str,
    ) -> bool:
        client = _antitls()
        started = time.monotonic()
        success = False
        status = 0
        for attempt in range(3):
            try:
                if punishment == "ban":
                    status, body = await client.ban(
                        guild_id,
                        user_id,
                        reason=reason,
                        priority="critical",
                    )
                    success = 200 <= status < 300 or status == 204
                elif punishment == "kick":
                    status, body = await client.kick(
                        guild_id,
                        user_id,
                        reason=reason,
                        priority="critical",
                    )
                    success = 200 <= status < 300 or status == 204
                elif punishment == "softban":
                    status, body = await client.request(
                        "PUT",
                        f"/api/v10/guilds/{guild_id}/bans/{user_id}",
                        json={"delete_message_seconds": 86400},
                        priority="critical",
                        reason=reason,
                    )
                    if 200 <= status < 300 or status == 204:
                        await client.unban(
                            guild_id,
                            user_id,
                            reason="AntiNuke softban: automatic unban",
                            priority="high",
                        )
                        success = True
                else:
                    break

                if status == 429:
                    retry_after = body.get("retry_after", 1.0) if isinstance(body, dict) else 1.0
                    wait = min(float(retry_after), 5.0)
                    log.warning(
                        "[antinuke] punish_id %s on %s/%s rate-limited, retrying in %.1fs (attempt %d)",
                        punishment,
                        guild_id,
                        user_id,
                        wait,
                        attempt + 1,
                    )
                    await asyncio.sleep(wait)
                    continue

                break
            except Exception as exc:
                log.warning(
                    "[antinuke] punish_id %s on %s/%s raised: %s",
                    punishment,
                    guild_id,
                    user_id,
                    exc,
                )
                break

        elapsed_ms = (time.monotonic() - started) * 1000
        if success:
            await self.an_cache.set_punished(guild_id, user_id, [])
        else:
            log.warning(
                "[antinuke] punish_id %s on %s/%s did not succeed (status %s, %.0fms)",
                punishment,
                guild_id,
                user_id,
                status,
                elapsed_ms,
            )
        return success

    async def _punish(
        self,
        guild: Guild,
        member: Member,
        punishment: str,
        reason: str,
    ) -> bool:
        snapshot_roles = [r.id for r in member.roles[1:]]
        success = False
        status = 0
        client = _antitls()
        started = time.monotonic()
        try:
            match punishment:
                case "ban":
                    status, _ = await client.ban(
                        guild.id,
                        member.id,
                        reason=reason,
                        priority="critical",
                    )
                    success = 200 <= status < 300 or status == 204
                case "kick":
                    status, _ = await client.kick(
                        guild.id,
                        member.id,
                        reason=reason,
                        priority="critical",
                    )
                    success = 200 <= status < 300 or status == 204
                case "softban":
                    status, _ = await client.request(
                        "PUT",
                        f"/api/v10/guilds/{guild.id}/bans/{member.id}",
                        json={"delete_message_seconds": 86400},
                        priority="critical",
                        reason=reason,
                    )
                    if 200 <= status < 300 or status == 204:
                        await client.unban(
                            guild.id,
                            member.id,
                            reason="AntiNuke softban: automatic unban",
                            priority="high",
                        )
                        success = True
                case "strip":
                    removable = [
                        r
                        for r in member.roles
                        if r.id != guild.id
                        and not r.managed
                        and r < guild.me.top_role
                        and is_dangerous(r)
                    ]
                    if removable:
                        keep_ids = [
                            r.id for r in member.roles if r not in removable and r.id != guild.id
                        ]
                        status, _ = await client.edit_member_roles(
                            guild.id,
                            member.id,
                            keep_ids,
                            reason=reason,
                            priority="critical",
                        )
                        success = 200 <= status < 300
        except Exception as exc:
            log.warning(
                "[antinuke] punish %s on %s/%s failed: %s",
                punishment,
                guild.id,
                member.id,
                exc,
            )
        finally:
            elapsed_ms = (time.monotonic() - started) * 1000
            log.info(
                "[antinuke] punish=%s guild=%s user=%s status=%s success=%s elapsed=%.1fms",
                punishment,
                guild.id,
                member.id,
                status,
                success,
                elapsed_ms,
            )

        if success:
            ttl = 10 if punishment == "strip" else None
            await self.an_cache.set_punished(
                guild.id,
                member.id,
                snapshot_roles,
                ttl=ttl,
            )
        return success

    async def _log(
        self,
        guild: Guild,
        cfg: AntiNukeConfig,
        actor: Member,
        action: str,
        count: int,
        punishment: str,
        punish_ms: float | None = None,
        punish_executed: bool = False,
    ) -> None:
        self.bot.dispatch(
            "mod_action",
            guild,
            guild.me,
            actor,
            "AntiNuke Alert",
            f"Action `{action}` triggered {count} times. Punishment: `{punishment}` (Enabled: `{cfg.enabled}`)",
        )
        if not cfg.log_channel:
            return
        channel = guild.get_channel(cfg.log_channel)
        if not channel:
            return
        _get_antinuke_log_buffer().push(
            (guild, channel),
            {
                "actor_id": actor.id,
                "actor_mention": actor.mention,
                "action": action,
                "count": count,
                "punishment": punishment,
                "ts": int(time.time()),
                "punish_ms": punish_ms,
                "punish_executed": punish_executed,
            },
        )

    _gateway_dedup_window = 8.0
    _loose_dedup_window = 5.0

    @staticmethod
    def _can_act(guild: Guild) -> bool:
        me = guild.me
        if me is None:
            return False
        perms = me.guild_permissions
        return perms.ban_members or perms.kick_members or perms.administrator

    async def handle_gateway(
        self,
        guild: Guild,
        target,
        action: AuditLogAction,
    ) -> None:
        if not self._can_act(guild):
            return
        key = (guild.id, action)
        now = time.monotonic()
        if now - self._gateway_last.get(key, 0.0) < self._gateway_dedup_window:
            return
        self._gateway_last[key] = now

        entries: list[AuditLogEntry] = []
        try:
            async with self._audit_fetch_sem:
                async for entry in guild.audit_logs(limit=10, action=action):
                    entries.append(entry)
        except (discord.HTTPException, discord.Forbidden):
            return
        except Exception as exc:
            log.warning(
                "[antinuke] handle_gateway %s for guild=%s target=%s failed: %s",
                action,
                guild.id,
                getattr(target, "id", None),
                exc,
            )
            return

        if entries:
            await asyncio.gather(
                *(self.handle(e) for e in entries),
                return_exceptions=True,
            )

    async def handle_gateway_loose(
        self,
        guild: Guild,
        action: AuditLogAction,
    ) -> None:
        if not self._can_act(guild):
            return
        key = (guild.id, action)
        now = time.monotonic()
        if now - self._loose_last.get(key, 0.0) < self._loose_dedup_window:
            return
        self._loose_last[key] = now

        try:
            async with self._audit_fetch_sem:
                async for entry in guild.audit_logs(limit=1, action=action):
                    await self.handle(entry)
                    return
        except (discord.HTTPException, discord.Forbidden):
            return
        except Exception as exc:
            log.warning(
                "[antinuke] handle_gateway_loose %s for guild=%s failed: %s",
                action,
                guild.id,
                exc,
            )

    async def handle(
        self,
        entry: AuditLogEntry,
    ) -> None:
        guild = entry.guild
        action = _ACTION_MODULE.get(entry.action)
        if not action:
            return

        actor = entry.user
        if not actor:
            user_id = entry.user_id
            if not user_id:
                log.warning(
                    "[antinuke] no executor on audit entry guild=%s action=%s target=%s entry_id=%s",
                    guild.id,
                    entry.action,
                    getattr(entry.target, "id", None),
                    entry.id,
                )
                return
            try:
                actor = guild.get_member(user_id) or await guild.fetch_member(user_id)
            except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                actor = None
            if actor is None:
                try:
                    actor = self.bot.get_user(user_id) or await self.bot.fetch_user(user_id)
                except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                    actor = None
            if actor is None:
                log.warning(
                    "[antinuke] unresolvable executor user_id=%s guild=%s action=%s target=%s entry_id=%s",
                    user_id,
                    guild.id,
                    entry.action,
                    getattr(entry.target, "id", None),
                    entry.id,
                )
                return

        if actor.id == guild.me.id:
            return

        if self._on_hold(guild.id):
            return

        if action == "giverole" and entry.target and actor.id == entry.target.id:
            return

        if not self._can_act(guild):
            return

        t0 = time.monotonic()
        try:
            entry_age_ms = (discord.utils.utcnow() - entry.created_at).total_seconds() * 1000
        except Exception:
            entry_age_ms = -1.0

        if entry_age_ms > 30_000:
            return

        if isinstance(actor, Member) and not actor.bot:
            pval = actor.guild_permissions.value & _DANGEROUS_PERMS
            if not pval:
                if action not in ("botadd", "webhook"):
                    return

        if self._is_handled(guild.id, actor.id) and self._recover(guild, action, actor.id):
            return

        cfg = await self.get_config(guild.id)
        if not cfg or not cfg.enabled:
            return

        if actor.id == guild.owner_id:
            return

        _eo_id = await self.bot.db.fetchval(
            "SELECT user_id FROM public.extra_owners WHERE guild_id = $1",
            guild.id,
        )
        if _eo_id and actor.id == _eo_id:
            return

        if cfg.owner_id and actor.id == cfg.owner_id:
            return

        if self._is_handled(guild.id, actor.id) or await self.redis.exists(
            f"an:punished:{guild.id}:{actor.id}"
        ):
            actor_role_ids = [r.id for r in actor.roles[1:]] if isinstance(actor, Member) else []
            is_bypassed, _, is_admin = await self.an_cache.actor_check(
                guild.id, actor.id, actor_role_ids, db=self.bot.db, module=action
            )
            if is_bypassed or is_admin:
                self._clear_handled(guild.id, actor.id)
                await self.redis.delete(f"an:punished:{guild.id}:{actor.id}")
                return

            self._mark_handled(guild.id, actor.id)
            if self._recover(guild, action, actor.id):
                return
            if (
                cfg.enabled
                and cfg.punishment in ("ban", "kick", "softban")
                and await self._can_punish(guild, actor, cfg.punishment)
            ):
                asyncio.create_task(
                    self._punish_id(
                        guild.id,
                        actor.id,
                        cfg.punishment,
                        f"AntiNuke: re-assert {cfg.punishment} | {action}",
                    )
                )
            if action == "emoji_add" and entry.target:
                undo_key = f"an:undo:{guild.id}:emoji_add:{actor.id}"
                await self.redis.sadd(undo_key, entry.target.id)
                await self.redis.expire(undo_key, 120, nx=True)
                asyncio.create_task(self._revert_emoji_creates(guild, actor.id))
            elif action == "emoji_remove" and entry.target:
                animated = getattr(entry.target, "animated", False)
                undo_key = f"an:undo:{guild.id}:emoji_remove:{actor.id}"
                await self.redis.rpush(
                    undo_key,
                    json.dumps(
                        {
                            "id": entry.target.id,
                            "name": entry.target.name,
                            "animated": animated,
                        }
                    ),
                )
                await self.redis.expire(undo_key, 120, nx=True)
                asyncio.create_task(self._revert_emoji_deletes(guild, actor.id))
            elif action == "emoji_update" and entry.target:
                before_name = getattr(entry.before, "name", None)
                if before_name:
                    undo_key = f"an:undo:{guild.id}:emoji_update:{actor.id}"
                    await self.redis.rpush(
                        undo_key,
                        json.dumps(
                            {
                                "id": entry.target.id,
                                "name": before_name,
                            }
                        ),
                    )
                    await self.redis.expire(undo_key, 120, nx=True)
                    asyncio.create_task(self._revert_emoji_updates(guild, actor.id))
            elif action == "giverole" and entry.target:
                added_roles = getattr(entry.after, "roles", None) or []
                role_ids = [r.id for r in added_roles]
                if role_ids:
                    undo_key = f"an:undo:{guild.id}:giverole:{actor.id}"
                    await self.redis.rpush(
                        undo_key,
                        json.dumps(
                            {
                                "target_id": entry.target.id,
                                "role_ids": role_ids,
                            }
                        ),
                    )
                    await self.redis.expire(undo_key, 120, nx=True)
                    asyncio.create_task(self._revert_giverole(guild, actor.id))
            return

        if await self.an_cache.is_seen(entry.id):
            return

        if action == "vanity":
            _guild_fields = (
                "vanity_url_code",
                "name",
                "icon",
                "banner",
                "splash",
                "description",
            )
            if not any(
                getattr(entry.before, f, None) != getattr(entry.after, f, None)
                for f in _guild_fields
            ):
                return

        if action == "mute":
            timeout = getattr(entry.after, "timed_out_until", None)
            if not timeout:
                return

        if action == "editrole":
            before_perms = getattr(entry.before, "permissions", Permissions.none())
            after_perms = getattr(entry.after, "permissions", Permissions.none())
            added_bits = (~before_perms.value) & after_perms.value
            if not (added_bits & _DANGEROUS_PERMS):
                target = getattr(entry, "target", None)
                if target:
                    locked = await self.bot.db.fetchval(
                        "SELECT 1 FROM antinuke.role_locks WHERE guild_id = $1 AND role_id = $2",
                        guild.id,
                        target.id,
                    )
                    if not locked:
                        return
                else:
                    return

        if action == "roledelete":
            target = getattr(entry, "target", None)
            if target:
                locked = await self.bot.db.fetchval(
                    "SELECT 1 FROM antinuke.role_locks WHERE guild_id = $1 AND role_id = $2",
                    guild.id,
                    target.id,
                )
                if not locked:
                    modules = await self.get_modules(guild.id)
                    mod = modules.get("roledelete")
                    if not mod or not mod.enabled:
                        return

        if self._is_handled(guild.id, actor.id) and self._recover(guild, action, actor.id):
            return

        actor_role_ids = [r.id for r in actor.roles[1:]] if isinstance(actor, Member) else []
        is_bypassed, already_punished, is_admin = await self.an_cache.actor_check(
            guild.id, actor.id, actor_role_ids, db=self.bot.db, module=action
        )
        if is_bypassed or is_admin:
            return

        modules = await self.get_modules(guild.id)
        bucket = _MODULE_BUCKET.get(action, action)
        mod = modules.get(action) or modules.get(bucket)
        if not mod or not mod.enabled:
            return

        count = await self.an_cache.increment_threshold(
            guild.id,
            bucket,
            actor.id,
            cfg.duration * 60,
        )
        if action in ("channelcreate", "rolecreate") and entry.target:
            undo_key = f"an:undo:{guild.id}:{action}:{actor.id}"
            await self.redis.sadd(undo_key, entry.target.id)
            await self.redis.expire(undo_key, cfg.duration * 60 + 30, nx=True)

        if action == "roledelete" and entry.target:
            before = entry.before
            perms = getattr(before, "permissions", discord.Permissions.none())
            colour = getattr(before, "colour", discord.Colour.default())
            snapshot = json.dumps(
                {
                    "name": getattr(before, "name", None)
                    or getattr(entry.target, "name", "unknown"),
                    "permissions": perms.value,
                    "color": colour.value,
                    "hoist": getattr(before, "hoist", False),
                    "mentionable": getattr(before, "mentionable", False),
                }
            )
            undo_key = f"an:undo:{guild.id}:roledelete:{actor.id}"
            await self.redis.rpush(undo_key, snapshot)
            await self.redis.expire(undo_key, cfg.duration * 60 + 30, nx=True)

        if action == "channeldelete" and entry.target:
            before = entry.before
            ch_type = getattr(before, "type", None)
            cat = getattr(before, "category", None)
            snapshot = json.dumps(
                {
                    "name": getattr(before, "name", None)
                    or getattr(entry.target, "name", "unknown"),
                    "type": ch_type.value if ch_type else discord.ChannelType.text.value,
                    "topic": getattr(before, "topic", None),
                    "bitrate": getattr(before, "bitrate", None),
                    "user_limit": getattr(before, "user_limit", None),
                    "category_id": cat.id if cat else None,
                }
            )
            undo_key = f"an:undo:{guild.id}:channeldelete:{actor.id}"
            await self.redis.rpush(undo_key, snapshot)
            await self.redis.expire(undo_key, cfg.duration * 60 + 30, nx=True)

        if action == "emoji_add" and entry.target:
            undo_key = f"an:undo:{guild.id}:emoji_add:{actor.id}"
            await self.redis.sadd(undo_key, entry.target.id)
            await self.redis.expire(undo_key, cfg.duration * 60 + 30, nx=True)

        if action == "emoji_remove" and entry.target:
            animated = getattr(entry.target, "animated", False)
            undo_key = f"an:undo:{guild.id}:emoji_remove:{actor.id}"
            await self.redis.rpush(
                undo_key,
                json.dumps(
                    {
                        "id": entry.target.id,
                        "name": entry.target.name,
                        "animated": animated,
                    }
                ),
            )
            await self.redis.expire(undo_key, cfg.duration * 60 + 30, nx=True)

        if action == "emoji_update" and entry.target:
            before_name = getattr(entry.before, "name", None)
            if before_name:
                undo_key = f"an:undo:{guild.id}:emoji_update:{actor.id}"
                await self.redis.rpush(
                    undo_key,
                    json.dumps(
                        {
                            "id": entry.target.id,
                            "name": before_name,
                        }
                    ),
                )
                await self.redis.expire(undo_key, cfg.duration * 60 + 30, nx=True)

        if action == "giverole" and entry.target:
            added_roles = getattr(entry.after, "roles", None) or []
            role_ids = [r.id for r in added_roles]
            if role_ids:
                undo_key = f"an:undo:{guild.id}:giverole:{actor.id}"
                await self.redis.rpush(
                    undo_key,
                    json.dumps(
                        {
                            "target_id": entry.target.id,
                            "role_ids": role_ids,
                        }
                    ),
                )
                await self.redis.expire(undo_key, cfg.duration * 60 + 30, nx=True)

        editrole_target_id: int | None = None
        editrole_before_perms: int | None = None
        if action == "editrole" and entry.target:
            editrole_target_id = entry.target.id
            editrole_before_perms = getattr(
                entry.before, "permissions", discord.Permissions.none()
            ).value

        pre_punish_ms = (time.monotonic() - t0) * 1000

        if count < mod.threshold:
            return

        newly_handled = self._mark_handled(guild.id, actor.id)
        ep = self._episode_start(guild.id)

        punishment = mod.punishment or cfg.punishment
        reason = f"AntiNuke: {action} | {count}/{mod.threshold} within {cfg.duration}m"

        async def _do_punish() -> None:
            nonlocal actor
            actor_lock = self._actor_lock(guild.id, actor.id)
            async with actor_lock:
                t_pun = time.monotonic()
                if cfg.enabled:
                    applied = punishment
                    if punishment in ("ban", "kick", "softban"):
                        success = await self._punish_id(
                            guild.id,
                            actor.id,
                            punishment,
                            reason,
                        )
                        if not success:
                            if not isinstance(actor, Member):
                                try:
                                    actor = await guild.fetch_member(actor.id)
                                except (discord.NotFound, discord.HTTPException):
                                    actor = None
                            if isinstance(actor, Member):
                                try:
                                    await self._punish(guild, actor, "strip", reason)
                                    applied = "strip(fallback)"
                                except Exception as exc:
                                    log.warning(
                                        "[antinuke] strip fallback failed for %s: %s",
                                        actor.id,
                                        exc,
                                    )
                    else:
                        if not isinstance(actor, Member):
                            try:
                                actor = await guild.fetch_member(actor.id)
                            except (discord.NotFound, discord.HTTPException):
                                return
                        try:
                            await self._punish(guild, actor, punishment, reason)
                        except Exception as exc:
                            log.exception("[antinuke] punish raised: %s", exc)

                    log.info(
                        "[antinuke] action=%s actor=%s punish=%s total_ms=%.0f",
                        action,
                        actor.id if actor else "unknown",
                        applied,
                        (time.monotonic() - t_pun) * 1000,
                    )

        async def _try_strip_fallback() -> None:
            nonlocal actor
            if not isinstance(actor, Member):
                try:
                    actor = await guild.fetch_member(actor.id)
                except (discord.NotFound, discord.HTTPException):
                    return
            if not isinstance(actor, Member):
                return
            me = guild.me
            if me is None:
                return
            removable = [
                r
                for r in actor.roles
                if r.id != guild.id and not r.managed and r < me.top_role and is_dangerous(r)
            ]
            if removable:
                with suppress(discord.HTTPException, discord.Forbidden):
                    client = _antitls()
                    keep_ids = [
                        r.id for r in actor.roles if r not in removable and r.id != guild.id
                    ]
                    await client.edit_member_roles(
                        guild.id,
                        actor.id,
                        keep_ids,
                        reason=f"AntiNuke: strip fallback (hierarchy prevented {punishment}) | {action}",
                        priority="critical",
                    )
                    await self.an_cache.set_punished(
                        guild.id, actor.id, [r.id for r in actor.roles[1:]]
                    )
                    log.info(
                        "[antinuke] strip fallback applied actor=%s guild=%s (could not %s)",
                        actor.id,
                        guild.id,
                        punishment,
                    )

        punish_elapsed_ms: float | None = None
        punish_executed = False

        if cfg.enabled and not ep["punish_closed"]:
            if time.monotonic() - ep["start"] >= self._PUNISH_WINDOW:
                ep["punish_closed"] = True
                log.info(
                    "[antinuke] punish window closed for guild %s — recovery only",
                    guild.id,
                )
            elif not await self._can_punish(guild, actor, punishment):
                if newly_handled:
                    log.warning(
                        "[antinuke] cannot %s actor %s in %s (hierarchy/permission) — trying strip fallback",
                        punishment,
                        actor.id,
                        guild.id,
                    )
                    await _try_strip_fallback()
                    await self.an_cache.set_punished(guild.id, actor.id, [])
            elif newly_handled:
                t_pun_start = time.monotonic()
                await _do_punish()
                punish_elapsed_ms = (time.monotonic() - t_pun_start) * 1000
                punish_executed = True

        followups: list = [
            self._log(
                guild,
                cfg,
                actor,
                action,
                count,
                punishment,
                punish_ms=punish_elapsed_ms,
                punish_executed=punish_executed,
            )
        ]
        if cfg.enabled:
            if self._recover(guild, action, actor.id):
                pass
            elif action == "editrole" and editrole_target_id and editrole_before_perms is not None:
                followups.append(
                    self._revert_editrole(guild, editrole_target_id, editrole_before_perms)
                )
            elif action == "giverole":
                followups.append(self._revert_giverole(guild, actor.id))
            elif action == "emoji_add":
                followups.append(self._revert_emoji_creates(guild, actor.id))
            elif action == "emoji_remove":
                followups.append(self._revert_emoji_deletes(guild, actor.id))
            elif action == "emoji_update":
                followups.append(self._revert_emoji_updates(guild, actor.id))
        asyncio.create_task(self._trigger_panic(guild, action))
        await asyncio.gather(*followups, return_exceptions=True)

    async def handle_botadd(
        self,
        member: discord.Member,
    ) -> None:
        if not member.bot:
            return
        guild = member.guild

        cfg = await self.get_config(guild.id)
        if not cfg or not cfg.enabled:
            log.info(
                "[antinuke] botadd %s in %s skipped: antinuke disabled",
                member.id,
                guild.id,
            )
            return

        modules = await self.get_modules(guild.id)
        mod = modules.get("botadd")
        if not mod or not mod.enabled:
            log.info(
                "[antinuke] botadd %s in %s skipped: module disabled",
                member.id,
                guild.id,
            )
            return

        found = False
        async for entry in guild.audit_logs(
            limit=5,
            action=AuditLogAction.bot_add,
        ):
            if not entry.target or entry.target.id != member.id:
                continue
            found = True
            actor = entry.user
            if not actor or actor.id == guild.me.id:
                break

            trusted = actor.id == guild.owner_id
            punished = False
            if not trusted:
                actor_role_ids = (
                    [r.id for r in actor.roles[1:]] if isinstance(actor, Member) else []
                )
                bypassed, punished, is_admin = await self.an_cache.actor_check(
                    guild.id,
                    actor.id,
                    actor_role_ids,
                    db=self.bot.db,
                    module="botadd",
                )
                trusted = bypassed or is_admin
            if trusted:
                log.info(
                    "[antinuke] botadd by %s in %s skipped: trusted (owner/whitelist/admin)",
                    getattr(actor, "id", None),
                    guild.id,
                )
                break

            try:
                await member.kick(reason="AntiNuke: unauthorized bot addition")
                log.info("[antinuke] botadd: removed bot %s from %s", member.id, guild.id)
            except (discord.HTTPException, discord.Forbidden) as exc:
                log.warning(
                    "[antinuke] botadd: could not remove bot %s from %s: %s",
                    member.id,
                    guild.id,
                    exc,
                )

            punishment = mod.punishment or cfg.punishment
            reason = "AntiNuke: unauthorized bot addition"
            await self._log(guild, cfg, actor, "botadd", 1, punishment)
            if (
                not punished
                and isinstance(actor, Member)
                and await self._can_punish(guild, actor, punishment)
            ):
                actor_lock = self._actor_lock(guild.id, actor.id)
                if not actor_lock.locked():
                    async with actor_lock:
                        if not await self.redis.exists(f"an:punished:{guild.id}:{actor.id}"):
                            async with self._guild_sem(guild.id):
                                await self._punish(guild, actor, punishment, reason)
            break

        if not found:
            log.info(
                "[antinuke] botadd %s in %s: no matching audit entry (timing/missing View Audit Log)",
                member.id,
                guild.id,
            )

    async def _trigger_panic(
        self,
        guild: Guild,
        action: str,
    ) -> None:
        try:
            panic_cfg = await self.bot.db.fetchrow(
                "SELECT * FROM antinuke.panic_config WHERE guild_id = $1",
                guild.id,
            )
            if not panic_cfg or not panic_cfg["enabled"] or not panic_cfg["auto_trigger"]:
                return
            for channel in guild.text_channels:
                try:
                    overwrite = channel.overwrites_for(guild.default_role)
                    overwrite.send_messages = False
                    await channel.set_permissions(
                        guild.default_role,
                        overwrite=overwrite,
                        reason="Panic mode: mass attack detected",
                    )
                except (discord.Forbidden, discord.HTTPException):
                    pass
            if panic_cfg["announcement_channel_id"]:
                ch = guild.get_channel(panic_cfg["announcement_channel_id"])
                if ch:
                    try:
                        await ch.send(
                            embed=discord.Embed(
                                title="Panic Mode Activated",
                                description=f"A mass attack has been detected (`{action}`). The server has been locked down.",
                                color=discord.Color.red(),
                            )
                        )
                    except (discord.Forbidden, discord.HTTPException):
                        pass
        except Exception as exc:
            log.warning("[panic] _trigger_panic failed guild=%s: %s", guild.id, exc)
