# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

import asyncio
import json
import time
from contextlib import suppress
from dataclasses import dataclass
from datetime import datetime, timezone, timedelta
from typing import Any, Iterable, Optional, TYPE_CHECKING

import discord
import pyotp
from discord import (
    AuditLogAction,
    Guild,
    Member,
    Permissions,
    Role,
    User,
)
from discord.ext import tasks

from bot.slug.compat import log
from bot.slug.compat import resolve_locale, tr
from bot.slug.guardian_crypto import (
    decrypt_totp,
    hash_password,
    looks_like_recovery_code,
    looks_like_totp,
    random_challenge_id,
    verify_password,
    verify_recovery_code,
)

if TYPE_CHECKING:
    from bot.slug.compat import Slug


_DANGEROUS_PERMS_VALUE: int = Permissions(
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

_ADMIN_ONLY_VALUE: int = Permissions(administrator=True).value

_TRIGGER_ROLE_ADMIN_GRANT = "role_admin_grant"
_TRIGGER_ROLE_DANGEROUS_PERM_GRANT = "role_dangerous_perm_grant"
_TRIGGER_MEMBER_ADMIN_ROLE_GRANT = "member_admin_role_grant"
_TRIGGER_LOCKED_ROLE_GRANT = "locked_role_grant"

_MAX_OPEN_PER_ACTOR = 3
_MAX_OPEN_PER_GUILD = 25
_AUDIT_RETRY_DELAY = 0.5
_AUDIT_RETRY_COUNT = 3


@dataclass
class _ConfirmResult:
    ok: bool
    reason: str
    revert_state: Optional[dict] = None


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _audit_perm_names(value: int) -> list[str]:
    names: list[str] = []
    p = Permissions(value)
    for name, has in p:
        if has:
            names.append(name)
    return names


class GuardianPasswordEngine:
    def __init__(self, bot: "Slug") -> None:
        self.bot = bot
        self._self_revert_role: dict[int, float] = {}
        self._self_revert_member_roles: dict[tuple[int, int], float] = {}
        self._role_lock: dict[int, asyncio.Lock] = {}
        self._member_lock: dict[tuple[int, int], asyncio.Lock] = {}

    def _role_lk(self, role_id: int) -> asyncio.Lock:
        lk = self._role_lock.get(role_id)
        if lk is None:
            lk = asyncio.Lock()
            self._role_lock[role_id] = lk
        return lk

    def _member_lk(self, guild_id: int, user_id: int) -> asyncio.Lock:
        key = (guild_id, user_id)
        lk = self._member_lock.get(key)
        if lk is None:
            lk = asyncio.Lock()
            self._member_lock[key] = lk
        return lk

    def is_self_revert_role(self, role_id: int) -> bool:
        ts = self._self_revert_role.get(role_id)
        if ts is None:
            return False
        if time.monotonic() - ts > 5.0:
            self._self_revert_role.pop(role_id, None)
            return False
        return True

    def is_self_revert_member(self, guild_id: int, user_id: int) -> bool:
        ts = self._self_revert_member_roles.get((guild_id, user_id))
        if ts is None:
            return False
        if time.monotonic() - ts > 5.0:
            self._self_revert_member_roles.pop((guild_id, user_id), None)
            return False
        return True

    async def _audit(
        self,
        guild_id: int,
        event: str,
        *,
        actor_id: Optional[int] = None,
        challenge_id: Optional[str] = None,
        detail: Optional[dict] = None,
    ) -> None:
        with suppress(Exception):
            await self.bot.db.execute(
                "INSERT INTO antinuke.guardian_audit "
                "(guild_id, actor_id, challenge_id, event, detail) "
                "VALUES ($1, $2, $3, $4, $5::jsonb)",
                guild_id,
                actor_id,
                challenge_id,
                event,
                json.dumps(detail or {}),
            )

    async def get_master(self, guild_id: int) -> Optional[dict]:
        row = await self.bot.db.fetchrow(
            "SELECT password_hash, enabled, triggers, challenge_window_seconds, "
            "max_failed_attempts, temp_disabled_until, set_by_user_id, "
            "require_enroll_approval "
            "FROM antinuke.guardian_master WHERE guild_id = $1",
            guild_id,
        )
        return dict(row) if row else None

    async def is_active(self, guild_id: int) -> bool:
        row = await self.get_master(guild_id)
        if not row or not row["enabled"]:
            return False
        td = row.get("temp_disabled_until")
        if td and td > _now_utc():
            return False
        return True

    async def has_trigger(self, guild_id: int, trigger: str) -> bool:
        row = await self.get_master(guild_id)
        if not row:
            return False
        return trigger in (row["triggers"] or [])

    async def is_trusted(self, guild_id: int, user_id: int) -> bool:
        row = await self.bot.db.fetchval(
            "SELECT 1 FROM antinuke.guardian_trusted WHERE guild_id = $1 AND user_id = $2",
            guild_id,
            user_id,
        )
        return bool(row)

    async def is_role_locked(self, guild_id: int, role_id: int) -> bool:
        row = await self.bot.db.fetchval(
            "SELECT 1 FROM antinuke.guardian_locked_role WHERE guild_id = $1 AND role_id = $2",
            guild_id,
            role_id,
        )
        return bool(row)

    async def get_user_record(self, guild_id: int, user_id: int) -> Optional[dict]:
        row = await self.bot.db.fetchrow(
            "SELECT password_hash, totp_ciphertext, totp_nonce, totp_verified, "
            "recovery_codes_hashed, approved, approved_at, approved_by "
            "FROM antinuke.guardian_user WHERE guild_id = $1 AND user_id = $2",
            guild_id,
            user_id,
        )
        return dict(row) if row else None

    async def _open_count_for(self, guild_id: int, actor_id: Optional[int] = None) -> int:
        if actor_id is None:
            return (
                await self.bot.db.fetchval(
                    "SELECT COUNT(*) FROM antinuke.guardian_pending "
                    "WHERE guild_id = $1 AND NOT resolved AND expires_at > NOW()",
                    guild_id,
                )
                or 0
            )
        return (
            await self.bot.db.fetchval(
                "SELECT COUNT(*) FROM antinuke.guardian_pending "
                "WHERE guild_id = $1 AND actor_id = $2 AND NOT resolved AND expires_at > NOW()",
                guild_id,
                actor_id,
            )
            or 0
        )

    async def _resolve_actor(
        self,
        guild: Guild,
        action: AuditLogAction,
        target_id: int,
    ) -> Optional[Member]:
        if not guild.me.guild_permissions.view_audit_log:
            return None
        cutoff = discord.utils.utcnow() - timedelta(seconds=15)
        for attempt in range(_AUDIT_RETRY_COUNT):
            try:
                async for entry in guild.audit_logs(limit=8, action=action):
                    if entry.created_at < cutoff:
                        break
                    target = entry.target
                    if target is None:
                        continue
                    target_obj_id = getattr(target, "id", None) or target_id
                    if target_obj_id != target_id:
                        continue
                    user = entry.user
                    if user is None:
                        return None
                    member = guild.get_member(user.id)
                    if member is None:
                        with suppress(discord.HTTPException):
                            member = await guild.fetch_member(user.id)
                    return member
            except discord.Forbidden:
                return None
            except discord.HTTPException:
                pass
            await asyncio.sleep(_AUDIT_RETRY_DELAY)
        return None

    async def intercept_role_update(
        self,
        before: Role,
        after: Role,
    ) -> bool:
        if before.permissions.value == after.permissions.value:
            return False
        guild = after.guild
        if guild is None:
            return False
        if self.is_self_revert_role(after.id):
            return True
        if not await self.is_active(guild.id):
            return False

        added = (~before.permissions.value) & after.permissions.value
        if added == 0:
            return False
        is_admin_grant = bool(added & _ADMIN_ONLY_VALUE)
        is_dangerous_grant = bool(added & _DANGEROUS_PERMS_VALUE)
        if not is_dangerous_grant:
            return False

        triggers = (await self.get_master(guild.id))["triggers"] or []
        if is_admin_grant and _TRIGGER_ROLE_ADMIN_GRANT not in triggers:
            is_admin_grant = False
        if (
            is_dangerous_grant
            and _TRIGGER_ROLE_DANGEROUS_PERM_GRANT not in triggers
            and not is_admin_grant
        ):
            return False

        async with self._role_lk(after.id):
            actor = await self._resolve_actor(
                guild,
                AuditLogAction.role_update,
                after.id,
            )
            if actor is None:
                await self._audit(
                    guild.id,
                    "actor_unknown_role_update",
                    detail={"role_id": after.id, "added": added},
                )
                await self._safe_revert_role(after, before.permissions)
                return True

            if actor.bot and (
                actor.id == self.bot.user.id or await self.is_trusted(guild.id, actor.id)
            ):
                return False

            if not await self._can_revert_role(guild, after):
                await self._audit(
                    guild.id,
                    "revert_impossible_role",
                    actor_id=actor.id,
                    detail={"role_id": after.id, "reason": "bot_role_below_target"},
                )
                return False

            if await self._open_count_for(guild.id, actor.id) >= _MAX_OPEN_PER_ACTOR:
                await self._safe_revert_role(after, before.permissions)
                await self._audit(
                    guild.id,
                    "challenge_capped_actor",
                    actor_id=actor.id,
                    detail={"role_id": after.id},
                )
                await self._dm_capped(actor, "actor")
                return True
            if await self._open_count_for(guild.id) >= _MAX_OPEN_PER_GUILD:
                await self._safe_revert_role(after, before.permissions)
                await self._audit(
                    guild.id,
                    "challenge_capped_guild",
                    actor_id=actor.id,
                    detail={"role_id": after.id},
                )
                return True

            revert_state = {
                "kind": "role_perm_grant",
                "role_id": after.id,
                "before_perms": before.permissions.value,
                "after_perms": after.permissions.value,
                "added": added,
            }

            await self._safe_revert_role(after, before.permissions)
            challenge_id = await self._insert_pending(
                guild_id=guild.id,
                actor_id=actor.id,
                action_type=(
                    _TRIGGER_ROLE_ADMIN_GRANT
                    if is_admin_grant
                    else _TRIGGER_ROLE_DANGEROUS_PERM_GRANT
                ),
                target_id=after.id,
                revert_state=revert_state,
            )
            actor_locale = await resolve_locale(self.bot, user_id=actor.id, guild_id=guild.id)
            await self._dm_challenge(
                actor=actor,
                guild=guild,
                challenge_id=challenge_id,
                summary=await tr(
                    "cogs.security.guardian_pw.summary.role_perm_grant",
                    locale=actor_locale,
                    perms=", ".join(_audit_perm_names(added)),
                    role_name=after.name,
                    role_mention=after.mention,
                ),
            )
            return True

    async def intercept_member_role_grant(
        self,
        before: Member,
        after: Member,
    ) -> bool:
        guild = after.guild
        if guild is None:
            return False
        if self.is_self_revert_member(guild.id, after.id):
            return True
        if not await self.is_active(guild.id):
            return False

        before_ids = {r.id for r in before.roles}
        after_ids = {r.id for r in after.roles}
        added = after_ids - before_ids
        if not added:
            return False

        master = await self.get_master(guild.id)
        triggers = master["triggers"] if master else []

        admin_grants: list[Role] = []
        locked_grants: list[Role] = []
        for role_id in added:
            role = guild.get_role(role_id)
            if role is None:
                continue
            if (
                role.permissions.value & _ADMIN_ONLY_VALUE
                and _TRIGGER_MEMBER_ADMIN_ROLE_GRANT in triggers
            ):
                admin_grants.append(role)
                continue
            if (
                await self.is_role_locked(guild.id, role_id)
                and _TRIGGER_LOCKED_ROLE_GRANT in triggers
            ):
                locked_grants.append(role)

        if not admin_grants and not locked_grants:
            return False

        async with self._member_lk(guild.id, after.id):
            actor = await self._resolve_actor(
                guild,
                AuditLogAction.member_role_update,
                after.id,
            )
            if actor is None:
                await self._audit(
                    guild.id,
                    "actor_unknown_member_role_update",
                    detail={"target_id": after.id, "added_role_ids": list(added)},
                )
                await self._safe_revert_member_roles(
                    after,
                    [r.id for r in admin_grants] + [r.id for r in locked_grants],
                )
                return True

            if actor.bot and (
                actor.id == self.bot.user.id or await self.is_trusted(guild.id, actor.id)
            ):
                return False

            await self._safe_revert_member_roles(
                after,
                [r.id for r in admin_grants] + [r.id for r in locked_grants],
            )

            roles_struck = [r.id for r in admin_grants + locked_grants]
            if not roles_struck:
                return True

            if await self._open_count_for(guild.id, actor.id) >= _MAX_OPEN_PER_ACTOR:
                await self._audit(
                    guild.id,
                    "challenge_capped_actor",
                    actor_id=actor.id,
                    detail={"target_id": after.id},
                )
                await self._dm_capped(actor, "actor")
                return True
            if await self._open_count_for(guild.id) >= _MAX_OPEN_PER_GUILD:
                return True

            action_type = (
                _TRIGGER_MEMBER_ADMIN_ROLE_GRANT if admin_grants else _TRIGGER_LOCKED_ROLE_GRANT
            )
            revert_state = {
                "kind": "member_role_grant",
                "target_user_id": after.id,
                "added_role_ids": [r.id for r in admin_grants] + [r.id for r in locked_grants],
            }
            challenge_id = await self._insert_pending(
                guild_id=guild.id,
                actor_id=actor.id,
                action_type=action_type,
                target_id=after.id,
                revert_state=revert_state,
            )
            role_mentions = ", ".join(
                f"**{r.name}** ({r.mention})" for r in admin_grants + locked_grants
            )
            actor_locale = await resolve_locale(self.bot, user_id=actor.id, guild_id=guild.id)
            await self._dm_challenge(
                actor=actor,
                guild=guild,
                challenge_id=challenge_id,
                summary=await tr(
                    "cogs.security.guardian_pw.summary.member_role_grant",
                    locale=actor_locale,
                    role_mentions=role_mentions,
                    target_mention=after.mention,
                ),
            )
            return True

    async def _can_revert_role(self, guild: Guild, role: Role) -> bool:
        me = guild.me
        if me is None:
            return False
        if not me.guild_permissions.manage_roles:
            return False
        if me.top_role <= role:
            return False
        return True

    async def _safe_revert_role(self, role: Role, prev_perms: Permissions) -> None:
        self._self_revert_role[role.id] = time.monotonic()
        try:
            guild_locale = await resolve_locale(self.bot, guild_id=role.guild.id)
            await role.edit(
                permissions=prev_perms,
                reason=await tr(
                    "cogs.security.guardian_pw.audit_reason.revert_role_perm_grant",
                    locale=guild_locale,
                ),
            )
        except discord.HTTPException as exc:
            log.warning("[guardian] role revert failed: role=%s %s", role.id, exc)

    async def _safe_revert_member_roles(
        self,
        member: Member,
        role_ids: Iterable[int],
    ) -> None:
        guild = member.guild
        roles_to_remove = [r for rid in role_ids if (r := guild.get_role(rid)) is not None]
        if not roles_to_remove:
            return
        self._self_revert_member_roles[(guild.id, member.id)] = time.monotonic()
        try:
            guild_locale = await resolve_locale(self.bot, guild_id=guild.id)
            await member.remove_roles(
                *roles_to_remove,
                reason=await tr(
                    "cogs.security.guardian_pw.audit_reason.revert_member_role_grant",
                    locale=guild_locale,
                ),
                atomic=True,
            )
        except discord.HTTPException as exc:
            log.warning(
                "[guardian] member role revert failed: guild=%s member=%s %s",
                guild.id,
                member.id,
                exc,
            )

    async def _insert_pending(
        self,
        *,
        guild_id: int,
        actor_id: int,
        action_type: str,
        target_id: Optional[int],
        revert_state: dict,
    ) -> str:
        master = await self.get_master(guild_id)
        window = (master or {}).get("challenge_window_seconds") or 60
        expires_at = _now_utc() + timedelta(seconds=window)
        for _ in range(5):
            challenge_id = random_challenge_id()
            try:
                await self.bot.db.execute(
                    "INSERT INTO antinuke.guardian_pending "
                    "(challenge_id, guild_id, actor_id, action_type, target_id, "
                    " revert_state, expires_at) "
                    "VALUES ($1, $2, $3, $4, $5, $6::jsonb, $7)",
                    challenge_id,
                    guild_id,
                    actor_id,
                    action_type,
                    target_id,
                    json.dumps(revert_state),
                    expires_at,
                )
                await self._audit(
                    guild_id,
                    "challenge_opened",
                    actor_id=actor_id,
                    challenge_id=challenge_id,
                    detail={
                        "action_type": action_type,
                        "target_id": target_id,
                        "expires_at": expires_at.isoformat(),
                    },
                )
                return challenge_id
            except Exception as exc:
                if "unique" in str(exc).lower() or "duplicate" in str(exc).lower():
                    continue
                raise
        raise RuntimeError("failed to allocate unique challenge id after 5 tries")

    async def _dm_challenge(
        self,
        *,
        actor: Member,
        guild: Guild,
        challenge_id: str,
        summary: str,
    ) -> None:
        master = await self.get_master(guild.id)
        window = (master or {}).get("challenge_window_seconds") or 60
        locale = await resolve_locale(self.bot, user_id=actor.id, guild_id=guild.id)
        description_body = await tr(
            "cogs.security.guardian_pw.challenge_description",
            locale=locale,
            window=window,
            challenge_id=challenge_id,
        )
        embed = discord.Embed(
            title=await tr(
                "cogs.security.guardian_pw.challenge_title",
                locale=locale,
            ),
            description=f"{summary}\n\n{description_body}",
            color=discord.Color.red(),
        )
        embed.set_footer(
            text=await tr(
                "cogs.security.guardian_pw.challenge_footer",
                locale=locale,
                guild_name=guild.name,
                challenge_id=challenge_id,
            )
        )
        try:
            await actor.send(embed=embed)
        except discord.HTTPException:
            await self._audit(
                guild.id,
                "dm_failed",
                actor_id=actor.id,
                challenge_id=challenge_id,
                detail={"reason": "dms_disabled_or_blocked"},
            )

    async def _dm_capped(self, actor: Member, scope: str) -> None:
        with suppress(discord.HTTPException):
            locale = await resolve_locale(self.bot, user_id=actor.id, guild_id=actor.guild.id)
            await actor.send(
                await tr(
                    "cogs.security.guardian_pw.dm_capped",
                    locale=locale,
                    scope=scope,
                    guild_name=actor.guild.name,
                )
            )

    async def confirm(
        self,
        *,
        challenge_id: str,
        actor: User | Member,
        credential: str,
    ) -> _ConfirmResult:
        challenge_id = challenge_id.strip().lower()
        row = await self.bot.db.fetchrow(
            "SELECT challenge_id, guild_id, actor_id, action_type, target_id, "
            "       revert_state, expires_at, resolved, failed_attempts, created_at "
            "FROM antinuke.guardian_pending WHERE challenge_id = $1",
            challenge_id,
        )
        locale = await resolve_locale(
            self.bot,
            user_id=actor.id,
            guild_id=row["guild_id"] if row is not None else None,
        )
        if row is None:
            return _ConfirmResult(
                False, await tr("cogs.security.guardian_pw.confirm.not_found", locale=locale)
            )
        if row["resolved"]:
            return _ConfirmResult(
                False, await tr("cogs.security.guardian_pw.confirm.already_resolved", locale=locale)
            )
        if row["expires_at"] < _now_utc():
            await self._mark_resolved(challenge_id, "timed_out")
            return _ConfirmResult(
                False, await tr("cogs.security.guardian_pw.confirm.expired", locale=locale)
            )
        if row["actor_id"] != actor.id:
            await self._audit(
                row["guild_id"],
                "confirm_wrong_actor",
                actor_id=actor.id,
                challenge_id=challenge_id,
                detail={"expected_actor_id": row["actor_id"]},
            )
            return _ConfirmResult(
                False, await tr("cogs.security.guardian_pw.confirm.not_for_you", locale=locale)
            )

        master = await self.get_master(row["guild_id"])
        max_fail = (master or {}).get("max_failed_attempts") or 3

        is_master_pw = bool(
            master
            and master["password_hash"]
            and verify_password(credential.strip(), master["password_hash"])
        )

        if not is_master_pw:
            eligibility = await self.bot.db.fetchrow(
                "SELECT enrolled_at, approved, approved_at FROM antinuke.guardian_user "
                "WHERE guild_id = $1 AND user_id = $2",
                row["guild_id"],
                actor.id,
            )
            if eligibility is None or eligibility["enrolled_at"] >= row["created_at"]:
                await self._audit(
                    row["guild_id"],
                    "confirm_credential_not_eligible",
                    actor_id=actor.id,
                    challenge_id=challenge_id,
                    detail={
                        "enrolled_at": (
                            eligibility["enrolled_at"].isoformat() if eligibility else None
                        ),
                        "challenge_created_at": row["created_at"].isoformat(),
                    },
                )
                return _ConfirmResult(
                    False,
                    await tr(
                        "cogs.security.guardian_pw.confirm.credential_not_eligible", locale=locale
                    ),
                )
            if not eligibility["approved"] or (
                eligibility["approved_at"] is not None
                and eligibility["approved_at"] >= row["created_at"]
            ):
                await self._audit(
                    row["guild_id"],
                    "confirm_credential_not_approved",
                    actor_id=actor.id,
                    challenge_id=challenge_id,
                    detail={
                        "approved": eligibility["approved"],
                        "approved_at": (
                            eligibility["approved_at"].isoformat()
                            if eligibility["approved_at"]
                            else None
                        ),
                        "challenge_created_at": row["created_at"].isoformat(),
                    },
                )
                return _ConfirmResult(
                    False,
                    await tr(
                        "cogs.security.guardian_pw.confirm.enrollment_not_approved", locale=locale
                    ),
                )

        ok = is_master_pw or await self._verify_credential(row["guild_id"], actor.id, credential)

        if not ok:
            new_fail = row["failed_attempts"] + 1
            if new_fail >= max_fail:
                await self._mark_resolved(challenge_id, "wrong_credential")
                await self._audit(
                    row["guild_id"],
                    "confirm_failed_locked",
                    actor_id=actor.id,
                    challenge_id=challenge_id,
                    detail={"failed_attempts": new_fail},
                )
                return _ConfirmResult(
                    False,
                    await tr("cogs.security.guardian_pw.confirm.too_many_failed", locale=locale),
                )
            await self.bot.db.execute(
                "UPDATE antinuke.guardian_pending SET failed_attempts = $2 WHERE challenge_id = $1",
                challenge_id,
                new_fail,
            )
            await self._audit(
                row["guild_id"],
                "confirm_failed",
                actor_id=actor.id,
                challenge_id=challenge_id,
                detail={"failed_attempts": new_fail},
            )
            return _ConfirmResult(
                False,
                await tr(
                    "cogs.security.guardian_pw.confirm.wrong_credential",
                    locale=locale,
                    attempt=new_fail,
                    max_attempts=max_fail,
                ),
            )

        await self._mark_resolved(challenge_id, "confirmed")
        revert_state = row["revert_state"]
        if isinstance(revert_state, str):
            revert_state = json.loads(revert_state)
        await self._audit(
            row["guild_id"],
            "confirm_ok",
            actor_id=actor.id,
            challenge_id=challenge_id,
        )
        await self.bot.db.execute(
            "UPDATE antinuke.guardian_user SET last_confirm_at = NOW() "
            "WHERE guild_id = $1 AND user_id = $2",
            row["guild_id"],
            actor.id,
        )
        await self._reapply(row["guild_id"], revert_state)
        return _ConfirmResult(
            True,
            await tr("cogs.security.guardian_pw.confirm.reapplied", locale=locale),
            revert_state,
        )

    async def _verify_credential(self, guild_id: int, user_id: int, credential: str) -> bool:
        credential = credential.strip()
        record = await self.get_user_record(guild_id, user_id)

        if (
            record
            and looks_like_totp(credential)
            and record["totp_verified"]
            and record["totp_ciphertext"]
        ):
            try:
                secret = decrypt_totp(record["totp_ciphertext"], record["totp_nonce"])
            except Exception:
                secret = None
            if secret:
                if pyotp.TOTP(secret).verify(credential, valid_window=1):
                    return True

        if record and looks_like_recovery_code(credential):
            ok, remaining = verify_recovery_code(
                credential, list(record["recovery_codes_hashed"] or [])
            )
            if ok:
                await self.bot.db.execute(
                    "UPDATE antinuke.guardian_user SET recovery_codes_hashed = $3 "
                    "WHERE guild_id = $1 AND user_id = $2",
                    guild_id,
                    user_id,
                    remaining,
                )
                return True

        if record and record["password_hash"]:
            if verify_password(credential, record["password_hash"]):
                return True

        master = await self.get_master(guild_id)
        if master and master["password_hash"]:
            if verify_password(credential, master["password_hash"]):
                return True

        return False

    async def _mark_resolved(self, challenge_id: str, resolution: str) -> None:
        await self.bot.db.execute(
            "UPDATE antinuke.guardian_pending "
            "SET resolved = TRUE, resolution = $2 "
            "WHERE challenge_id = $1 AND NOT resolved",
            challenge_id,
            resolution,
        )

    async def _reapply(self, guild_id: int, revert_state: dict) -> None:
        log.info(
            "[guardian] _reapply guild=%s kind=%s state=%s",
            guild_id,
            revert_state.get("kind"),
            revert_state,
        )
        guild = self.bot.get_guild(guild_id)
        if guild is None:
            try:
                guild = await self.bot.fetch_guild(guild_id)
            except discord.HTTPException as exc:
                log.warning("[guardian] _reapply fetch_guild failed: guild=%s %s", guild_id, exc)
                return
        kind = revert_state.get("kind")
        if kind == "role_perm_grant":
            role = guild.get_role(int(revert_state["role_id"]))
            if role is None:
                log.warning(
                    "[guardian] _reapply role not in cache: role=%s", revert_state["role_id"]
                )
                return
            self._self_revert_role[role.id] = time.monotonic()
            try:
                guild_locale = await resolve_locale(self.bot, guild_id=guild.id)
                await role.edit(
                    permissions=Permissions(int(revert_state["after_perms"])),
                    reason=await tr(
                        "cogs.security.guardian_pw.audit_reason.reapply_confirmed",
                        locale=guild_locale,
                    ),
                )
            except discord.HTTPException as exc:
                log.warning(
                    "[guardian] _reapply role_perm_grant failed: role=%s %s",
                    revert_state["role_id"],
                    exc,
                )
        elif kind == "member_role_grant":
            target_id = int(revert_state["target_user_id"])
            member = guild.get_member(target_id)
            if member is None:
                try:
                    member = await guild.fetch_member(target_id)
                except discord.HTTPException as exc:
                    log.warning(
                        "[guardian] _reapply fetch_member failed: guild=%s target=%s %s",
                        guild_id,
                        target_id,
                        exc,
                    )
                    return
            if member is None:
                log.warning(
                    "[guardian] _reapply member still None after fetch: guild=%s target=%s",
                    guild_id,
                    target_id,
                )
                return
            roles = [
                r
                for rid in revert_state.get("added_role_ids", [])
                if (r := guild.get_role(int(rid))) is not None
            ]
            if not roles:
                log.warning(
                    "[guardian] _reapply member_role_grant: no roles resolved from %s",
                    revert_state.get("added_role_ids"),
                )
                return
            self._self_revert_member_roles[(guild.id, member.id)] = time.monotonic()
            try:
                guild_locale = await resolve_locale(self.bot, guild_id=guild.id)
                await member.add_roles(
                    *roles,
                    reason=await tr(
                        "cogs.security.guardian_pw.audit_reason.reapply_confirmed",
                        locale=guild_locale,
                    ),
                    atomic=True,
                )
            except discord.HTTPException as exc:
                log.warning(
                    "[guardian] _reapply add_roles failed: guild=%s member=%s roles=%s %s",
                    guild_id,
                    target_id,
                    [r.id for r in roles],
                    exc,
                )

    async def sweep_expired(self) -> None:
        rows = await self.bot.db.fetch(
            "SELECT challenge_id, guild_id, actor_id FROM antinuke.guardian_pending "
            "WHERE NOT resolved AND expires_at < NOW() LIMIT 50"
        )
        for row in rows:
            await self._mark_resolved(row["challenge_id"], "timed_out")
            await self._audit(
                row["guild_id"],
                "challenge_timeout",
                actor_id=row["actor_id"],
                challenge_id=row["challenge_id"],
            )

    async def precheck_master_set(self, guild: Guild, invoker: Member) -> Optional[str]:
        if guild.owner_id != invoker.id:
            locale = await resolve_locale(self.bot, user_id=invoker.id, guild_id=guild.id)
            return await tr(
                "cogs.security.guardian_pw.owner_only_master",
                locale=locale,
            )
        return None

    async def can_set_master(self, guild_id: int) -> bool:
        existing = await self.get_master(guild_id)
        return existing is None

    async def install_master(
        self,
        *,
        guild_id: int,
        invoker_id: int,
        password_plain: str,
    ) -> None:
        await self.bot.db.execute(
            "INSERT INTO antinuke.guardian_master (guild_id, password_hash, set_by_user_id) "
            "VALUES ($1, $2, $3) "
            "ON CONFLICT (guild_id) DO UPDATE "
            "SET password_hash = EXCLUDED.password_hash, "
            "    set_by_user_id = EXCLUDED.set_by_user_id, "
            "    set_at = NOW()",
            guild_id,
            hash_password(password_plain),
            invoker_id,
        )
        await self._audit(guild_id, "master_set", actor_id=invoker_id)


__all__ = (
    "GuardianPasswordEngine",
    "_TRIGGER_ROLE_ADMIN_GRANT",
    "_TRIGGER_ROLE_DANGEROUS_PERM_GRANT",
    "_TRIGGER_MEMBER_ADMIN_ROLE_GRANT",
    "_TRIGGER_LOCKED_ROLE_GRANT",
)
