# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

import re
from datetime import timedelta

import discord

from bot.slug.compat import FakePerms, MissingFakePermission
from bot.slug.compat import DISCORD_ROLE_MENTION, DISCORD_USER_MENTION


def _author_can_grant(ctx, role) -> bool:
    """Alfred: the invoker must outrank the role, and it can't carry dangerous permissions."""
    from bot.slug.compat import SafeRole

    if ctx.author.id == ctx.guild.owner_id:
        return True
    return role < ctx.author.top_role and not SafeRole._is_dangerous(role)


ACTION_PERMISSIONS: dict[str, str] = {
    "mod.ban": "ban_members",
    "mod.softban": "ban_members",
    "mod.kick": "kick_members",
    "mod.timeout": "moderate_members",
    "mod.mute": "moderate_members",
    "mod.untimeout": "moderate_members",
    "mod.unmute": "moderate_members",
    "mod.warn": "manage_messages",
    "mod.role.add": "manage_roles",
    "mod.role.remove": "manage_roles",
    "mod.role.toggle": "manage_roles",
    "mod.role.temp": "manage_roles",
    "mod.role.persist": "manage_roles",
    "customdb.set": "manage_guild",
    "customdb.increment": "manage_guild",
    "customdb.delete": "manage_guild",
}

_NESTED_ARG = r"(?:[^{}]|\{[^{}]*\})*"
_NESTED_ARG_NO_COLON = r"(?:[^{}:]|\{[^{}]*\})*"

_ACTION_RE = re.compile(r"\{(mod|customdb):([\w.]+)(?:\s+(" + _NESTED_ARG + r"))?\}")
_DB_TAG_RE = re.compile(
    r"\{(?:db|customdb)\.(get|exists|set|inc|increment|dec|decrement|delete|del):"
    r"(" + _NESTED_ARG_NO_COLON + r"):(" + _NESTED_ARG_NO_COLON + r")(?::(" + _NESTED_ARG + r"))?\}"
)
_DURATION_RE = re.compile(r"(\d+)\s*([smhdw])")


def scan_action_types(script: str) -> set[str]:
    return {f"{m.group(1)}.{m.group(2)}" for m in _ACTION_RE.finditer(script)}


def required_permissions_for(script: str) -> set[str]:
    return {
        ACTION_PERMISSIONS[key] for key in scan_action_types(script) if key in ACTION_PERMISSIONS
    }


async def check_permission(ctx, permission: str) -> bool:
    try:
        return await FakePerms(permission).predicate(ctx)
    except MissingFakePermission:
        return False
    except Exception:
        return False


def parse_duration(text: str) -> "int | None":
    text = text.strip().lower()
    if not text:
        return None
    total = 0
    units = {"s": 1, "m": 60, "h": 3600, "d": 86400, "w": 604800}
    for amount, unit in _DURATION_RE.findall(text):
        total += int(amount) * units[unit]
    return total or None


class UsageNotice(str):
    """A notice caused by a missing or invalid command argument."""


def _member_error(token: "str | None") -> str:
    if not token:
        return UsageNotice("no target member was given.")
    return UsageNotice(f"could not resolve the target member `{token}`.")


def _role_error(token: "str | None") -> str:
    if not token:
        return UsageNotice("no role was given.")
    if token.isdigit():
        return UsageNotice(f"could not find the role with id `{token}` — it may have been deleted.")
    return UsageNotice(f"could not find the role `{token}`.")


def _duration_error(token: "str | None") -> str:
    if not token:
        return UsageNotice("no duration was given.")
    return UsageNotice(
        f"could not parse the duration `{token}` — try something like `10m`, `2h` or `7d`."
    )


def to_int(s: "str | None") -> "int | None":
    if not s:
        return None
    try:
        return int(float(s))
    except (TypeError, ValueError):
        return None


async def resolve_member(
    bot,
    guild: discord.Guild,
    author: discord.Member,
    token: "str | None",
) -> "discord.Member | None":
    if not token:
        return None
    token = token.strip()
    member: "discord.Member | None" = None
    m = DISCORD_USER_MENTION.match(token)
    user_id = int(m.group(1)) if m else (int(token) if token.isdigit() else None)
    if user_id is not None:
        member = guild.get_member(user_id)
        if member is None:
            try:
                member = await guild.fetch_member(user_id)
            except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                member = None
        return member
    lowered = token.lower()
    return discord.utils.find(
        lambda mem: mem.name.lower() == lowered or mem.display_name.lower() == lowered,
        guild.members,
    )


def resolve_role(
    guild: discord.Guild,
    token: "str | None",
) -> "discord.Role | None":
    if not token:
        return None
    token = token.strip()
    m = DISCORD_ROLE_MENTION.match(token)
    if m:
        return guild.get_role(int(m.group(1)))
    if token.isdigit():
        return guild.get_role(int(token))
    name = token.lstrip("@").lower()
    return discord.utils.find(lambda r: r.name.lower() == name, guild.roles)


