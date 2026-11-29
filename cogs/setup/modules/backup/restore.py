# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

from bot.net import public_session

import asyncio
import io
import logging
from typing import Optional

import aiohttp
import discord

from .state import RestoreProgress


log = logging.getLogger(__name__)


CHANNEL_TYPE_TEXT = 0
CHANNEL_TYPE_VOICE = 2
CHANNEL_TYPE_CATEGORY = 4
CHANNEL_TYPE_NEWS = 5
CHANNEL_TYPE_STAGE = 13
CHANNEL_TYPE_FORUM = 15


def _build_overwrites_for_payload(
    raw: list[dict],
    role_remap: dict[int, int],
    guild: discord.Guild,
) -> dict:
    result: dict = {}
    for ow in raw:
        if ow["target_type"] != "role":
            continue
        orig = ow["target_orig"]
        new_role_id = role_remap.get(orig, orig)
        role = guild.get_role(new_role_id)
        if role is None:
            continue
        allow = discord.Permissions(ow["allow"])
        deny = discord.Permissions(ow["deny"])
        result[role] = discord.PermissionOverwrite.from_pair(allow, deny)
    return result


async def _wipe_existing(
    guild: discord.Guild,
    keep_channel_id: Optional[int],
    progress: RestoreProgress,
    selected_components: list[str],
) -> None:
    wipe_channels = bool({"channels", "categories"} & set(selected_components))
    wipe_roles = "roles" in selected_components

    if wipe_channels:
        deleted_ch = 0
        failed_ch = 0
        non_cat = [c for c in guild.channels if not isinstance(c, discord.CategoryChannel)]
        cats = [c for c in guild.channels if isinstance(c, discord.CategoryChannel)]
        for ch in non_cat + cats:
            if ch.id == keep_channel_id:
                continue
            try:
                await ch.delete(reason="Backup restore wipe")
                deleted_ch += 1
            except discord.HTTPException as exc:
                failed_ch += 1
                progress.warn(f"could not delete channel {ch.name}: {exc}")
        if failed_ch:
            progress.warn(
                f"wipe: deleted {deleted_ch} channels, {failed_ch} failed (likely community-required, disable community first)"
            )

    if wipe_roles:
        me = guild.me
        bot_top = me.top_role.position if me and me.top_role else 0
        above_bot_roles = [
            r for r in guild.roles if not r.is_default() and not r.managed and r.position >= bot_top
        ]
        if above_bot_roles:
            names = ", ".join(r.name for r in above_bot_roles[:8])
            progress.warn(
                f"{len(above_bot_roles)} role(s) sit at or above bot's top role and won't be wiped/repositioned: {names}. "
                f"Move bot's role to top of hierarchy in this server, then re-run for a clean restore."
            )
        deleted_r = 0
        failed_r = 0
        for role in list(guild.roles):
            if role.is_default() or role.managed:
                continue
            if role.position >= bot_top:
                continue
            try:
                await role.delete(reason="Backup restore wipe")
                deleted_r += 1
            except discord.HTTPException as exc:
                failed_r += 1
                progress.warn(f"could not delete role {role.name}: {exc}")
        if failed_r:
            progress.warn(f"wipe: deleted {deleted_r} roles, {failed_r} failed")


async def _restore_settings(
    guild: discord.Guild,
    settings: dict,
    progress: RestoreProgress,
) -> None:
    progress.bump(
        phase="settings",
        item="guild metadata",
        next_phase="roles",
    )
    kwargs = {}
    if settings.get("name"):
        kwargs["name"] = settings["name"]
    if "description" in settings:
        kwargs["description"] = settings["description"] or None

    icon_url = settings.get("icon_url")
    if icon_url:
        data = await _download(icon_url)
        if data is not None:
            kwargs["icon"] = data
        else:
            progress.warn("could not download icon")

    banner_url = settings.get("banner_url")
    if banner_url and "BANNER" in guild.features:
        data = await _download(banner_url)
        if data is not None:
            kwargs["banner"] = data

    try:
        if kwargs:
            await guild.edit(reason="Backup restore", **kwargs)
    except discord.HTTPException as exc:
        progress.warn(f"settings edit failed: {exc}")


