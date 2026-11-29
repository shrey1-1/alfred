# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

from bot.slug.parser.TagScript.executor import ActionExecutor

moderator_extras = ActionExecutor.moderator_extras
punishment_extras = ActionExecutor.punishment_extras
economy_extras = ActionExecutor.economy_extras
_infer_bot = ActionExecutor._infer_bot


def author_extras(member) -> dict[str, str]:
    """The command author, exposed under the ``author.*`` namespace."""
    if member is None:
        return {}
    return {
        key.replace("moderator", "author", 1): value
        for key, value in moderator_extras(member).items()
    }


_DURATION_ALIASES = (
    "time",
    "duration",
    "arg.time",
    "arg.duration",
    "args.time",
    "args.duration",
)

_REASON_ALIASES = (
    "reason",
    "arg.reason",
    "args.reason",
)


def _numbered_aliases(extras: dict[str, str], start: int, stop: int = 7):
    """Yield ``arg.2`` / ``arg2`` / ``args.2`` / ``2`` style positional aliases."""
    for index in range(start, stop):
        for key in (f"arg.{index}", f"args.{index}", f"arg{index}", str(index)):
            value = extras.get(key)
            if value:
                yield key, value


def punishment_fallback_extras(
    extras: dict[str, str],
    target=None,
) -> dict[str, str]:
    """Punishment placeholders derived from the invocation itself."""
    from bot.slug.customcommand.actions import parse_duration

    reason_key = None
    reason = ""
    for key in _REASON_ALIASES:
        value = extras.get(key)
        if value:
            reason_key, reason = key, value
            break
    if not reason:
        for key, value in _numbered_aliases(extras, 3):
            reason_key, reason = key, value
            break

    seconds = None
    for key in _DURATION_ALIASES:
        value = extras.get(key)
        if not value or key == reason_key:
            continue
        parsed = parse_duration(value)
        if parsed:
            seconds = parsed
            break
    if seconds is None:
        for key, value in _numbered_aliases(extras, 2):
            if key == reason_key:
                continue
            parsed = parse_duration(value)
            if parsed:
                seconds = parsed
                break

    case: dict = {
        "reason": reason or "No reason provided",
        "member": target,
    }
    if seconds:
        case["duration"] = f"{seconds}s"

    fallback = ActionExecutor.punishment_extras(case)
    fallback.setdefault("punishment.user", "N/A")
    fallback.setdefault("punishment.user.mention", "N/A")
    fallback.setdefault("punishment.duration", "permanent")
    return fallback


async def inject_global_variables(
    template: str,
    *,
    bot=None,
    member=None,
    target=None,
) -> tuple[str, dict[str, str]]:
    extras: dict[str, str] = {}

    if member is not None and ("{moderator" in template or "{author" in template):
        extras.update(moderator_extras(member))
        extras.update(author_extras(member))

    bot = bot or _infer_bot(member) or _infer_bot(target)
    if bot is not None:
        if member is not None and ("{economy." in template or "{econ." in template):
            extras.update(await economy_extras(bot, "economy", member.id))
        if target is not None and ("{target.economy." in template or "{target.econ." in template):
            extras.update(await economy_extras(bot, "target.economy", target.id))

    return template, extras