def _split_action_args(raw: "str | None") -> list[str]:
    if not raw:
        return []
    if "&&" in raw:
        return [p.strip() for p in raw.split("&&") if p.strip()]
    return [p for p in raw.split() if p]


def _rest_reason(args: list[str], start: int) -> str:
    """Join the remaining arguments back into a single reason string."""
    tail = " ".join(a for a in args[start:] if a).strip()
    return tail or "No reason provided"


def _split_duration_reason(
    args: list[str],
    start: int,
) -> "tuple[int | None, str]":
    tail = " ".join(a for a in args[start:] if a).strip()
    if not tail:
        return None, "No reason provided"
    first, _, rest = tail.partition(" ")
    duration_secs = parse_duration(first)
    if duration_secs:
        return duration_secs, rest.strip() or "No reason provided"
    return None, tail


async def _record_role(
    bot,
    guild_id: int,
    user_id: int,
    role_id: int,
    moderator_id: int,
    reason: str,
    duration_secs: "int | None",
) -> None:
    expires_at = (
        discord.utils.utcnow() + timedelta(seconds=duration_secs) if duration_secs else None
    )
    await bot.db.execute(
        """INSERT INTO mod.temprole (guild_id, user_id, role_id, moderator_id, reason, expires_at)
        VALUES ($1, $2, $3, $4, $5, $6)
        ON CONFLICT (guild_id, user_id, role_id)
        DO UPDATE SET expires_at = EXCLUDED.expires_at, reason = EXCLUDED.reason,
            moderator_id = EXCLUDED.moderator_id""",
        guild_id,
        user_id,
        role_id,
        moderator_id,
        reason,
        expires_at,
    )


async def _forget_role(
    bot,
    guild_id: int,
    user_id: int,
    role_id: int,
) -> None:
    await bot.db.execute(
        "DELETE FROM mod.temprole WHERE guild_id = $1 AND user_id = $2 AND role_id = $3",
        guild_id,
        user_id,
        role_id,
    )