async def _restore_roles(
    guild: discord.Guild,
    roles_payload: list[dict],
    progress: RestoreProgress,
) -> dict[int, int]:
    remap: dict[int, int] = {}
    existing_by_name = {r.name: r for r in guild.roles}

    for entry in reversed(roles_payload):
        progress.bump(
            phase="roles",
            item=entry["name"],
            next_phase="categories",
        )

        if entry.get("is_default"):
            existing = guild.default_role
            remap[entry["orig_id"]] = existing.id
            try:
                await existing.edit(
                    permissions=discord.Permissions(entry["permissions"]),
                    reason="Backup restore",
                )
            except discord.HTTPException as exc:
                progress.warn(f"could not edit @everyone: {exc}")
            continue

        if entry.get("managed"):
            existing = existing_by_name.get(entry["name"])
            if existing is not None:
                remap[entry["orig_id"]] = existing.id
            continue

        existing = existing_by_name.get(entry["name"])
        if existing is not None:
            remap[entry["orig_id"]] = existing.id
            try:
                await existing.edit(
                    permissions=discord.Permissions(entry["permissions"]),
                    color=discord.Color(entry["color"]),
                    hoist=entry["hoist"],
                    mentionable=entry["mentionable"],
                    reason="Backup restore",
                )
            except discord.HTTPException as exc:
                progress.warn(f"could not edit role {entry['name']}: {exc}")
            continue

        try:
            new_role = await guild.create_role(
                name=entry["name"],
                permissions=discord.Permissions(entry["permissions"]),
                color=discord.Color(entry["color"]),
                hoist=entry["hoist"],
                mentionable=entry["mentionable"],
                reason="Backup restore",
            )
            remap[entry["orig_id"]] = new_role.id
        except discord.HTTPException as exc:
            progress.warn(f"failed to create role {entry['name']}: {exc}")

    return remap


async def _reposition_roles(
    guild: discord.Guild,
    roles_payload: list[dict],
    remap: dict[int, int],
    progress: RestoreProgress,
) -> None:
    me = guild.me
    if me is None or me.top_role is None:
        return
    bot_top = me.top_role.position
    if bot_top <= 1:
        return

    entries: list[tuple[int, discord.Role]] = []
    for entry in roles_payload:
        if entry.get("is_default") or entry.get("managed"):
            continue
        new_id = remap.get(entry["orig_id"])
        if new_id is None:
            continue
        role = guild.get_role(new_id)
        if role is None or role.managed or role.is_default():
            continue
        if role.position >= bot_top:
            continue
        entries.append((entry.get("position") or 0, role))

    entries.sort(key=lambda e: -e[0])

    positions: dict[discord.Role, int] = {}
    next_pos = bot_top - 1
    for _, role in entries:
        if next_pos <= 0:
            break
        positions[role] = next_pos
        next_pos -= 1

    if not positions:
        return

    try:
        await guild.edit_role_positions(
            positions=positions,
            reason="Backup restore: arrange roles below bot",
        )
    except discord.HTTPException as exc:
        progress.warn(f"could not reorder roles: {exc}")


async def _restore_categories(
    guild: discord.Guild,
    categories_payload: list[dict],
    role_remap: dict[int, int],
    progress: RestoreProgress,
) -> dict[int, int]:
    cat_remap: dict[int, int] = {}
    existing_by_name = {c.name: c for c in guild.categories}

    for entry in categories_payload:
        progress.bump(
            phase="categories",
            item=entry["name"],
            next_phase="channels",
        )

        overwrites = _build_overwrites_for_payload(
            entry.get("overwrites", []),
            role_remap,
            guild,
        )

        existing = existing_by_name.get(entry["name"])
        if existing is not None:
            cat_remap[entry["orig_id"]] = existing.id
            try:
                if overwrites:
                    await existing.edit(overwrites=overwrites, reason="Backup restore")
            except discord.HTTPException as exc:
                progress.warn(f"could not edit category {entry['name']}: {exc}")
            continue

        try:
            new_cat = await guild.create_category(
                name=entry["name"],
                overwrites=overwrites,
                reason="Backup restore",
            )
            cat_remap[entry["orig_id"]] = new_cat.id
        except discord.HTTPException as exc:
            progress.warn(f"failed to create category {entry['name']}: {exc}")

    return cat_remap


