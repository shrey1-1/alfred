# Copied from slug (https://github.com/slug-discord/slug), MIT License, Copyright (c) 2026 slug.
from __future__ import annotations

import json
import re

_EMBED_REF = re.compile(r"\{(?:embed|preset):([^{}:][^{}]*)\}")


async def fetch_embed_code(
    bot,
    guild_id: int,
    ref: str,
) -> str | None:
    ref = str(ref).strip()
    if not ref:
        return None
    payload = None
    if ref.isdigit():
        payload = await bot.db.fetchval(
            "SELECT payload FROM dashboard.embeds WHERE guild_id = $1 AND id = $2",
            guild_id,
            int(ref),
        )
    if payload is None:
        payload = await bot.db.fetchval(
            "SELECT payload FROM dashboard.embeds WHERE guild_id = $1 AND name = $2",
            guild_id,
            ref,
        )
    if not payload:
        return None
    try:
        data = json.loads(payload) if isinstance(payload, str) else payload
    except Exception:
        return payload if isinstance(payload, str) else None
    if isinstance(data, dict) and data.get("code"):
        return data["code"]
    return payload if isinstance(payload, str) else None


async def resolve_embed_references(
    bot,
    guild_id: int,
    text: str,
) -> str:
    if not text or ("{embed:" not in text and "{preset:" not in text):
        return text

    names = {match.group(1).strip() for match in _EMBED_REF.finditer(text)}
    if not names:
        return text

    resolved: dict[str, str] = {}
    for name in names:
        code = await fetch_embed_code(bot, guild_id, name)
        if code is not None:
            resolved[name] = code

    if not resolved:
        return text

    def _replace(match: re.Match) -> str:
        key = match.group(1).strip()
        return resolved.get(key, match.group(0))

    return _EMBED_REF.sub(_replace, text)