async def _dispatch_one(
    bot,
    ctx,
    action_key: str,
    args: list[str],
) -> "tuple[str | None, dict | None]":
    from bot.slug.compat import apply_warn, is_immune, log_case

    guild = ctx.guild
    author = ctx.author

    try:
        if action_key in ("mod.ban", "mod.softban", "mod.kick"):
            target_token = args[0] if args else None
            member = await resolve_member(bot, guild, author, target_token)
            reason = _rest_reason(args, 1)
            if not member:
                return _member_error(target_token), None
            if await is_immune(bot, ctx, member):
                return None, None
            audit = f"{author} / {reason}"[:512]
            if action_key == "mod.ban":
                await member.ban(reason=audit, delete_message_days=0)
            elif action_key == "mod.softban":
                await member.ban(reason=audit, delete_message_days=7)
                await guild.unban(member, reason=audit)
            else:
                await member.kick(reason=audit)
            action_type = action_key.split(".")[1]
            case_id = await log_case(bot, guild.id, author.id, member.id, action_type, reason)
            return None, {
                "case_id": case_id,
                "type": action_type,
                "reason": reason,
                "member": member,
            }

        if action_key in ("mod.timeout", "mod.mute"):
            target_token = args[0] if args else None
            duration_token = args[1] if len(args) > 1 else None
            member = await resolve_member(bot, guild, author, target_token)
            duration_secs = parse_duration(duration_token) if duration_token else None
            reason = _rest_reason(args, 2)
            if not member:
                return _member_error(target_token), None
            if not duration_secs:
                return _duration_error(duration_token), None
            if await is_immune(bot, ctx, member):
                return None, None
            duration_secs = min(duration_secs, 28 * 86400)
            await member.timeout(
                timedelta(seconds=duration_secs), reason=f"{author} / {reason}"[:512]
            )
            duration_label = f"{duration_secs}s"
            case_id = await log_case(
                bot, guild.id, author.id, member.id, "timeout", reason, duration=duration_label
            )
            return None, {
                "case_id": case_id,
                "type": "timeout",
                "reason": reason,
                "member": member,
                "duration": duration_label,
            }

        if action_key in ("mod.untimeout", "mod.unmute"):
            target_token = args[0] if args else None
            member = await resolve_member(bot, guild, author, target_token)
            reason = _rest_reason(args, 1)
            if not member:
                return _member_error(target_token), None
            await member.timeout(None, reason=f"{author} / {reason}"[:512])
            case_id = await log_case(bot, guild.id, author.id, member.id, "untimeout", reason)
            return None, {
                "case_id": case_id,
                "type": "untimeout",
                "reason": reason,
                "member": member,
            }

        if action_key == "mod.warn":
            member = await resolve_member(bot, guild, author, args[0] if args else None)
            reason = _rest_reason(args, 1)
            if not member:
                return UsageNotice("could not resolve the warn target."), None
            if await is_immune(bot, ctx, member):
                return None, None
            result = await apply_warn(bot, guild, member, author.id, reason)
            return None, {
                "case_id": result.get("case_id"),
                "type": "warn",
                "reason": reason,
                "member": member,
            }

        if action_key in ("mod.role.add", "mod.role.remove", "mod.role.toggle"):
            target_token = args[0] if args else None
            role_token = args[1] if len(args) > 1 else None
            member = await resolve_member(bot, guild, author, target_token)
            role = resolve_role(guild, role_token)
            reason = _rest_reason(args, 2)
            if not member:
                return _member_error(target_token), None
            if not role:
                return _role_error(role_token), None
            if (
                not role.is_assignable()
                or role.permissions.administrator
                or not _author_can_grant(ctx, role)
            ):
                return (
                    f"can't manage the role **{role.name}** (too high, admin or dangerous).",
                    None,
                )
            if await is_immune(bot, ctx, member):
                return None, None
            mode = action_key.rsplit(".", 1)[1]
            has_role = role in member.roles
            audit = f"{author} / {reason}"[:512]
            case_id = None
            action_type = None
            if mode == "add" or (mode == "toggle" and not has_role):
                await member.add_roles(role, reason=audit)
                action_type = "role_add"
                case_id = await log_case(bot, guild.id, author.id, member.id, action_type, reason)
            elif mode == "remove" or (mode == "toggle" and has_role):
                await member.remove_roles(role, reason=audit)
                await _forget_role(bot, guild.id, member.id, role.id)
                action_type = "role_remove"
                case_id = await log_case(bot, guild.id, author.id, member.id, action_type, reason)
            if action_type is None:
                return None, None
            return None, {
                "case_id": case_id,
                "type": action_type,
                "reason": reason,
                "member": member,
                "role": role,
            }

        if action_key == "mod.role.temp":
            target_token = args[0] if args else None
            role_token = args[1] if len(args) > 1 else None
            duration_token = args[2] if len(args) > 2 else None
            member = await resolve_member(bot, guild, author, target_token)
            role = resolve_role(guild, role_token)
            duration_secs = parse_duration(duration_token) if duration_token else None
            reason = _rest_reason(args, 3)
            if not member:
                return _member_error(target_token), None
            if not role:
                return _role_error(role_token), None
            if not duration_secs:
                return _duration_error(duration_token), None
            if (
                not role.is_assignable()
                or role.permissions.administrator
                or not _author_can_grant(ctx, role)
            ):
                return (
                    f"can't manage the role **{role.name}** (too high, admin or dangerous).",
                    None,
                )
            if await is_immune(bot, ctx, member):
                return None, None
            duration_secs = min(duration_secs, 28 * 86400)
            audit = f"{author} / {reason}"[:512]
            await member.add_roles(role, reason=audit)
            await _record_role(bot, guild.id, member.id, role.id, author.id, reason, duration_secs)
            duration_label = f"{duration_secs}s"
            case_id = await log_case(
                bot, guild.id, author.id, member.id, "role_add", reason, duration=duration_label
            )
            return None, {
                "case_id": case_id,
                "type": "role_add",
                "reason": reason,
                "member": member,
                "role": role,
                "duration": duration_label,
            }

        if action_key == "mod.role.persist":
            target_token = args[0] if args else None
            role_token = args[1] if len(args) > 1 else None
            member = await resolve_member(bot, guild, author, target_token)
            role = resolve_role(guild, role_token)
            duration_secs, reason = _split_duration_reason(args, 2)
            if not member:
                return _member_error(target_token), None
            if not role:
                return _role_error(role_token), None
            if (
                not role.is_assignable()
                or role.permissions.administrator
                or not _author_can_grant(ctx, role)
            ):
                return (
                    f"can't manage the role **{role.name}** (too high, admin or dangerous).",
                    None,
                )
            if await is_immune(bot, ctx, member):
                return None, None
            audit = f"{author} / {reason}"[:512]
            await member.add_roles(role, reason=audit)
            await _record_role(bot, guild.id, member.id, role.id, author.id, reason, duration_secs)
            duration_label = f"{duration_secs}s" if duration_secs else None
            case_id = await log_case(
                bot, guild.id, author.id, member.id, "role_add", reason, duration=duration_label
            )
            return None, {
                "case_id": case_id,
                "type": "role_add",
                "reason": reason,
                "member": member,
                "role": role,
                "duration": duration_label,
            }

        if action_key == "customdb.set":
            if len(args) < 3:
                return UsageNotice("`customdb:set` requires a namespace, key, and value."), None
            await bot.db.execute(
                """INSERT INTO customcommands.data (guild_id, namespace, key, value)
                VALUES ($1, $2, $3, $4)
                ON CONFLICT (guild_id, namespace, key)
                DO UPDATE SET value = EXCLUDED.value, updated_at = NOW()""",
                guild.id,
                args[0],
                args[1],
                args[2],
            )
            return None, None

        if action_key == "customdb.increment":
            if len(args) < 2:
                return UsageNotice("`customdb:increment` requires a namespace and key."), None
            amount = to_int(args[2]) if len(args) > 2 else 1
            await bot.db.execute(
                """INSERT INTO customcommands.data (guild_id, namespace, key, value)
                VALUES ($1, $2, $3, $4)
                ON CONFLICT (guild_id, namespace, key)
                DO UPDATE SET
                    value = (COALESCE(customcommands.data.value, '0')::numeric + $4::numeric)::text,
                    updated_at = NOW()""",
                guild.id,
                args[0],
                args[1],
                str(amount or 1),
            )
            return None, None

        if action_key == "customdb.delete":
            if len(args) < 2:
                return UsageNotice("`customdb:delete` requires a namespace and key."), None
            await bot.db.execute(
                "DELETE FROM customcommands.data WHERE guild_id = $1 AND namespace = $2 AND key = $3",
                guild.id,
                args[0],
                args[1],
            )
            return None, None

    except discord.Forbidden:
        return "I don't have permission to do that.", None
    except discord.HTTPException:
        return "that action failed.", None

    return None, None