async def _restore_channels(
    guild: discord.Guild,
    channels_payload: list[dict],
    role_remap: dict[int, int],
    cat_remap: dict[int, int],
    progress: RestoreProgress,
) -> None:
    existing_by_name = {ch.name: ch for ch in guild.channels}

    for entry in channels_payload:
        progress.bump(
            phase="channels",
            item=entry["name"],
            next_phase="emojis",
        )

        overwrites = _build_overwrites_for_payload(
            entry.get("overwrites", []),
            role_remap,
            guild,
        )

        parent_id = entry.get("category_orig")
        parent = None
        if parent_id is not None:
            parent = guild.get_channel(cat_remap.get(parent_id, parent_id))
            if not isinstance(parent, discord.CategoryChannel):
                parent = None

        type_id = entry.get("type")

        existing = existing_by_name.get(entry["name"])
        if existing is not None and not isinstance(existing, discord.CategoryChannel):
            try:
                edit_kwargs: dict = {"reason": "Backup restore"}
                if overwrites:
                    edit_kwargs["overwrites"] = overwrites
                if parent is not None:
                    edit_kwargs["category"] = parent
                if isinstance(existing, discord.TextChannel) and "topic" in entry:
                    edit_kwargs["topic"] = entry.get("topic")
                    if "slowmode" in entry:
                        edit_kwargs["slowmode_delay"] = entry.get("slowmode") or 0
                    if "nsfw" in entry:
                        edit_kwargs["nsfw"] = bool(entry.get("nsfw"))
                if isinstance(existing, discord.VoiceChannel):
                    if "bitrate" in entry:
                        raw = entry.get("bitrate") or existing.bitrate
                        edit_kwargs["bitrate"] = min(raw, guild.bitrate_limit)
                    if "user_limit" in entry:
                        edit_kwargs["user_limit"] = entry.get("user_limit") or 0
                await existing.edit(**edit_kwargs)
            except discord.HTTPException as exc:
                progress.warn(f"could not edit channel {entry['name']}: {exc}")
            continue

        try:
            if type_id == CHANNEL_TYPE_TEXT or type_id == CHANNEL_TYPE_NEWS:
                await guild.create_text_channel(
                    name=entry["name"],
                    category=parent,
                    overwrites=overwrites,
                    topic=entry.get("topic") or None,
                    slowmode_delay=entry.get("slowmode") or 0,
                    nsfw=bool(entry.get("nsfw")),
                    reason="Backup restore",
                )
            elif type_id == CHANNEL_TYPE_VOICE:
                raw_bitrate = entry.get("bitrate") or 64000
                await guild.create_voice_channel(
                    name=entry["name"],
                    category=parent,
                    overwrites=overwrites,
                    bitrate=min(raw_bitrate, guild.bitrate_limit),
                    user_limit=entry.get("user_limit") or 0,
                    reason="Backup restore",
                )
            elif type_id == CHANNEL_TYPE_STAGE:
                if "STAGE" not in guild.features:
                    progress.warn(
                        f"cannot create stage channel {entry['name']}: "
                        f"server does not have Stage feature enabled"
                    )
                    continue
                await guild.create_stage_channel(
                    name=entry["name"],
                    category=parent,
                    overwrites=overwrites,
                    reason="Backup restore",
                )
            elif type_id == CHANNEL_TYPE_FORUM:
                await guild.create_forum(
                    name=entry["name"],
                    category=parent,
                    overwrites=overwrites,
                    topic=entry.get("topic") or None,
                    reason="Backup restore",
                )
            else:
                progress.warn(f"unsupported channel type {type_id} for {entry['name']}")
        except discord.HTTPException as exc:
            progress.warn(f"failed to create channel {entry['name']}: {exc}")


async def _download(
    url: str,
) -> Optional[bytes]:
    try:
        async with public_session() as session:  # Alfred: public URLs only
            async with session.get(url, timeout=aiohttp.ClientTimeout(total=20)) as resp:
                if resp.status != 200:
                    return None
                return await resp.read()
    except Exception:
        return None


