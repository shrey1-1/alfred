# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
import json
from typing import Any


def _normalize_restrictions(
    restrictions: Any,
) -> dict:
    if not restrictions:
        return {}
    while isinstance(restrictions, str):
        try:
            restrictions = json.loads(restrictions)
        except Exception:
            return {}
    if not isinstance(restrictions, dict):
        return {}
    return restrictions


def _ids(d: dict, key: str) -> set[int]:
    return set(int(i) for i in (d.get(key) or []))


def restriction_check(
    row: dict,
    ctx,
) -> "str | None":
    restrictions = _normalize_restrictions(row.get("restrictions"))
    allow = restrictions.get("allow") or {}
    deny = restrictions.get("deny") or {}
    require_perms = restrictions.get("require_perms") or []

    author_id = ctx.author.id
    channel_id = ctx.channel.id
    role_ids = {r.id for r in getattr(ctx.author, "roles", [])}

    if (
        author_id in _ids(deny, "user")
        or channel_id in _ids(deny, "channel")
        or role_ids & _ids(deny, "role")
    ):
        return "you're not allowed to use that command here."

    allow_user = _ids(allow, "user")
    allow_role = _ids(allow, "role")
    allow_channel = _ids(allow, "channel")
    if allow_user or allow_role or allow_channel:
        matched = (
            author_id in allow_user or bool(role_ids & allow_role) or channel_id in allow_channel
        )
        if not matched:
            return "you're not allowed to use that command."

    if require_perms:
        from bot.slug.parser.TagScript.executor import ActionExecutor

        for perm in require_perms:
            key = ActionExecutor._normalize_permission(perm)
            if not bool(getattr(ctx.author.guild_permissions, key, False)):
                return f"you need the `{perm}` permission to use that command."

    return None


def is_explicitly_allowed(
    row: dict,
    ctx,
) -> bool:
    restrictions = _normalize_restrictions(row.get("restrictions"))
    allow = restrictions.get("allow") or {}
    role_ids = {r.id for r in getattr(ctx.author, "roles", [])}
    return ctx.author.id in _ids(allow, "user") or bool(role_ids & _ids(allow, "role"))
