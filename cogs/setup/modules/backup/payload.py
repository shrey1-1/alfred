# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

import discord
from typing import Iterable


PAYLOAD_VERSION = 1

ALL_COMPONENTS = (
    "roles",
    "categories",
    "channels",
    "overwrites",
    "emojis",
    "stickers",
    "settings",
)


def _hash(
    asset,
) -> str | None:
    if asset is None:
        return None
    key = getattr(asset, "key", None)
    return str(key) if key else None


def _serialize_overwrites(
    target,
) -> list[dict]:
    overwrites: list[dict] = []
    for principal, perms in target.overwrites.items():
        allow, deny = perms.pair()
        overwrites.append(
            {
                "target_orig": principal.id,
                "target_type": "role" if isinstance(principal, discord.Role) else "member",
                "allow": int(allow.value),
                "deny": int(deny.value),
            }
        )
    return overwrites


def _serialize_role(
    role: discord.Role,
) -> dict:
    return {
        "orig_id": role.id,
        "name": role.name,
        "color": int(role.color.value),
        "hoist": role.hoist,
        "mentionable": role.mentionable,
        "permissions": int(role.permissions.value),
        "position": role.position,
        "icon_hash": _hash(role.icon),
        "unicode_emoji": role.unicode_emoji,
        "is_default": role.is_default(),
        "managed": role.managed,
    }


def _serialize_channel(
    ch: discord.abc.GuildChannel,
    include_overwrites: bool,
) -> dict:
    base = {
        "orig_id": ch.id,
        "name": ch.name,
        "type": int(ch.type.value),
        "position": ch.position,
        "category_orig": ch.category_id,
    }
    if include_overwrites:
        base["overwrites"] = _serialize_overwrites(ch)

    if isinstance(ch, discord.TextChannel):
        base.update(
            {
                "topic": ch.topic,
                "slowmode": ch.slowmode_delay,
                "nsfw": ch.nsfw,
                "default_archive_duration": ch.default_auto_archive_duration,
            }
        )
    elif isinstance(ch, discord.VoiceChannel):
        base.update(
            {
                "bitrate": ch.bitrate,
                "user_limit": ch.user_limit,
                "rtc_region": str(ch.rtc_region) if ch.rtc_region else None,
                "video_quality_mode": int(ch.video_quality_mode.value)
                if ch.video_quality_mode
                else None,
                "nsfw": ch.nsfw,
            }
        )
    elif isinstance(ch, discord.ForumChannel):
        base.update(
            {
                "topic": ch.topic,
                "nsfw": ch.nsfw,
                "default_archive_duration": ch.default_auto_archive_duration,
                "available_tags": [
                    {
                        "name": t.name,
                        "moderated": t.moderated,
                        "emoji": str(t.emoji) if t.emoji else None,
                    }
                    for t in (ch.available_tags or [])
                ],
            }
        )
    elif isinstance(ch, discord.StageChannel):
        base.update(
            {
                "bitrate": ch.bitrate,
                "user_limit": ch.user_limit,
                "rtc_region": str(ch.rtc_region) if ch.rtc_region else None,
            }
        )
    return base


def _serialize_category(
    cat: discord.CategoryChannel,
    include_overwrites: bool,
) -> dict:
    return {
        "orig_id": cat.id,
        "name": cat.name,
        "position": cat.position,
        "nsfw": cat.nsfw,
        "overwrites": _serialize_overwrites(cat) if include_overwrites else [],
    }


def _serialize_emoji(
    em: discord.Emoji,
) -> dict:
    return {
        "name": em.name,
        "url": str(em.url),
        "role_orig_ids": [r.id for r in em.roles],
        "animated": em.animated,
    }


def _serialize_sticker(
    st: discord.GuildSticker,
) -> dict:
    return {
        "name": st.name,
        "description": st.description,
        "emoji": st.emoji,
        "url": str(st.url),
        "format_type": int(st.format.value),
    }


def _asset_url(
    asset,
) -> str | None:
    if asset is None:
        return None
    try:
        return str(asset.url)
    except Exception:
        return None


def _serialize_settings(
    guild: discord.Guild,
) -> dict:
    return {
        "name": guild.name,
        "description": guild.description,
        "icon_url": _asset_url(guild.icon),
        "banner_url": _asset_url(guild.banner),
        "splash_url": _asset_url(guild.splash),
        "discovery_splash_url": _asset_url(guild.discovery_splash),
        "verification_level": int(guild.verification_level.value),
        "explicit_content_filter": int(guild.explicit_content_filter.value),
        "default_notifications": int(guild.default_notifications.value),
        "afk_channel_id": guild.afk_channel.id if guild.afk_channel else None,
        "afk_timeout": guild.afk_timeout,
        "system_channel_id": guild.system_channel.id if guild.system_channel else None,
        "system_channel_flags": int(guild.system_channel_flags.value),
        "rules_channel_id": guild.rules_channel.id if guild.rules_channel else None,
        "public_updates_channel_id": guild.public_updates_channel.id
        if guild.public_updates_channel
        else None,
        "premium_progress_bar_enabled": guild.premium_progress_bar_enabled,
        "preferred_locale": str(guild.preferred_locale),
        "vanity_url_code": guild.vanity_url_code,
    }


def build_payload(
    guild: discord.Guild,
    components: Iterable[str],
) -> dict:
    selected = set(components)
    include_overwrites = "overwrites" in selected

    payload: dict = {"version": PAYLOAD_VERSION}

    if "settings" in selected:
        payload["settings"] = _serialize_settings(guild)

    if "roles" in selected:
        payload["roles"] = [
            _serialize_role(r) for r in sorted(guild.roles, key=lambda r: r.position)
        ]

    if "categories" in selected:
        payload["categories"] = [
            _serialize_category(c, include_overwrites)
            for c in sorted(guild.categories, key=lambda c: c.position)
        ]

    if "channels" in selected:
        non_category = [ch for ch in guild.channels if not isinstance(ch, discord.CategoryChannel)]
        payload["channels"] = [
            _serialize_channel(ch, include_overwrites)
            for ch in sorted(non_category, key=lambda c: (c.category_id or 0, c.position))
        ]

    if "emojis" in selected:
        payload["emojis"] = [_serialize_emoji(e) for e in guild.emojis]

    if "stickers" in selected:
        payload["stickers"] = [_serialize_sticker(s) for s in guild.stickers]

    return payload


def estimate_total_steps(
    payload: dict,
) -> int:
    """Used to drive RestoreProgress.total_steps in the status command."""
    total = 0
    if "settings" in payload:
        total += 1
    total += len(payload.get("roles", []))
    total += len(payload.get("categories", []))
    total += len(payload.get("channels", []))
    total += len(payload.get("emojis", []))
    total += len(payload.get("stickers", []))
    return max(1, total)
