# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

import asyncio
import re
import time
from contextlib import suppress

import discord
from discord import AuditLogAction, AuditLogEntry
from discord.ext.commands import Cog

from bot.slug.compat import log
from cogs.security.modules._base import BaseSecurityMixin
from cogs.security.modules.filter.models import MUSIC_EXT
from bot.slug.compat import FILTER_EMOJI, FILTER_INVITE, FILTER_LINK, FILTER_SPOILER


_SPAM_SLOW_MIN = 10
_DUP_WS = re.compile(r"\s+")
_word_pattern_cache: dict[str, "re.Pattern[str] | None"] = {}


def _normalize_dup(
    content: str,
) -> str:
    if not content:
        return ""
    return _DUP_WS.sub(" ", content.strip().lower())


def _is_lowquality(
    content: str,
) -> bool:
    """Heuristic for low-effort / gibberish spam text."""
    c = (content or "").strip()
    if len(c) <= 4:
        return True
    letters = [ch for ch in c if ch.isalpha()]
    if letters:
        uniq_ratio = len(set(ch.lower() for ch in letters)) / len(letters)
        if uniq_ratio < 0.35:
            return True
    if " " not in c and len(c) >= 12:
        return True
    return False


def _obfuscation_pattern(
    word: str,
) -> "re.Pattern[str] | None":
    if word in _word_pattern_cache:
        return _word_pattern_cache[word]
    chars = [c for c in word if c.isalnum()]
    if len(chars) >= 2:
        body = r"[\W_]{0,3}".join(re.escape(c) for c in chars)
        source = rf"(?<![A-Za-z0-9]){body}(?![A-Za-z0-9])"
    else:
        source = rf"(?<![A-Za-z0-9]){re.escape(word.strip())}(?![A-Za-z0-9])"
    try:
        pattern = re.compile(source, re.IGNORECASE)
    except re.error:
        pattern = None
    _word_pattern_cache[word] = pattern
    return pattern


def _host(url: str) -> str:
    """Hostname of a link or an allowlist entry ("youtube.com", "https://youtube.com/x")."""
    from urllib.parse import urlsplit

    url = url.strip().lower()
    if "://" not in url:
        url = "http://" + url
    try:
        return (urlsplit(url).hostname or "").rstrip(".")
    except ValueError:
        return ""


def _host_allowed(host: str, allowed: set[str]) -> bool:
    return bool(host) and any(host == a or host.endswith("." + a) for a in allowed)


