# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

import re
from dataclasses import dataclass, field

import discord

from bot.slug.compat import log
from bot.slug.compat import DISCORD_USER_MENTION

_DIRECTIVE_RE = re.compile(
    r"\{(delete|silent|respond|dm|cooldown|nohierarchy)(?::\s*([^{}]*?))?\s*\}",
    re.IGNORECASE,
)
_CHANNEL_MENTION_RE = re.compile(r"<#(\d+)>")
_ARG_REF_RE = re.compile(r"\(([^()]+)\)")

_MAX_ATTACHMENT_BYTES = 8 * 1024 * 1024


@dataclass
class OutputOptions:
    delete_trigger: bool = False
    silent: bool = False
    respond_to: str | None = None
    dm_to: str | None = None
    cooldown: int | None = None
    no_hierarchy: bool = False
    directives: list[str] = field(default_factory=list)

    @property
    def redirected(self) -> bool:
        return bool(self.respond_to or self.dm_to)


def extract_directives(script: str) -> tuple[str, OutputOptions]:
    from bot.slug.customcommand.actions import parse_duration

    options = OutputOptions()

    def _strip(m: re.Match) -> str:
        name = m.group(1).lower()
        value = (m.group(2) or "").strip()
        options.directives.append(name)
        if name == "delete":
            options.delete_trigger = True
        elif name == "silent":
            options.silent = True
        elif name == "respond":
            if value:
                options.respond_to = value
        elif name == "dm":
            options.dm_to = value or "self"
        elif name == "cooldown":
            options.cooldown = parse_duration(value)
        elif name == "nohierarchy":
            options.no_hierarchy = True
        return ""

    return _DIRECTIVE_RE.sub(_strip, script), options


def resolve_directive_refs(
    value: str | None,
    values: dict[str, str],
) -> str | None:
    if not value:
        return value

    def _sub(m: re.Match) -> str:
        key = m.group(1).strip()
        return values.get(key, m.group(0))

    return _ARG_REF_RE.sub(_sub, value)


def resolve_channel(
    guild: discord.Guild,
    token: str,
) -> "discord.abc.Messageable | None":
    token = token.strip()
    if not token:
        return None
    match = _CHANNEL_MENTION_RE.match(token)
    if match:
        return guild.get_channel(int(match.group(1)))
    if token.isdigit():
        return guild.get_channel(int(token))
    name = token.lstrip("#").lower()
    return discord.utils.find(lambda c: c.name.lower() == name, guild.text_channels)


def resolve_dm_target(
    guild: discord.Guild,
    author: discord.Member,
    token: str,
) -> "discord.Member | None":
    token = (token or "").strip().lower()
    if token in ("", "user", "self", "author"):
        return author
    match = DISCORD_USER_MENTION.match(token)
    if match:
        return guild.get_member(int(match.group(1)))
    if token.isdigit():
        return guild.get_member(int(token))
    return discord.utils.find(
        lambda m: m.name.lower() == token or m.display_name.lower() == token,
        guild.members,
    )


async def cooldown_remaining(
    bot,
    guild_id: int,
    name: str,
    user_id: int,
) -> int:
    redis = getattr(bot, "redis", None)
    if redis is None:
        return 0
    try:
        ttl = await redis.ttl(f"cc:cd:{guild_id}:{name}:{user_id}")
    except Exception:
        return 0
    return ttl if ttl and ttl > 0 else 0


async def set_cooldown(
    bot,
    guild_id: int,
    name: str,
    user_id: int,
    seconds: int,
) -> None:
    redis = getattr(bot, "redis", None)
    if redis is None or seconds <= 0:
        return
    try:
        await redis.set(f"cc:cd:{guild_id}:{name}:{user_id}", "1", ex=seconds)
    except Exception:
        pass


async def build_files(urls: list[str]) -> list[discord.File]:
    if not urls:
        return []

    import io

    import aiohttp

    files: list[discord.File] = []
    try:
        from bot.net import public_session  # Alfred: blocks internal addresses

        async with public_session() as session:
            for url in urls[:10]:
                if not url.startswith(("http://", "https://")):
                    continue
                try:
                    async with session.get(url) as resp:
                        if resp.status != 200:
                            continue
                        length = resp.content_length or 0
                        if length > _MAX_ATTACHMENT_BYTES:
                            continue
                        data = await resp.content.read(_MAX_ATTACHMENT_BYTES + 1)
                        if len(data) > _MAX_ATTACHMENT_BYTES:
                            continue
                except Exception:
                    continue
                filename = url.rsplit("/", 1)[-1].split("?")[0] or "attachment"
                files.append(discord.File(io.BytesIO(data), filename=filename[:100]))
    except Exception:
        log.exception("Custom command attachment fetch failed")
    return files


async def apply_reactions(
    message: "discord.Message | None",
    emojis: list[str],
) -> None:
    if message is None:
        return
    for emoji in emojis[:20]:
        try:
            await message.add_reaction(emoji.strip())
        except (discord.HTTPException, TypeError, ValueError):
            continue


async def create_thread(
    message: "discord.Message | None",
    name: str,
) -> None:
    if message is None or not name:
        return
    try:
        await message.create_thread(name=name[:100])
    except (discord.HTTPException, AttributeError):
        pass


async def apply_role_actions(
    ctx,
    extra_actions: list[dict],
) -> list[str]:
    notices: list[str] = []
    member = ctx.author
    guild = ctx.guild
    if not isinstance(member, discord.Member) or guild is None:
        return notices

    for action in extra_actions:
        kind = action.get("type")
        if kind not in ("role", "add_role", "remove_role"):
            continue
        data = action.get("data") or {}
        raw = data.get("ids") or data.get("id") or ""
        role_ids = [part.strip() for part in str(raw).split(",") if part.strip().isdigit()]
        for role_id in role_ids:
            role = guild.get_role(int(role_id))
            if role is None:
                continue
            if role.permissions.administrator or not role.is_assignable():
                notices.append(f"can't manage the role **{role.name}**.")
                continue
            has_role = role in member.roles
            try:
                if kind == "add_role" or (kind == "role" and not has_role):
                    if not has_role:
                        await member.add_roles(role, reason="Custom command")
                elif kind == "remove_role" or (kind == "role" and has_role):
                    if has_role:
                        await member.remove_roles(role, reason="Custom command")
            except discord.Forbidden:
                notices.append("I don't have permission to manage that role.")
            except discord.HTTPException:
                notices.append(f"failed to update the role **{role.name}**.")
    return notices


async def delete_trigger(ctx) -> None:
    try:
        await ctx.message.delete()
    except (discord.HTTPException, AttributeError):
        pass