async def run_actions(
    bot,
    ctx,
    script: str,
) -> tuple[str, list[str], "dict | None"]:
    matches = list(_ACTION_RE.finditer(script))
    if not matches:
        return script, [], None

    notices: list[str] = []
    out_parts: list[str] = []
    last_case: "dict | None" = None
    last_end = 0
    for m in matches:
        out_parts.append(script[last_end : m.start()])
        last_end = m.end()
        action_key = f"{m.group(1)}.{m.group(2)}"
        args = _split_action_args(m.group(3))
        notice, case_data = await _dispatch_one(bot, ctx, action_key, args)
        if notice:
            notices.append(notice)
        if case_data:
            last_case = case_data
    out_parts.append(script[last_end:])
    return "".join(out_parts).strip(), notices, last_case


async def _db_op(
    bot,
    guild_id: int,
    op: str,
    namespace: str,
    key: str,
    value: "str | None",
) -> str:
    if op == "get":
        val = await bot.db.fetchval(
            "SELECT value FROM customcommands.data WHERE guild_id = $1 AND namespace = $2 AND key = $3",
            guild_id,
            namespace,
            key,
        )
        return val if val is not None else ""

    if op == "exists":
        val = await bot.db.fetchval(
            "SELECT 1 FROM customcommands.data WHERE guild_id = $1 AND namespace = $2 AND key = $3",
            guild_id,
            namespace,
            key,
        )
        return "true" if val else "false"

    if op == "set":
        await bot.db.execute(
            """INSERT INTO customcommands.data (guild_id, namespace, key, value)
            VALUES ($1, $2, $3, $4)
            ON CONFLICT (guild_id, namespace, key)
            DO UPDATE SET value = EXCLUDED.value, updated_at = NOW()""",
            guild_id,
            namespace,
            key,
            value or "",
        )
        return ""

    if op in ("inc", "increment", "dec", "decrement"):
        amount = to_int(value) or 1
        if op in ("dec", "decrement"):
            amount = -amount
        row = await bot.db.fetchrow(
            """INSERT INTO customcommands.data (guild_id, namespace, key, value)
            VALUES ($1, $2, $3, $4)
            ON CONFLICT (guild_id, namespace, key)
            DO UPDATE SET
                value = (COALESCE(customcommands.data.value, '0')::numeric + $4::numeric)::text,
                updated_at = NOW()
            RETURNING value""",
            guild_id,
            namespace,
            key,
            str(amount),
        )
        return row["value"] if row else str(amount)

    if op in ("delete", "del"):
        await bot.db.execute(
            "DELETE FROM customcommands.data WHERE guild_id = $1 AND namespace = $2 AND key = $3",
            guild_id,
            namespace,
            key,
        )
        return ""

    return ""


async def resolve_db_tags(
    bot,
    guild_id: int,
    text: str,
) -> str:
    matches = list(_DB_TAG_RE.finditer(text))
    if not matches:
        return text

    out_parts: list[str] = []
    last_end = 0
    for m in matches:
        out_parts.append(text[last_end : m.start()])
        last_end = m.end()
        op, namespace, key, value = m.group(1), m.group(2).strip(), m.group(3).strip(), m.group(4)
        result = await _db_op(bot, guild_id, op, namespace, key, value.strip() if value else None)
        out_parts.append(result)
    out_parts.append(text[last_end:])
    return "".join(out_parts)