class ListenersMixin(BaseSecurityMixin):
    @Cog.listener()
    async def on_audit_log_entry_create(
        self,
        entry: AuditLogEntry,
    ) -> None:
        if not entry.guild:
            return
        try:
            await self.guardian.handle(entry)
        except Exception as exc:
            log.error(
                f"[antinuke] unhandled error in handle() "
                f"guild={entry.guild.id} action={entry.action}: {exc}"
            )

    @Cog.listener()
    async def on_guild_channel_create(
        self,
        channel: discord.abc.GuildChannel,
    ) -> None:
        if not channel.guild:
            return
        await self.guardian.capture_channel_creation(channel)
        asyncio.create_task(
            self.guardian.handle_gateway(
                channel.guild,
                channel,
                AuditLogAction.channel_create,
            )
        )

    @Cog.listener()
    async def on_guild_channel_delete(
        self,
        channel: discord.abc.GuildChannel,
    ) -> None:
        if not channel.guild:
            return
        await self.guardian.capture_channel_snapshot(channel)
        asyncio.create_task(
            self.guardian.handle_gateway(
                channel.guild,
                channel,
                AuditLogAction.channel_delete,
            )
        )

    @Cog.listener()
    async def on_guild_role_create(
        self,
        role: discord.Role,
    ) -> None:
        await self.guardian.capture_role_creation(role)
        asyncio.create_task(
            self.guardian.handle_gateway(
                role.guild,
                role,
                AuditLogAction.role_create,
            )
        )

    @Cog.listener()
    async def on_guild_role_delete(
        self,
        role: discord.Role,
    ) -> None:
        await self.guardian.capture_role_snapshot(role)
        asyncio.create_task(
            self.guardian.handle_gateway(
                role.guild,
                role,
                AuditLogAction.role_delete,
            )
        )

    @Cog.listener()
    async def on_guild_role_update(
        self,
        before: discord.Role,
        after: discord.Role,
    ) -> None:
        if before.position != after.position:
            asyncio.create_task(self.handle_role_position_change(before, after))

        if before.permissions.value == after.permissions.value:
            return
        added = (~before.permissions.value) & after.permissions.value
        if added == 0:
            return
        try:
            intercepted = await self.guardian_password.intercept_role_update(before, after)
        except Exception as exc:
            log.error(
                "[guardian] role_update intercept failed: guild=%s role=%s %s",
                after.guild.id,
                after.id,
                exc,
            )
            intercepted = False
        if intercepted:
            return
        asyncio.create_task(
            self.guardian.handle_gateway(
                after.guild,
                after,
                AuditLogAction.role_update,
            )
        )

    @Cog.listener()
    async def on_member_update(
        self,
        before: discord.Member,
        after: discord.Member,
    ) -> None:
        before_ids = {r.id for r in before.roles}
        after_ids = {r.id for r in after.roles}
        if before_ids == after_ids:
            return
        if not (after_ids - before_ids):
            return
        try:
            await self.guardian_password.intercept_member_role_grant(before, after)
        except Exception as exc:
            log.error(
                "[guardian] member_update intercept failed: guild=%s member=%s %s",
                after.guild.id,
                after.id,
                exc,
            )

    @Cog.listener()
    async def on_member_ban(
        self,
        guild: discord.Guild,
        user: discord.User | discord.Member,
    ) -> None:
        asyncio.create_task(
            self.guardian.handle_gateway(
                guild,
                user,
                AuditLogAction.ban,
            )
        )

    @Cog.listener()
    async def on_member_unban(
        self,
        guild: discord.Guild,
        user: discord.User,
    ) -> None:
        await self.bot.redis.delete(
            f"an:punished:{guild.id}:{user.id}",
            f"an:punish_failed:{guild.id}:{user.id}",
        )

    @Cog.listener()
    async def on_guild_emojis_update(
        self,
        guild: discord.Guild,
        before: tuple[discord.Emoji, ...],
        after: tuple[discord.Emoji, ...],
    ) -> None:
        before_ids = {e.id: e for e in before}
        after_ids = {e.id: e for e in after}
        added = set(after_ids) - set(before_ids)
        removed = set(before_ids) - set(after_ids)
        renamed = any(
            after_ids[eid].name != before_ids[eid].name for eid in set(after_ids) & set(before_ids)
        )
        if added:
            asyncio.create_task(
                self.guardian.handle_gateway_loose(
                    guild,
                    AuditLogAction.emoji_create,
                )
            )
        if removed:
            asyncio.create_task(
                self.guardian.handle_gateway_loose(
                    guild,
                    AuditLogAction.emoji_delete,
                )
            )
        if renamed:
            asyncio.create_task(
                self.guardian.handle_gateway_loose(
                    guild,
                    AuditLogAction.emoji_update,
                )
            )

    @Cog.listener()
    async def on_webhooks_update(
        self,
        channel: discord.abc.GuildChannel,
    ) -> None:
        if not channel.guild:
            return
        asyncio.create_task(
            self.guardian.handle_gateway_loose(
                channel.guild,
                AuditLogAction.webhook_create,
            )
        )

    @Cog.listener()
    async def on_guild_update(
        self,
        before: discord.Guild,
        after: discord.Guild,
    ) -> None:
        changed = (
            before.vanity_url_code != after.vanity_url_code
            or before.name != after.name
            or before.icon != after.icon
            or before.banner != after.banner
            or before.splash != after.splash
            or before.description != after.description
        )
        if not changed:
            return
        asyncio.create_task(
            self.guardian.handle_gateway(
                after,
                after,
                AuditLogAction.guild_update,
            )
        )

    async def _reapply_quarantine(
        self,
        member: discord.Member,
    ) -> None:
        row = await self.bot.db.fetchrow(
            "SELECT 1 FROM public.quarantined_members WHERE guild_id = $1 AND user_id = $2",
            member.guild.id,
            member.id,
        )
        if row:
            cfg = await self.bot.db.fetchrow(
                "SELECT role_id FROM public.quarantine_config WHERE guild_id = $1",
                member.guild.id,
            )
            quarantine_role = member.guild.get_role(cfg["role_id"]) if cfg else None
            if quarantine_role and not quarantine_role.permissions.administrator:
                with suppress(discord.HTTPException):
                    await member.add_roles(
                        quarantine_role, reason="Re-applied quarantine on rejoin"
                    )

        jail_row = await self.bot.db.fetchrow(
            "SELECT 1 FROM mod.jail_roles WHERE guild_id = $1 AND user_id = $2",
            member.guild.id,
            member.id,
        )
        if jail_row:
            jail_cfg = await self.bot.db.fetchrow(
                "SELECT role_id FROM mod.jail_config WHERE guild_id = $1",
                member.guild.id,
            )
            jail_role = member.guild.get_role(jail_cfg["role_id"]) if jail_cfg else None
            if jail_role and not jail_role.permissions.administrator:
                with suppress(discord.HTTPException):
                    await member.add_roles(jail_role, reason="Re-applied jail on rejoin")

    @Cog.listener()
    async def on_member_join(
        self,
        member: discord.Member,
    ) -> None:
        await self.bot.redis.delete(
            f"an:punished:{member.guild.id}:{member.id}",
            f"an:punish_failed:{member.guild.id}:{member.id}",
        )
        if member.bot:
            try:
                await self.guardian.handle_botadd(member)
            except Exception as exc:
                log.error(
                    f"[antinuke] unhandled error in handle_botadd() "
                    f"guild={member.guild.id} member={member.id}: {exc}"
                )
            cfg = await self._ar_get_cfg(member.guild.id)
            if cfg and cfg["enabled"]:
                await self._ar_check_unverified_bot(
                    member, await self._ar_get_join_filter(member.guild.id, "unverified_bot")
                )
            return

        await self._reapply_quarantine(member)

        guild_id = member.guild.id
        cfg = await self._ar_get_cfg(guild_id)
        if not cfg or not cfg["enabled"]:
            return

        mods = await self._ar_get_mods(guild_id)

        async with self._ar_guild_lock(guild_id):
            await self._ar_check_massjoin(member, mods.get("massjoin"))
            await self._ar_check_noavatar(member, mods.get("noavatar"))
            await self._ar_check_age(member, mods.get("age"))
            await self._ar_check_advert_name(
                member, await self._ar_get_join_filter(guild_id, "advert_name")
            )
            await self._ar_check_username_filter(
                member, await self._ar_get_join_filter(guild_id, "username_filter")
            )

    @Cog.listener()
    async def on_message(
        self,
        message: discord.Message,
    ) -> None:
        if not message.guild or message.author.bot:
            return
        if not isinstance(message.author, discord.Member):
            return

        if message.author.id == message.guild.owner_id:
            return

        _eo = await self.bot.db.fetchval(
            "SELECT user_id FROM public.extra_owners WHERE guild_id = $1",
            message.guild.id,
        )
        if _eo and message.author.id == _eo:
            return

        if message.author.guild_permissions.manage_guild:
            return

        state = await self._filter_get_state(message.guild.id)
        if not state.configs:
            return

        member_roles = {r.id for r in message.author.roles}

        cfg = state.configs.get("spam")
        if cfg and cfg.enabled and not self._filter_is_exempt("spam", member_roles, state.exempt):
            key = (message.guild.id, message.author.id)
            now = time.monotonic()
            window = float(cfg.window_seconds or 5)
            dup_window = window * 2.0
            threshold = cfg.threshold
            slow_threshold = max(threshold * 2, _SPAM_SLOW_MIN)

            if now < self._spam_cooldown.get(key, 0.0):
                with suppress(Exception):
                    await message.delete()
                return

            bucket = self._spam_store.get(key, [])
            bucket.append((now, message))
            bucket = [(t, m) for (t, m) in bucket if now - t < dup_window]
            self._spam_store[key] = bucket

            recent = [m for (t, m) in bucket if now - t < window]
            if len(recent) > threshold:
                self._spam_cooldown[key] = now + window
                self._spam_store.pop(key, None)
                await self._filter_act_spam(
                    message,
                    recent,
                    f"Sent {len(recent)} messages in {window:g}s.",
                    state.configs,
                )
                return

            if len(bucket) > slow_threshold:
                self._spam_cooldown[key] = now + window
                self._spam_store.pop(key, None)
                await self._filter_act_spam(
                    message,
                    [m for (_, m) in bucket],
                    f"Sent {len(bucket)} messages in {dup_window:g}s.",
                    state.configs,
                )
                return

            norm = _normalize_dup(message.content)
            if norm:
                dupes = [m for (t, m) in bucket if _normalize_dup(m.content) == norm]
                if len(dupes) > threshold:
                    self._spam_cooldown[key] = now + window
                    self._spam_store.pop(key, None)
                    await self._filter_act_spam(
                        message,
                        dupes,
                        f"Repeated the same message {len(dupes)} times.",
                        state.configs,
                    )
                    return

        cfg = state.configs.get("chatspam")
        if (
            cfg
            and cfg.enabled
            and not self._filter_is_exempt("chatspam", member_roles, state.exempt)
        ):
            key = (message.guild.id, message.author.id)
            now = time.monotonic()
            window = float(cfg.window_seconds or 15)
            threshold = max(cfg.threshold, 4)

            store = getattr(self, "_chatspam_store", None)
            if store is None:
                store = self._chatspam_store = {}

            engaging = bool(message.reference) or any(
                (not u.bot) and u.id != message.author.id for u in message.mentions
            )
            bucket = store.get(key, [])
            bucket.append((now, message, engaging))
            bucket = [b for b in bucket if now - b[0] < window]
            store[key] = bucket

            if len(bucket) >= threshold:
                msgs = [m for (_, m, _) in bucket]
                any_engage = any(e for (_, _, e) in bucket)
                norms = [n for n in (_normalize_dup(m.content) for m in msgs) if n]
                repetition = bool(norms) and len(set(norms)) <= max(1, len(msgs) // 3)
                cross_channel = len({m.channel.id for m in msgs}) >= 3
                gibberish = sum(1 for m in msgs if _is_lowquality(m.content)) >= (threshold // 2)

                if not any_engage and (repetition or cross_channel or gibberish):
                    store.pop(key, None)
                    await self._filter_act_spam(
                        message,
                        msgs,
                        f"Posted {len(msgs)} low-effort messages in {window:g}s without engaging.",
                        state.configs,
                        module="chatspam",
                    )
                    return

        if not message.content and not message.attachments:
            return

        cfg = state.configs.get("invites")
        if (
            cfg
            and cfg.enabled
            and message.content
            and not self._filter_is_exempt("invites", member_roles, state.exempt)
        ):
            if FILTER_INVITE.search(message.content):
                await self._filter_act(
                    message, "invites", "Message contained a Discord invite link.", state.configs
                )
                return

        cfg = state.configs.get("links")
        if (
            cfg
            and cfg.enabled
            and message.content
            and not self._filter_is_exempt("links", member_roles, state.exempt)
        ):
            links_found = FILTER_LINK.findall(message.content)
            if links_found:
                wl = await self.bot.db.fetch(
                    "SELECT url FROM public.filter_link_whitelist WHERE guild_id = $1",
                    message.guild.id,
                )
                # Alfred: compare hostnames; a substring check let "evil.com/?youtube.com" through.
                allowed = {_host(row["url"]) for row in wl} - {""}
                if any(not _host_allowed(_host(link), allowed) for link in links_found):
                    await self._filter_act(
                        message, "links", "Message contained a non-whitelisted link.", state.configs
                    )
                    return

        cfg = state.configs.get("caps")
        if (
            cfg
            and cfg.enabled
            and message.content
            and not self._filter_is_exempt("caps", member_roles, state.exempt)
        ):
            letters = [c for c in message.content if c.isalpha()]
            if len(letters) >= 6:
                pct = sum(1 for c in letters if c.isupper()) * 100 // len(letters)
                if pct >= cfg.threshold:
                    await self._filter_act(
                        message, "caps", f"Message was {pct}% uppercase.", state.configs
                    )
                    return

        cfg = state.configs.get("massmention")
        if (
            cfg
            and cfg.enabled
            and not self._filter_is_exempt("massmention", member_roles, state.exempt)
        ):
            count = len({m.id for m in message.mentions})
            if count >= cfg.threshold:
                await self._filter_act(
                    message, "massmention", f"Mentioned {count} unique users.", state.configs
                )
                return

        cfg = state.configs.get("emoji")
        if (
            cfg
            and cfg.enabled
            and message.content
            and not self._filter_is_exempt("emoji", member_roles, state.exempt)
        ):
            count = len(FILTER_EMOJI.findall(message.content))
            if count >= cfg.threshold:
                await self._filter_act(
                    message, "emoji", f"Message contained {count} emojis.", state.configs
                )
                return

        cfg = state.configs.get("spoilers")
        if (
            cfg
            and cfg.enabled
            and message.content
            and not self._filter_is_exempt("spoilers", member_roles, state.exempt)
        ):
            count = len(FILTER_SPOILER.findall(message.content))
            if count >= cfg.threshold:
                await self._filter_act(
                    message, "spoilers", f"Message contained {count} spoiler blocks.", state.configs
                )
                return

        cfg = state.configs.get("musicfiles")
        if (
            cfg
            and cfg.enabled
            and message.attachments
            and not self._filter_is_exempt("musicfiles", member_roles, state.exempt)
        ):
            for att in message.attachments:
                if "." in att.filename:
                    ext = "." + att.filename.rsplit(".", 1)[-1].lower()
                    if ext in MUSIC_EXT:
                        await self._filter_act(
                            message,
                            "musicfiles",
                            f"Message contained a music file (`{att.filename}`).",
                            state.configs,
                        )
                        return

        cfg = state.configs.get("words")
        if (
            cfg
            and cfg.enabled
            and message.content
            and not self._filter_is_exempt("words", member_roles, state.exempt)
        ):
            word_rows = await self.bot.db.fetch(
                "SELECT word, is_regex FROM public.filter_words WHERE guild_id = $1",
                message.guild.id,
            )
            for row in word_rows:
                if row["is_regex"]:
                    with suppress(re.error):
                        if re.search(row["word"], message.content, re.IGNORECASE):
                            await self._filter_act(
                                message,
                                "words",
                                "Message matched a filtered pattern.",
                                state.configs,
                            )
                            return
                else:
                    pattern = _obfuscation_pattern(row["word"])
                    if pattern and pattern.search(message.content):
                        await self._filter_act(
                            message, "words", "Message contained a filtered word.", state.configs
                        )
                        return