async def _restore_emojis(
    guild: discord.Guild,
    emojis_payload: list[dict],
    progress: RestoreProgress,
) -> None:
    existing = {e.name for e in guild.emojis}
    for entry in emojis_payload:
        progress.bump(
            phase="emojis",
            item=entry["name"],
            next_phase="stickers",
        )
        if entry["name"] in existing:
            continue
        data = await _download(entry["url"])
        if data is None:
            progress.warn(f"could not download emoji {entry['name']}")
            continue
        try:
            await guild.create_custom_emoji(
                name=entry["name"],
                image=data,
                reason="Backup restore",
            )
        except discord.HTTPException as exc:
            progress.warn(f"failed to upload emoji {entry['name']}: {exc}")


async def _restore_stickers(
    guild: discord.Guild,
    stickers_payload: list[dict],
    progress: RestoreProgress,
) -> None:
    existing = {s.name for s in guild.stickers}
    for entry in stickers_payload:
        progress.bump(
            phase="stickers",
            item=entry["name"],
            next_phase="done",
        )
        if entry["name"] in existing:
            continue
        data = await _download(entry["url"])
        if data is None:
            progress.warn(f"could not download sticker {entry['name']}")
            continue
        try:
            await guild.create_sticker(
                name=entry["name"],
                description=entry.get("description") or "",
                emoji=entry.get("emoji") or "❓",
                file=discord.File(fp=io.BytesIO(data), filename=f"{entry['name']}.png"),
                reason="Backup restore",
            )
        except discord.HTTPException as exc:
            progress.warn(f"failed to upload sticker {entry['name']}: {exc}")


def check_role_hierarchy(guild: discord.Guild) -> Optional[str]:
    me = guild.me
    if not me or not me.top_role:
        return None
    bot_top_pos = me.top_role.position
    above = [
        r for r in guild.roles if not r.is_default() and not r.managed and r.position > bot_top_pos
    ]
    if not above:
        return None
    names = ", ".join(r.name for r in above[:8])
    return (
        f"Bot's top role must be at the top of the role hierarchy to restore. "
        f"{len(above)} role(s) sit above it: **{names}**. "
        f"Move the bot's role to the highest position and try again."
    )


async def run_restore(
    guild: discord.Guild,
    payload: dict,
    selected_components: list[str],
    progress: RestoreProgress,
    *,
    wipe_first: bool = True,
    keep_channel_id: Optional[int] = None,
) -> None:
    """Drive the restore. Updates `progress` as it goes so the status command can read it."""
    try:
        if wipe_first:
            progress.current_phase = "wipe"
            progress.current_item = "deleting existing channels and roles"
            await _wipe_existing(guild, keep_channel_id, progress, selected_components)

        if "settings" in selected_components and "settings" in payload:
            await _restore_settings(guild, payload["settings"], progress)

        role_remap: dict[int, int] = {}
        if "roles" in selected_components and "roles" in payload:
            role_remap = await _restore_roles(guild, payload["roles"], progress)
            await _reposition_roles(guild, payload["roles"], role_remap, progress)

        cat_remap: dict[int, int] = {}
        if "categories" in selected_components and "categories" in payload:
            cat_remap = await _restore_categories(
                guild, payload["categories"], role_remap, progress
            )

        if "channels" in selected_components and "channels" in payload:
            await _restore_channels(guild, payload["channels"], role_remap, cat_remap, progress)

        if "emojis" in selected_components and "emojis" in payload:
            await _restore_emojis(guild, payload["emojis"], progress)

        if "stickers" in selected_components and "stickers" in payload:
            await _restore_stickers(guild, payload["stickers"], progress)

        progress.current_phase = "done"
        progress.current_item = ""
        progress.next_phase = ""
        progress.finished = True
    except asyncio.CancelledError:
        progress.failed = True
        progress.error = "Restore was cancelled."
        raise
    except Exception as exc:
        log.exception("backup restore crashed")
        progress.failed = True
        progress.error = str(exc)
