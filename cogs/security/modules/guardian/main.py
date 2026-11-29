# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

import io
from contextlib import suppress
from datetime import datetime, timedelta, timezone
from typing import Optional

import pyotp
import segno

from cogs.security.modules._header import *
from cogs.security.modules._base import BaseSecurityMixin
from bot.slug.guardian_crypto import (
    encrypt_totp,
    hash_password,
    hash_recovery_code,
    looks_like_recovery_code,
    looks_like_totp,
    random_recovery_codes,
    random_totp_secret_b32,
    verify_password,
)


_TRIGGER_NAMES = {
    "role_admin_grant",
    "role_dangerous_perm_grant",
    "member_admin_role_grant",
    "locked_role_grant",
}


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


async def _delete_invoking(ctx) -> None:
    if ctx.guild and ctx.message:
        with suppress(HTTPException):
            await ctx.message.delete()


def _is_dm(ctx) -> bool:
    return ctx.guild is None


class GuardianMixin(BaseSecurityMixin):
    """Guardian Password — 2FA confirmation layer for dangerous role / permission changes."""

    @group(
        name="guardian",
        aliases=["gd"],
        description="Guardian password — 2FA layer for dangerous role/permission changes.",
        invoke_without_command=True,
    )
    async def guardian_root(
        self,
        ctx: Context,
    ) -> None:
        await ctx.send_help(ctx.command)

    @guardian_root.command(
        name="reset",
        description="Show how to recover access if you lost the master password.",
    )
    async def guardian_reset(self, ctx: Context) -> None:
        embed = Embed(
            title=await ctx.tr("cogs.security.guardian.reset.title"),
            description=await ctx.tr("cogs.security.guardian.reset.description", prefix=ctx.prefix),
            color=COLORS.NEUTRAL,
        )
        await ctx.send(embed=embed)

    @guardian_root.command(
        name="confirm",
        description="Confirm a guardian challenge (DM only).",
        brief="abc12345 mySecret",
        extras={"dm_allowed": True},
    )
    @cooldown(5, 60.0, BucketType.user)
    async def guardian_confirm(
        self,
        ctx: Context,
        challenge_id: str,
        *,
        credential: str,
    ) -> None:
        if not _is_dm(ctx):
            with suppress(HTTPException):
                await ctx.message.delete()
            return await ctx.warn(await ctx.tr("cogs.security.guardian.confirm.must_be_dm"))
        result = await self.guardian_password.confirm(
            challenge_id=challenge_id.strip(),
            actor=ctx.author,
            credential=credential,
        )
        if result.ok:
            return await ctx.approve(result.reason)
        return await ctx.warn(result.reason)

    @guardian_root.group(
        name="master",
        description="Manage the guild master password (server owner only).",
        invoke_without_command=True,
    )
    async def guardian_master(self, ctx: Context) -> None:
        await ctx.send_help(ctx.command)

    @guardian_master.command(
        name="set",
        description="First-time master password set. Owner only.",
        brief="aPasswordOnlyIKnow",
    )
    async def guardian_master_set(
        self,
        ctx: Context,
        *,
        password: str,
    ) -> None:
        if not ctx.guild:
            return await ctx.warn(await ctx.tr("cogs.security.guardian.error.guild_only"))
        await _delete_invoking(ctx)
        if ctx.guild.owner_id != ctx.author.id:
            return await ctx.warn(await ctx.tr("cogs.security.guardian.master.owner_only"))
        if not await self.guardian_password.can_set_master(ctx.guild.id):
            return await ctx.warn(
                await ctx.tr("cogs.security.guardian.master.already_exists", prefix=ctx.prefix)
            )
        if len(password) < 8:
            return await ctx.warn(await ctx.tr("cogs.security.guardian.master.too_short"))
        await self.guardian_password.install_master(
            guild_id=ctx.guild.id,
            invoker_id=ctx.author.id,
            password_plain=password,
        )
        with suppress(HTTPException):
            await ctx.author.send(
                await ctx.tr("cogs.security.guardian.master.set_dm", guild=ctx.guild.name)
            )
        await ctx.approve(await ctx.tr("cogs.security.guardian.master.set_confirm"))

    @guardian_master.command(
        name="change",
        description="Rotate master password using the current one.",
        brief="oldpw newpw",
    )
    async def guardian_master_change(
        self,
        ctx: Context,
        old_password: str,
        *,
        new_password: str,
    ) -> None:
        if not ctx.guild:
            return await ctx.warn(await ctx.tr("cogs.security.guardian.error.guild_only"))
        await _delete_invoking(ctx)
        master = await self.guardian_password.get_master(ctx.guild.id)
        if master is None:
            return await ctx.warn(
                await ctx.tr("cogs.security.guardian.master.not_set", prefix=ctx.prefix)
            )
        if ctx.guild.owner_id != ctx.author.id and not verify_password(
            old_password, master["password_hash"]
        ):
            return await ctx.warn(await ctx.tr("cogs.security.guardian.master.wrong_password"))
        if ctx.guild.owner_id == ctx.author.id and not verify_password(
            old_password, master["password_hash"]
        ):
            return await ctx.warn(
                await ctx.tr("cogs.security.guardian.master.wrong_password_owner")
            )
        if len(new_password) < 8:
            return await ctx.warn(await ctx.tr("cogs.security.guardian.master.new_too_short"))
        await self.guardian_password.install_master(
            guild_id=ctx.guild.id,
            invoker_id=ctx.author.id,
            password_plain=new_password,
        )
        await ctx.approve(await ctx.tr("cogs.security.guardian.master.changed_confirm"))
        with suppress(HTTPException):
            await ctx.author.send(
                await ctx.tr("cogs.security.guardian.master.changed_dm", guild=ctx.guild.name)
            )

    @guardian_master.command(
        name="enable",
        description="Enable guardian after disabling. Requires master password.",
        brief="myMaster",
    )
    async def guardian_master_enable(self, ctx: Context, *, password: str) -> None:
        if not ctx.guild:
            return await ctx.warn(await ctx.tr("cogs.security.guardian.error.guild_only"))
        await _delete_invoking(ctx)
        master = await self.guardian_password.get_master(ctx.guild.id)
        if master is None:
            return await ctx.warn(await ctx.tr("cogs.security.guardian.master.none_set"))
        if not verify_password(password, master["password_hash"]):
            return await ctx.warn(await ctx.tr("cogs.security.guardian.master.wrong"))
        await self.bot.db.execute(
            "UPDATE antinuke.guardian_master SET enabled = TRUE, temp_disabled_until = NULL "
            "WHERE guild_id = $1",
            ctx.guild.id,
        )
        await ctx.approve(await ctx.tr("cogs.security.guardian.master.enabled"))

    @guardian_master.command(
        name="disable",
        description="Disable guardian. Requires master password.",
        brief="myMaster",
    )
    async def guardian_master_disable(self, ctx: Context, *, password: str) -> None:
        if not ctx.guild:
            return await ctx.warn(await ctx.tr("cogs.security.guardian.error.guild_only"))
        await _delete_invoking(ctx)
        master = await self.guardian_password.get_master(ctx.guild.id)
        if master is None:
            return await ctx.warn(await ctx.tr("cogs.security.guardian.master.none_set"))
        if not verify_password(password, master["password_hash"]):
            return await ctx.warn(await ctx.tr("cogs.security.guardian.master.wrong"))
        await self.bot.db.execute(
            "UPDATE antinuke.guardian_master SET enabled = FALSE WHERE guild_id = $1",
            ctx.guild.id,
        )
        await ctx.approve(await ctx.tr("cogs.security.guardian.master.disabled"))

    @guardian_master.command(
        name="status",
        description="Show guardian configuration for this guild.",
    )
    @fakePerms("manage_guild")
    async def guardian_master_status(self, ctx: Context) -> None:
        if not ctx.guild:
            return await ctx.warn(await ctx.tr("cogs.security.guardian.error.guild_only"))
        master = await self.guardian_password.get_master(ctx.guild.id)
        if master is None:
            return await ctx.neutral(await ctx.tr("cogs.security.guardian.status.not_configured"))
        enrolled = (
            await self.bot.db.fetchval(
                "SELECT COUNT(*) FROM antinuke.guardian_user WHERE guild_id = $1",
                ctx.guild.id,
            )
            or 0
        )
        locked = (
            await self.bot.db.fetchval(
                "SELECT COUNT(*) FROM antinuke.guardian_locked_role WHERE guild_id = $1",
                ctx.guild.id,
            )
            or 0
        )
        trusted = (
            await self.bot.db.fetchval(
                "SELECT COUNT(*) FROM antinuke.guardian_trusted WHERE guild_id = $1",
                ctx.guild.id,
            )
            or 0
        )
        td = master.get("temp_disabled_until")
        if td and td > _now_utc():
            td_text = await ctx.tr(
                "cogs.security.guardian.master.status.temp_disabled",
                timestamp=int(td.timestamp()),
            )
        elif master["enabled"]:
            td_text = await ctx.tr("cogs.security.guardian.master.status.enabled_state")
        else:
            td_text = await ctx.tr("cogs.security.guardian.master.status.disabled_state")
        pending = (
            await self.bot.db.fetchval(
                "SELECT COUNT(*) FROM antinuke.guardian_user "
                "WHERE guild_id = $1 AND approved = FALSE",
                ctx.guild.id,
            )
            or 0
        )
        if master.get("require_enroll_approval"):
            approval_text = await ctx.tr("cogs.security.guardian.master.status.approval_required")
        else:
            approval_text = await ctx.tr("cogs.security.guardian.master.status.approval_self_serve")
        triggers_text = ", ".join(f"`{t}`" for t in (master["triggers"] or []))
        embed = Embed(
            title=await ctx.tr("cogs.security.guardian.master.status.title"),
            color=COLORS.NEUTRAL,
            description=await ctx.tr(
                "cogs.security.guardian.master.status.description",
                status=td_text,
                enrolled=enrolled,
                pending=pending,
                locked=locked,
                trusted=trusted,
                approval_text=approval_text,
                triggers=triggers_text,
                window=master["challenge_window_seconds"],
                max_attempts=master["max_failed_attempts"],
            ),
        )
        await ctx.send(embed=embed)

    @guardian_master.command(
        name="require-approval",
        description="Toggle whether new enrollments need owner approval. Requires master password.",
        brief="on myMaster",
        aliases=["approval", "require_approval"],
    )
    async def guardian_master_require_approval(
        self,
        ctx: Context,
        mode: Literal["on", "off"],
        *,
        password: str,
    ) -> None:
        if not ctx.guild:
            return await ctx.warn(await ctx.tr("cogs.security.guardian.error.guild_only"))
        await _delete_invoking(ctx)
        master = await self.guardian_password.get_master(ctx.guild.id)
        if master is None:
            return await ctx.warn(
                await ctx.tr("cogs.security.guardian.master.require_approval.not_set")
            )
        if not verify_password(password, master["password_hash"]):
            return await ctx.warn(await ctx.tr("cogs.security.guardian.master.wrong"))
        new_value = mode == "on"
        await self.bot.db.execute(
            "UPDATE antinuke.guardian_master SET require_enroll_approval = $2 WHERE guild_id = $1",
            ctx.guild.id,
            new_value,
        )
        await self.guardian_password._audit(
            ctx.guild.id,
            "policy_require_approval",
            actor_id=ctx.author.id,
            detail={"value": new_value},
        )
        if new_value:
            await ctx.approve(
                await ctx.tr(
                    "cogs.security.guardian.master.require_approval.enabled", prefix=ctx.prefix
                )
            )
        else:
            await ctx.approve(
                await ctx.tr("cogs.security.guardian.master.require_approval.disabled")
            )

    @guardian_master.command(
        name="triggers",
        description="Add or remove a trigger. Requires master password.",
        brief="add member_admin_role_grant myMaster",
    )
    async def guardian_master_triggers(
        self,
        ctx: Context,
        action: Literal["add", "remove", "list"],
        trigger: Optional[str] = None,
        *,
        password: Optional[str] = None,
    ) -> None:
        if not ctx.guild:
            return await ctx.warn(await ctx.tr("cogs.security.guardian.error.guild_only"))
        master = await self.guardian_password.get_master(ctx.guild.id)
        if master is None:
            return await ctx.warn(await ctx.tr("cogs.security.guardian.master.none_set"))
        if action == "list":
            triggers_text = ", ".join(f"`{t}`" for t in (master["triggers"] or []))
            return await ctx.neutral(
                await ctx.tr("cogs.security.guardian.master.triggers.list", triggers=triggers_text)
            )
        await _delete_invoking(ctx)
        if not trigger or not password:
            return await ctx.warn(
                await ctx.tr("cogs.security.guardian.master.triggers.usage", prefix=ctx.prefix)
            )
        if trigger not in _TRIGGER_NAMES:
            valid_text = ", ".join(f"`{t}`" for t in sorted(_TRIGGER_NAMES))
            return await ctx.warn(
                await ctx.tr("cogs.security.guardian.master.triggers.invalid", valid=valid_text)
            )
        if not verify_password(password, master["password_hash"]):
            return await ctx.warn(await ctx.tr("cogs.security.guardian.master.wrong"))
        if action == "add":
            await self.bot.db.execute(
                "UPDATE antinuke.guardian_master SET triggers = "
                "ARRAY(SELECT DISTINCT unnest(triggers || ARRAY[$2])) "
                "WHERE guild_id = $1",
                ctx.guild.id,
                trigger,
            )
            return await ctx.approve(
                await ctx.tr("cogs.security.guardian.master.triggers.added", trigger=trigger)
            )
        await self.bot.db.execute(
            "UPDATE antinuke.guardian_master "
            "SET triggers = array_remove(triggers, $2) WHERE guild_id = $1",
            ctx.guild.id,
            trigger,
        )
        await ctx.approve(
            await ctx.tr("cogs.security.guardian.master.triggers.removed", trigger=trigger)
        )

    @guardian_root.group(
        name="enroll",
        description="Enroll your own credential (password and/or TOTP).",
        invoke_without_command=True,
        extras={"dm_allowed": True},
    )
    async def guardian_enroll(self, ctx: Context) -> None:
        await ctx.send_help(ctx.command)

    @guardian_enroll.command(
        name="password",
        description="Set your personal password. DM only.",
        brief="myStrongPassword",
    )
    async def guardian_enroll_password(
        self,
        ctx: Context,
        guild_id: int,
        *,
        password: str,
    ) -> None:
        if not _is_dm(ctx):
            with suppress(HTTPException):
                await ctx.message.delete()
            return await ctx.warn(
                await ctx.tr("cogs.security.guardian.enroll.password.must_be_dm", prefix=ctx.prefix)
            )
        guild = self.bot.get_guild(guild_id)
        if guild is None:
            try:
                guild = await self.bot.fetch_guild(guild_id)
            except discord.HTTPException:
                return await ctx.warn(await ctx.tr("cogs.security.guardian.enroll.not_in_guild"))
        member = guild.get_member(ctx.author.id)
        if member is None:
            try:
                member = await guild.fetch_member(ctx.author.id)
            except discord.HTTPException:
                return await ctx.warn(await ctx.tr("cogs.security.guardian.enroll.not_in_guild"))
        if len(password) < 8:
            return await ctx.warn(await ctx.tr("cogs.security.guardian.enroll.password.too_short"))
        master = await self.guardian_password.get_master(guild_id)
        require_approval = bool(master and master.get("require_enroll_approval"))
        is_owner = guild.owner_id == ctx.author.id
        existing = await self.guardian_password.get_user_record(guild_id, ctx.author.id)
        already_approved = bool(existing and existing.get("approved"))
        approve_now = is_owner or already_approved or not require_approval
        approved_at_sql = "NOW()" if approve_now else "NULL"
        approved_by = ctx.author.id if approve_now else None
        await self.bot.db.execute(
            f"INSERT INTO antinuke.guardian_user "
            f"  (guild_id, user_id, password_hash, approved, approved_at, approved_by) "
            f"VALUES ($1, $2, $3, $4, {approved_at_sql}, $5) "
            f"ON CONFLICT (guild_id, user_id) DO UPDATE "
            f"SET password_hash = EXCLUDED.password_hash, "
            f"    approved = CASE WHEN antinuke.guardian_user.approved THEN TRUE ELSE EXCLUDED.approved END, "
            f"    approved_at = CASE WHEN antinuke.guardian_user.approved THEN antinuke.guardian_user.approved_at ELSE EXCLUDED.approved_at END, "
            f"    approved_by = CASE WHEN antinuke.guardian_user.approved THEN antinuke.guardian_user.approved_by ELSE EXCLUDED.approved_by END",
            guild_id,
            ctx.author.id,
            hash_password(password),
            approve_now,
            approved_by,
        )
        if approve_now:
            await ctx.approve(
                await ctx.tr("cogs.security.guardian.enroll.password.success", guild=guild.name)
            )
        else:
            await ctx.approve(
                await ctx.tr(
                    "cogs.security.guardian.enroll.password.pending",
                    guild=guild.name,
                    user_id=ctx.author.id,
                )
            )
            with suppress(Exception):
                owner = guild.owner or await self.bot.fetch_user(guild.owner_id)
                if owner is not None:
                    await owner.send(
                        await ctx.tr(
                            "cogs.security.guardian.enroll.pending_owner_dm",
                            user=str(ctx.author),
                            guild=guild.name,
                            user_id=ctx.author.id,
                        )
                    )

    @guardian_enroll.command(
        name="totp",
        description="Set up TOTP via QR code. DM only.",
        brief="251326236981",
    )
    async def guardian_enroll_totp(self, ctx: Context, guild_id: int) -> None:
        if not _is_dm(ctx):
            with suppress(HTTPException):
                await ctx.message.delete()
            return await ctx.warn(await ctx.tr("cogs.security.guardian.enroll.totp.must_be_dm"))
        guild = self.bot.get_guild(guild_id)
        if guild is None:
            try:
                guild = await self.bot.fetch_guild(guild_id)
            except discord.HTTPException:
                return await ctx.warn(await ctx.tr("cogs.security.guardian.enroll.not_in_guild"))
        member = guild.get_member(ctx.author.id)
        if member is None:
            try:
                await guild.fetch_member(ctx.author.id)
            except discord.HTTPException:
                return await ctx.warn(await ctx.tr("cogs.security.guardian.enroll.not_in_guild"))
        secret = random_totp_secret_b32()
        ct, nonce = encrypt_totp(secret)
        expires = _now_utc() + timedelta(minutes=10)
        await self.bot.db.execute(
            "INSERT INTO antinuke.guardian_user "
            "(guild_id, user_id, pending_totp_ciphertext, pending_totp_nonce, pending_totp_expires_at) "
            "VALUES ($1, $2, $3, $4, $5) "
            "ON CONFLICT (guild_id, user_id) DO UPDATE "
            "SET pending_totp_ciphertext = EXCLUDED.pending_totp_ciphertext, "
            "    pending_totp_nonce = EXCLUDED.pending_totp_nonce, "
            "    pending_totp_expires_at = EXCLUDED.pending_totp_expires_at",
            guild_id,
            ctx.author.id,
            ct,
            nonce,
            expires,
        )
        otp_url = pyotp.TOTP(secret).provisioning_uri(
            name=f"{ctx.author}",
            issuer_name=f"slug · {guild.name}",
        )
        buf = io.BytesIO()
        segno.make(otp_url, error="m").save(buf, kind="png", scale=8, border=2)
        buf.seek(0)
        embed = Embed(
            title=await ctx.tr("cogs.security.guardian.enroll.totp.setup_title"),
            description=await ctx.tr(
                "cogs.security.guardian.enroll.totp.setup_description",
                guild_id=guild_id,
                otp_url=otp_url,
            ),
            color=COLORS.NEUTRAL,
        )
        embed.set_image(url="attachment://guardian_totp.png")
        await ctx.send(embed=embed, file=discord.File(buf, "guardian_totp.png"))

    @guardian_enroll.command(
        name="verify",
        description="Verify TOTP pairing with the first code.",
        brief="1351512951915 141824",
    )
    async def guardian_enroll_verify(
        self,
        ctx: Context,
        guild_id: int,
        code: str,
    ) -> None:
        if not _is_dm(ctx):
            with suppress(HTTPException):
                await ctx.message.delete()
            return
        if not looks_like_totp(code):
            return await ctx.warn(
                await ctx.tr("cogs.security.guardian.enroll.totp.verify.invalid_code")
            )
        row = await self.bot.db.fetchrow(
            "SELECT pending_totp_ciphertext, pending_totp_nonce, pending_totp_expires_at "
            "FROM antinuke.guardian_user WHERE guild_id = $1 AND user_id = $2",
            guild_id,
            ctx.author.id,
        )
        if row is None or not row["pending_totp_ciphertext"]:
            return await ctx.warn(
                await ctx.tr(
                    "cogs.security.guardian.enroll.totp.verify.not_pending", prefix=ctx.prefix
                )
            )
        if row["pending_totp_expires_at"] and row["pending_totp_expires_at"] < _now_utc():
            return await ctx.warn(
                await ctx.tr("cogs.security.guardian.enroll.totp.verify.expired", prefix=ctx.prefix)
            )
        from bot.slug.guardian_crypto import decrypt_totp

        try:
            secret = decrypt_totp(row["pending_totp_ciphertext"], row["pending_totp_nonce"])
        except Exception:
            return await ctx.warn(
                await ctx.tr("cogs.security.guardian.enroll.totp.verify.decrypt_failed")
            )
        if not pyotp.TOTP(secret).verify(code, valid_window=1):
            return await ctx.warn(
                await ctx.tr("cogs.security.guardian.enroll.totp.verify.wrong_code")
            )
        codes = random_recovery_codes(8)
        codes_hashed = [hash_recovery_code(c) for c in codes]
        guild = self.bot.get_guild(guild_id)
        master = await self.guardian_password.get_master(guild_id)
        require_approval = bool(master and master.get("require_enroll_approval"))
        existing = await self.guardian_password.get_user_record(guild_id, ctx.author.id)
        already_approved = bool(existing and existing.get("approved"))
        is_owner = bool(guild and guild.owner_id == ctx.author.id)
        approve_now = is_owner or already_approved or not require_approval
        await self.bot.db.execute(
            "UPDATE antinuke.guardian_user SET "
            "totp_ciphertext = pending_totp_ciphertext, "
            "totp_nonce = pending_totp_nonce, "
            "totp_verified = TRUE, "
            "pending_totp_ciphertext = NULL, "
            "pending_totp_nonce = NULL, "
            "pending_totp_expires_at = NULL, "
            "recovery_codes_hashed = $3, "
            "approved = CASE WHEN approved THEN TRUE ELSE $4 END, "
            "approved_at = CASE WHEN approved THEN approved_at "
            "                   WHEN $4 THEN NOW() ELSE NULL END, "
            "approved_by = CASE WHEN approved THEN approved_by "
            "                   WHEN $4 THEN $5 ELSE NULL END "
            "WHERE guild_id = $1 AND user_id = $2",
            guild_id,
            ctx.author.id,
            codes_hashed,
            approve_now,
            ctx.author.id if approve_now else None,
        )
        codes_block = "\n".join(f"  {c}" for c in codes)
        if approve_now:
            title = await ctx.tr("cogs.security.guardian.enroll.totp.verified.title")
        else:
            title = await ctx.tr("cogs.security.guardian.enroll.totp.verified_pending.title")
        description = await ctx.tr(
            "cogs.security.guardian.enroll.totp.verified.description",
            codes=codes_block,
        )
        if not approve_now:
            description += await ctx.tr(
                "cogs.security.guardian.enroll.totp.verified_pending.description",
                user_id=ctx.author.id,
            )
        embed = Embed(title=title, description=description, color=COLORS.APPROVE)
        await ctx.send(embed=embed)
        if not approve_now and guild is not None:
            with suppress(Exception):
                owner = guild.owner or await self.bot.fetch_user(guild.owner_id)
                if owner is not None:
                    await owner.send(
                        await ctx.tr(
                            "cogs.security.guardian.enroll.totp_owner_dm",
                            user=str(ctx.author),
                            guild=guild.name,
                            user_id=ctx.author.id,
                        )
                    )

    @guardian_enroll.command(
        name="status",
        description="Show what credentials you have enrolled.",
        brief="2526181869159818",
    )
    async def guardian_enroll_status(self, ctx: Context, guild_id: Optional[int] = None) -> None:
        if not _is_dm(ctx) and guild_id is None and ctx.guild:
            guild_id = ctx.guild.id
        if guild_id is None:
            return await ctx.warn(await ctx.tr("cogs.security.guardian.enroll.status.no_guild_id"))
        row = await self.guardian_password.get_user_record(guild_id, ctx.author.id)
        if row is None:
            return await ctx.neutral(
                await ctx.tr("cogs.security.guardian.enroll.status.not_enrolled")
            )
        bits = []
        if row["password_hash"]:
            bits.append(await ctx.tr("cogs.security.guardian.enroll.status.has_password"))
        if row["totp_verified"]:
            bits.append(await ctx.tr("cogs.security.guardian.enroll.status.has_totp"))
        recovery_n = len(row["recovery_codes_hashed"] or [])
        if recovery_n:
            bits.append(
                await ctx.tr("cogs.security.guardian.enroll.status.has_recovery", count=recovery_n)
            )
        await ctx.neutral(
            ", ".join(bits) if bits else await ctx.tr("cogs.security.guardian.enroll.status.none")
        )

    @guardian_root.command(
        name="unenroll",
        description="Drop your own enrollment. Requires current credential.",
        brief="2419581275821y5 248124",
        extras={"dm_allowed": True},
    )
    async def guardian_unenroll(
        self,
        ctx: Context,
        guild_id: int,
        *,
        credential: str,
    ) -> None:
        if not _is_dm(ctx):
            with suppress(HTTPException):
                await ctx.message.delete()
            return await ctx.warn(await ctx.tr("cogs.security.guardian.unenroll.must_be_dm"))
        if not await self.guardian_password._verify_credential(guild_id, ctx.author.id, credential):
            return await ctx.warn(await ctx.tr("cogs.security.guardian.unenroll.wrong"))
        await self.bot.db.execute(
            "DELETE FROM antinuke.guardian_user WHERE guild_id = $1 AND user_id = $2",
            guild_id,
            ctx.author.id,
        )
        await ctx.approve(await ctx.tr("cogs.security.guardian.unenroll.success"))

    @guardian_root.command(
        name="lock",
        description="Lock a role — granting it triggers a guardian challenge.",
        brief="@Administrator",
    )
    async def guardian_lock(
        self,
        ctx: Context,
        role: Role,
        *,
        password: str,
    ) -> None:
        if not ctx.guild:
            return await ctx.warn(await ctx.tr("cogs.security.guardian.error.guild_only"))
        await _delete_invoking(ctx)
        master = await self.guardian_password.get_master(ctx.guild.id)
        if master is None:
            return await ctx.warn(await ctx.tr("cogs.security.guardian.lock.no_master"))
        if not verify_password(password, master["password_hash"]):
            return await ctx.warn(await ctx.tr("cogs.security.guardian.master.wrong"))
        if role >= ctx.guild.me.top_role:
            return await ctx.warn(
                await ctx.tr("cogs.security.guardian.lock.role_too_high", role=role.mention)
            )
        await self.bot.db.execute(
            "INSERT INTO antinuke.guardian_locked_role (guild_id, role_id, locked_by) "
            "VALUES ($1, $2, $3) ON CONFLICT (guild_id, role_id) DO NOTHING",
            ctx.guild.id,
            role.id,
            ctx.author.id,
        )
        await ctx.approve(await ctx.tr("cogs.security.guardian.lock.success", role=role.mention))

    @guardian_root.command(
        name="unlock",
        description="Unlock a role.",
        brief="@Administrator",
    )
    async def guardian_unlock(
        self,
        ctx: Context,
        role: Role,
        *,
        password: str,
    ) -> None:
        if not ctx.guild:
            return await ctx.warn(await ctx.tr("cogs.security.guardian.error.guild_only"))
        await _delete_invoking(ctx)
        master = await self.guardian_password.get_master(ctx.guild.id)
        if master is None:
            return await ctx.warn(await ctx.tr("cogs.security.guardian.master.none_set"))
        if not verify_password(password, master["password_hash"]):
            return await ctx.warn(await ctx.tr("cogs.security.guardian.master.wrong"))
        await self.bot.db.execute(
            "DELETE FROM antinuke.guardian_locked_role WHERE guild_id = $1 AND role_id = $2",
            ctx.guild.id,
            role.id,
        )
        await ctx.approve(await ctx.tr("cogs.security.guardian.unlock.success", role=role.mention))

    @guardian_root.command(
        name="locked",
        description="List locked roles.",
    )
    @fakePerms("manage_guild")
    async def guardian_locked(self, ctx: Context) -> None:
        if not ctx.guild:
            return await ctx.warn(await ctx.tr("cogs.security.guardian.error.guild_only"))
        rows = await self.bot.db.fetch(
            "SELECT role_id, locked_by, locked_at FROM antinuke.guardian_locked_role "
            "WHERE guild_id = $1 ORDER BY locked_at DESC",
            ctx.guild.id,
        )
        if not rows:
            return await ctx.neutral(await ctx.tr("cogs.security.guardian.locked.none"))
        lines: list[str] = []
        for r in rows:
            role = ctx.guild.get_role(r["role_id"])
            mention = role.mention if role else f"`{r['role_id']}`"
            lines.append(
                await ctx.tr(
                    "cogs.security.guardian.locked.entry",
                    mention=mention,
                    locked_by=r["locked_by"],
                    when=format_dt(r["locked_at"], "R"),
                )
            )
        per_page = 10
        embeds: list[Embed] = []
        total_pages = -(-len(lines) // per_page)
        for i in range(0, len(lines), per_page):
            embed = Embed(
                title=await ctx.tr("cogs.security.guardian.locked.title"),
                description="\n".join(lines[i : i + per_page]),
                color=COLORS.NEUTRAL,
            )
            embed.set_footer(
                text=await ctx.tr(
                    "cogs.security.guardian.locked.footer",
                    page=i // per_page + 1,
                    total=total_pages,
                    count=len(lines),
                )
            )
            embeds.append(embed)
        paginator = Paginator(ctx, entries=embeds, per_page=1, counter=False)
        await paginator.start()

    @guardian_root.group(
        name="trust",
        description="Manage the trusted-bot allowlist (skips challenges for these bots).",
        invoke_without_command=True,
    )
    async def guardian_trust(self, ctx: Context) -> None:
        await ctx.send_help(ctx.command)

    @guardian_trust.command(
        name="add",
        description="Add a bot to the trusted allowlist. Owner only.",
        brief="@reaction-bot myMaster",
    )
    async def guardian_trust_add(
        self,
        ctx: Context,
        bot_user: User,
        *,
        password: str,
    ) -> None:
        if not ctx.guild:
            return await ctx.warn(await ctx.tr("cogs.security.guardian.error.guild_only"))
        await _delete_invoking(ctx)
        if ctx.guild.owner_id != ctx.author.id:
            return await ctx.warn(await ctx.tr("cogs.security.guardian.trust.owner_only"))
        master = await self.guardian_password.get_master(ctx.guild.id)
        if master is None:
            return await ctx.warn(await ctx.tr("cogs.security.guardian.trust.add.no_master"))
        if not verify_password(password, master["password_hash"]):
            return await ctx.warn(await ctx.tr("cogs.security.guardian.master.wrong"))
        if not bot_user.bot:
            return await ctx.warn(await ctx.tr("cogs.security.guardian.trust.bots_only"))
        await self.bot.db.execute(
            "INSERT INTO antinuke.guardian_trusted (guild_id, user_id, added_by) "
            "VALUES ($1, $2, $3) ON CONFLICT (guild_id, user_id) DO NOTHING",
            ctx.guild.id,
            bot_user.id,
            ctx.author.id,
        )
        await ctx.approve(
            await ctx.tr("cogs.security.guardian.trust.add.success", bot=bot_user.mention)
        )

    @guardian_trust.command(
        name="remove",
        description="Remove a bot from the trusted allowlist. Owner only.",
        brief="@reaction-bot myMaster",
    )
    async def guardian_trust_remove(
        self,
        ctx: Context,
        bot_user: User,
        *,
        password: str,
    ) -> None:
        if not ctx.guild:
            return await ctx.warn(await ctx.tr("cogs.security.guardian.error.guild_only"))
        await _delete_invoking(ctx)
        if ctx.guild.owner_id != ctx.author.id:
            return await ctx.warn(await ctx.tr("cogs.security.guardian.trust.remove.owner_only"))
        master = await self.guardian_password.get_master(ctx.guild.id)
        if master is None:
            return await ctx.warn(await ctx.tr("cogs.security.guardian.trust.remove.no_master"))
        if not verify_password(password, master["password_hash"]):
            return await ctx.warn(await ctx.tr("cogs.security.guardian.master.wrong"))
        await self.bot.db.execute(
            "DELETE FROM antinuke.guardian_trusted WHERE guild_id = $1 AND user_id = $2",
            ctx.guild.id,
            bot_user.id,
        )
        await ctx.approve(
            await ctx.tr("cogs.security.guardian.trust.remove.success", bot=bot_user.mention)
        )

    @guardian_trust.command(
        name="list",
        description="List trusted bots.",
    )
    @fakePerms("manage_guild")
    async def guardian_trust_list(self, ctx: Context) -> None:
        if not ctx.guild:
            return await ctx.warn(await ctx.tr("cogs.security.guardian.error.guild_only"))
        rows = await self.bot.db.fetch(
            "SELECT user_id, added_by, added_at FROM antinuke.guardian_trusted "
            "WHERE guild_id = $1 ORDER BY added_at DESC",
            ctx.guild.id,
        )
        if not rows:
            return await ctx.neutral(await ctx.tr("cogs.security.guardian.trust.list.none"))
        lines = [
            await ctx.tr(
                "cogs.security.guardian.trust.list.entry",
                user_id=r["user_id"],
                added_by=r["added_by"],
                when=format_dt(r["added_at"], "R"),
            )
            for r in rows
        ]
        per_page = 10
        embeds: list[Embed] = []
        total_pages = -(-len(lines) // per_page)
        for i in range(0, len(lines), per_page):
            embed = Embed(
                title=await ctx.tr("cogs.security.guardian.trust.list.title"),
                description="\n".join(lines[i : i + per_page]),
                color=COLORS.NEUTRAL,
            )
            embed.set_footer(
                text=await ctx.tr(
                    "cogs.security.guardian.trust.list.footer",
                    page=i // per_page + 1,
                    total=total_pages,
                    count=len(lines),
                )
            )
            embeds.append(embed)
        paginator = Paginator(ctx, entries=embeds, per_page=1, counter=False)
        await paginator.start()

    @guardian_root.group(
        name="admin",
        description="Owner-only administrative actions.",
        invoke_without_command=True,
    )
    async def guardian_admin(self, ctx: Context) -> None:
        await ctx.send_help(ctx.command)

    @guardian_admin.command(
        name="unenroll",
        description="Force-remove a member's enrollment. Owner only, requires master pw.",
        brief="@wanderer myMaster",
    )
    async def guardian_admin_unenroll(
        self,
        ctx: Context,
        member: Member,
        *,
        password: str,
    ) -> None:
        if not ctx.guild:
            return await ctx.warn(await ctx.tr("cogs.security.guardian.error.guild_only"))
        await _delete_invoking(ctx)
        if ctx.guild.owner_id != ctx.author.id:
            return await ctx.warn(await ctx.tr("cogs.security.guardian.admin.unenroll.owner_only"))
        master = await self.guardian_password.get_master(ctx.guild.id)
        if master is None or not verify_password(password, master["password_hash"]):
            return await ctx.warn(await ctx.tr("cogs.security.guardian.master.wrong"))
        result = await self.bot.db.execute(
            "DELETE FROM antinuke.guardian_user WHERE guild_id = $1 AND user_id = $2",
            ctx.guild.id,
            member.id,
        )
        if result == "DELETE 0":
            return await ctx.warn(
                await ctx.tr(
                    "cogs.security.guardian.admin.unenroll.not_enrolled", member=member.mention
                )
            )
        await self.guardian_password._audit(
            ctx.guild.id,
            "force_unenroll",
            actor_id=ctx.author.id,
            detail={"target_id": member.id},
        )
        await ctx.approve(
            await ctx.tr("cogs.security.guardian.admin.unenroll.success", member=member.mention)
        )

    @guardian_admin.command(
        name="temp-disable",
        description="Suspend guardian for N minutes. Requires master password.",
        brief="5 myMaster",
    )
    async def guardian_admin_temp_disable(
        self,
        ctx: Context,
        minutes: Range[int, 1, 60],
        *,
        password: str,
    ) -> None:
        if not ctx.guild:
            return await ctx.warn(await ctx.tr("cogs.security.guardian.error.guild_only"))
        await _delete_invoking(ctx)
        master = await self.guardian_password.get_master(ctx.guild.id)
        if master is None or not verify_password(password, master["password_hash"]):
            return await ctx.warn(await ctx.tr("cogs.security.guardian.master.wrong"))
        until = _now_utc() + timedelta(minutes=int(minutes))
        await self.bot.db.execute(
            "UPDATE antinuke.guardian_master SET temp_disabled_until = $2 WHERE guild_id = $1",
            ctx.guild.id,
            until,
        )
        await self.guardian_password._audit(
            ctx.guild.id,
            "temp_disabled",
            actor_id=ctx.author.id,
            detail={"minutes": int(minutes), "until": until.isoformat()},
        )
        await ctx.approve(
            await ctx.tr(
                "cogs.security.guardian.admin.temp_disable.success",
                minutes=minutes,
                timestamp=int(until.timestamp()),
            )
        )

    @guardian_admin.command(
        name="approve",
        description="Approve a member's pending guardian enrollment. Owner only, requires master pw.",
        brief="@wanderer myMaster",
        extras={"dm_allowed": True},
    )
    async def guardian_admin_approve(
        self,
        ctx: Context,
        user: Union[Member, User],
        *,
        password: str,
    ) -> None:
        await _delete_invoking(ctx)
        if ctx.guild:
            guild = ctx.guild
            if guild.owner_id != ctx.author.id:
                return await ctx.warn(
                    await ctx.tr("cogs.security.guardian.admin.approve.owner_only")
                )
        else:
            rows = await self.bot.db.fetch(
                "SELECT guild_id FROM antinuke.guardian_user WHERE user_id = $1 AND approved = FALSE",
                user.id,
            )
            guild = None
            for row in rows:
                try:
                    g = self.bot.get_guild(row["guild_id"]) or await self.bot.fetch_guild(
                        row["guild_id"]
                    )
                except Exception:
                    continue
                if g.owner_id == ctx.author.id:
                    guild = g
                    break
            if guild is None:
                return await ctx.warn(
                    await ctx.tr(
                        "cogs.security.guardian.admin.approve.not_found", user=user.mention
                    )
                )
        master = await self.guardian_password.get_master(guild.id)
        if master is None or not verify_password(password, master["password_hash"]):
            return await ctx.warn(await ctx.tr("cogs.security.guardian.master.wrong"))
        existing = await self.guardian_password.get_user_record(guild.id, user.id)
        if existing is None:
            return await ctx.warn(
                await ctx.tr("cogs.security.guardian.admin.approve.not_enrolled", user=user.mention)
            )
        if existing["approved"]:
            return await ctx.neutral(
                await ctx.tr(
                    "cogs.security.guardian.admin.approve.already_approved", user=user.mention
                )
            )
        await self.bot.db.execute(
            "UPDATE antinuke.guardian_user SET approved = TRUE, approved_at = NOW(), "
            "approved_by = $3 WHERE guild_id = $1 AND user_id = $2",
            guild.id,
            user.id,
            ctx.author.id,
        )
        await self.guardian_password._audit(
            guild.id,
            "enrollment_approved",
            actor_id=ctx.author.id,
            detail={"target_id": user.id},
        )
        with suppress(Exception):
            await user.send(
                await ctx.tr("cogs.security.guardian.admin.approve.dm", guild=guild.name)
            )
        await ctx.approve(
            await ctx.tr(
                "cogs.security.guardian.admin.approve.success", user=user.mention, guild=guild.name
            )
        )

    @guardian_admin.command(
        name="reject",
        description="Reject and delete a member's pending guardian enrollment. Owner only, requires master pw.",
        brief="@wanderer myMaster",
        extras={"dm_allowed": True},
    )
    async def guardian_admin_reject(
        self,
        ctx: Context,
        user: Union[Member, User],
        *,
        password: str,
    ) -> None:
        await _delete_invoking(ctx)
        if ctx.guild:
            guild = ctx.guild
            if guild.owner_id != ctx.author.id:
                return await ctx.warn(
                    await ctx.tr("cogs.security.guardian.admin.reject.owner_only")
                )
        else:
            rows = await self.bot.db.fetch(
                "SELECT guild_id FROM antinuke.guardian_user WHERE user_id = $1 AND approved = FALSE",
                user.id,
            )
            guild = None
            for row in rows:
                try:
                    g = self.bot.get_guild(row["guild_id"]) or await self.bot.fetch_guild(
                        row["guild_id"]
                    )
                except Exception:
                    continue
                if g.owner_id == ctx.author.id:
                    guild = g
                    break
            if guild is None:
                return await ctx.warn(
                    await ctx.tr("cogs.security.guardian.admin.reject.not_found", user=user.mention)
                )
        master = await self.guardian_password.get_master(guild.id)
        if master is None or not verify_password(password, master["password_hash"]):
            return await ctx.warn(await ctx.tr("cogs.security.guardian.master.wrong"))
        existing = await self.guardian_password.get_user_record(guild.id, user.id)
        if existing is None:
            return await ctx.warn(
                await ctx.tr("cogs.security.guardian.admin.reject.not_enrolled", user=user.mention)
            )
        if existing["approved"]:
            return await ctx.warn(
                await ctx.tr(
                    "cogs.security.guardian.admin.reject.already_approved", user=user.mention
                )
            )
        await self.bot.db.execute(
            "DELETE FROM antinuke.guardian_user WHERE guild_id = $1 AND user_id = $2",
            guild.id,
            user.id,
        )
        await self.guardian_password._audit(
            guild.id,
            "enrollment_rejected",
            actor_id=ctx.author.id,
            detail={"target_id": user.id},
        )
        with suppress(Exception):
            await user.send(
                await ctx.tr("cogs.security.guardian.admin.reject.dm", guild=guild.name)
            )
        await ctx.approve(
            await ctx.tr(
                "cogs.security.guardian.admin.reject.success", user=user.mention, guild=guild.name
            )
        )

    @guardian_admin.command(
        name="pending",
        description="List members with pending (unapproved) guardian enrollments.",
    )
    @fakePerms("manage_guild")
    async def guardian_admin_pending(
        self,
        ctx: Context,
    ) -> None:
        if not ctx.guild:
            return await ctx.warn(await ctx.tr("cogs.security.guardian.error.guild_only"))
        rows = await self.bot.db.fetch(
            "SELECT user_id, enrolled_at FROM antinuke.guardian_user "
            "WHERE guild_id = $1 AND approved = FALSE ORDER BY enrolled_at",
            ctx.guild.id,
        )
        if not rows:
            return await ctx.neutral(await ctx.tr("cogs.security.guardian.admin.pending.none"))
        lines = [
            await ctx.tr(
                "cogs.security.guardian.admin.pending.entry",
                user_id=r["user_id"],
                when=format_dt(r["enrolled_at"], "R"),
            )
            for r in rows
        ]
        per_page = 10
        embeds: list[Embed] = []
        total_pages = -(-len(lines) // per_page)
        for i in range(0, len(lines), per_page):
            embed = Embed(
                title=await ctx.tr("cogs.security.guardian.admin.pending.title"),
                description="\n".join(lines[i : i + per_page]),
                color=COLORS.NEUTRAL,
            )
            embed.set_footer(
                text=await ctx.tr(
                    "cogs.security.guardian.admin.pending.footer",
                    page=i // per_page + 1,
                    total=total_pages,
                    count=len(lines),
                )
            )
            embeds.append(embed)
        paginator = Paginator(ctx, entries=embeds, per_page=1, counter=False)
        await paginator.start()

    @guardian_admin.command(
        name="audit",
        description="Show the most recent guardian audit events for this guild.",
    )
    @fakePerms("manage_guild")
    async def guardian_admin_audit(self, ctx: Context) -> None:
        if not ctx.guild:
            return await ctx.warn(await ctx.tr("cogs.security.guardian.error.guild_only"))
        rows = await self.bot.db.fetch(
            "SELECT event, actor_id, challenge_id, detail, at "
            "FROM antinuke.guardian_audit WHERE guild_id = $1 "
            "ORDER BY at DESC LIMIT 200",
            ctx.guild.id,
        )
        if not rows:
            return await ctx.neutral(await ctx.tr("cogs.security.guardian.admin.audit.none"))
        lines: list[str] = []
        for r in rows:
            actor = f"<@{r['actor_id']}>" if r["actor_id"] else "—"
            cid = f"`{r['challenge_id']}`" if r["challenge_id"] else "—"
            lines.append(
                await ctx.tr(
                    "cogs.security.guardian.admin.audit.entry",
                    when=format_dt(r["at"], "R"),
                    event=r["event"],
                    actor=actor,
                    cid=cid,
                )
            )
        per_page = 10
        embeds: list[Embed] = []
        total_pages = -(-len(lines) // per_page)
        for i in range(0, len(lines), per_page):
            embed = Embed(
                title=await ctx.tr("cogs.security.guardian.admin.audit.title"),
                description="\n".join(lines[i : i + per_page]),
                color=COLORS.NEUTRAL,
            )
            embed.set_footer(
                text=await ctx.tr(
                    "cogs.security.guardian.admin.audit.footer",
                    page=i // per_page + 1,
                    total=total_pages,
                    count=len(lines),
                )
            )
            embeds.append(embed)
        paginator = Paginator(ctx, entries=embeds, per_page=1, counter=False)
        await paginator.start()
