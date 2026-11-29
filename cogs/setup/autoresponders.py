# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

import re
import json
import time
from datetime import datetime, timedelta, timezone

import discord
from discord.ui import View, Button

from bot.slug.compat import log
from bot.slug.parser.embeds import resolve_embed_references


_BUTTON_STYLES = {
    "primary": discord.ButtonStyle.primary,
    "success": discord.ButtonStyle.success,
    "danger": discord.ButtonStyle.danger,
    "secondary": discord.ButtonStyle.secondary,
    "link": discord.ButtonStyle.link,
}

_AR_CACHE: dict[int, tuple[float, list[dict]]] = {}
_AR_TTL = 30.0


async def _load_rows(
    bot,
    guild_id: int,
) -> list[dict]:
    now = time.monotonic()
    hit = _AR_CACHE.get(guild_id)
    if hit and (now - hit[0]) < _AR_TTL:
        return hit[1]
    rows = await bot.db.fetch(
        """SELECT * FROM public.autoresponders WHERE guild_id = $1 AND enabled = TRUE""",
        guild_id,
    )
    data = [dict(r) for r in rows]
    _AR_CACHE[guild_id] = (now, data)
    return data


def invalidate_cache(
    guild_id: int,
) -> None:
    _AR_CACHE.pop(guild_id, None)


def _matches(
    row: dict,
    content: str,
) -> bool:
    trigger = row["trigger"]
    mode = row["match_mode"]
    if not row["case_sensitive"]:
        haystack = content.lower()
        needle = trigger.lower()
    else:
        haystack = content
        needle = trigger
    if mode == "exact":
        return haystack.strip() == needle
    if mode == "contains":
        return needle in haystack
    if mode == "startswith":
        return haystack.startswith(needle)
    if mode == "endswith":
        return haystack.endswith(needle)
    if mode == "regex":
        try:
            flags = 0 if row["case_sensitive"] else re.IGNORECASE
            return bool(re.search(trigger, content, flags))
        except re.error:
            return False
    return False


def _scope_ok(
    row: dict,
    message: discord.Message,
) -> bool:
    cid = message.channel.id
    allowed_ch = list(row["allowed_channels"] or [])
    ignored_ch = list(row["ignored_channels"] or [])
    if allowed_ch and cid not in allowed_ch:
        return False
    if cid in ignored_ch:
        return False
    role_ids = {r.id for r in getattr(message.author, "roles", [])}
    allowed_r = list(row["allowed_roles"] or [])
    ignored_r = list(row["ignored_roles"] or [])
    if allowed_r and not role_ids.intersection(allowed_r):
        return False
    if ignored_r and role_ids.intersection(ignored_r):
        return False
    return True


async def _legacy_perms_ok(
    bot,
    message: discord.Message,
    trigger: str,
) -> bool:
    perms = await bot.db.fetch(
        "SELECT target_id, target_type, permission_type FROM public.autoresponder_permissions WHERE guild_id = $1 AND trigger = $2",
        message.guild.id,
        trigger,
    )
    if not perms:
        return True
    allow_list = [r for r in perms if r["permission_type"] == "allow"]
    deny_list = [r for r in perms if r["permission_type"] == "deny"]
    author_ids = {message.author.id, message.channel.id}
    author_ids.update(r.id for r in getattr(message.author, "roles", []))
    if allow_list and not any(r["target_id"] in author_ids for r in allow_list):
        return False
    if deny_list and any(r["target_id"] in author_ids for r in deny_list):
        return False
    return True


async def _cooldown_ok(
    bot,
    guild_id: int,
    ar_id: int,
    user_id: int,
    seconds: int,
) -> bool:
    if seconds <= 0:
        return True
    last = await bot.db.fetchval(
        "SELECT last_fired FROM public.autoresponder_cooldowns WHERE guild_id = $1 AND ar_id = $2 AND user_id = $3",
        guild_id,
        ar_id,
        user_id,
    )
    now = datetime.now(timezone.utc)
    if last and (now - last) < timedelta(seconds=seconds):
        return False
    await bot.db.execute(
        """INSERT INTO public.autoresponder_cooldowns (guild_id, ar_id, user_id, last_fired)
           VALUES ($1, $2, $3, $4)
           ON CONFLICT (guild_id, ar_id, user_id) DO UPDATE SET last_fired = EXCLUDED.last_fired""",
        guild_id,
        ar_id,
        user_id,
        now,
    )
    return True


def _build_embed(
    row: dict,
    message: discord.Message,
) -> discord.Embed | None:
    if not row["use_embed"]:
        return None
    title = _fmt(row["embed_title"], message)
    desc = _fmt(row["embed_description"], message)
    author = _fmt(row["embed_author"], message)
    footer = _fmt(row["embed_footer"], message)
    if not any([title, desc, author, footer, row["embed_thumbnail"], row["embed_image"]]):
        return None
    color = row["embed_color"] if row["embed_color"] is not None else 0x5865F2
    em = discord.Embed(title=title or None, description=desc or None, color=color)
    if author:
        em.set_author(name=author, icon_url=_fmt(row["embed_author_icon"], message) or None)
    if footer:
        em.set_footer(text=footer, icon_url=_fmt(row["embed_footer_icon"], message) or None)
    if row["embed_thumbnail"]:
        em.set_thumbnail(url=_fmt(row["embed_thumbnail"], message))
    if row["embed_image"]:
        em.set_image(url=_fmt(row["embed_image"], message))
    return em


def _fmt(
    text: str | None,
    message: discord.Message,
) -> str:
    if not text:
        return ""
    g = message.guild
    a = message.author
    repl = {
        "{user}": a.mention,
        "{user.name}": a.display_name,
        "{user.id}": str(a.id),
        "{user.avatar}": str(a.display_avatar.url) if hasattr(a, "display_avatar") else "",
        "{server}": g.name if g else "",
        "{server.name}": g.name if g else "",
        "{server.id}": str(g.id) if g else "",
        "{server.icon}": str(g.icon.url) if g and g.icon else "",
        "{channel}": message.channel.mention,
        "{channel.name}": getattr(message.channel, "name", ""),
        "{channel.id}": str(message.channel.id),
        "{message}": message.content,
        "{member.count}": str(g.member_count) if g else "0",
    }
    out = text
    for k, v in repl.items():
        out = out.replace(k, v)
    return out


def _build_view(
    row: dict,
) -> View | None:
    raw = row["buttons"]
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except Exception:
            return None
    if not raw:
        return None
    view = View(timeout=None)
    for b in raw:
        style = _BUTTON_STYLES.get(
            str(b.get("style", "primary")).lower(), discord.ButtonStyle.primary
        )
        kwargs = {"label": b.get("label") or "Button", "style": style}
        emoji = b.get("emoji")
        if emoji:
            kwargs["emoji"] = emoji
        if style == discord.ButtonStyle.link:
            url = b.get("url")
            if not url:
                continue
            kwargs["url"] = url
        else:
            kwargs["custom_id"] = f"ar:{row['id']}:{b.get('label')}"
        try:
            view.add_item(Button(**kwargs))
        except Exception:
            continue
    return view if view.children else None


async def _handle_autoresponders(
    bot,
    message: discord.Message,
) -> None:
    rows = await _load_rows(bot, message.guild.id)
    if not rows:
        return

    for row in rows:
        if not _matches(row, message.content):
            continue
        if row["require_attachment"] and not message.attachments:
            continue
        if not _scope_ok(row, message):
            continue
        if not await _legacy_perms_ok(bot, message, row["trigger"]):
            continue
        if row["max_uses"] and row["uses_count"] >= row["max_uses"]:
            continue
        if not await _cooldown_ok(
            bot,
            message.guild.id,
            row["id"],
            message.author.id,
            int(row["cooldown_seconds"] or 0),
        ):
            continue

        await _dispatch(bot, message, row)
        break


async def _dispatch(
    bot,
    message: discord.Message,
    row: dict,
) -> None:
    try:
        sent_msg = None
        raw_resp = row.get("response") or ""
        resp_is_script = "{embed}" in raw_resp or "{container" in raw_resp or "{content" in raw_resp
        content = None if resp_is_script else (_fmt(raw_resp, message) or None)
        embed = _build_embed(row, message)
        view = _build_view(row)
        parsed = None

        template = row.get("embed_template") or ""
        if not template.strip() and resp_is_script:
            template = raw_resp

        async def _deliver(
            content: str | None,
            embeds: list[discord.Embed] | None,
            view: View | None,
        ) -> discord.Message:
            if row["dm"]:
                return await message.author.send(content=content, embeds=embeds, view=view)
            if row["reply"]:
                return await message.reply(
                    content=content,
                    embeds=embeds,
                    view=view,
                    mention_author=row["mention_author"],
                )
            return await message.channel.send(content=content, embeds=embeds, view=view)

        template = await resolve_embed_references(bot, message.guild.id, template)
        if template and (
            "{embed}" in template or "{container" in template or "{content" in template
        ):
            from bot.slug.parser.parser import EmbedParser
            from bot.slug.parser.TagScript.executor import ActionExecutor

            class _Ctx:
                def __init__(self, member, channel, _bot):
                    self.author = member
                    self.guild = member.guild
                    self.channel = channel
                    self.bot = _bot

            script = ActionExecutor._replace_placeholders(
                template, _Ctx(message.author, message.channel, bot)
            )
            parser = EmbedParser()
            parsed = parser.parse(script)
            embeds = parsed.embeds or ([embed] if embed else None)
            t_view = parsed.layout_view or parsed.view or view
            t_content = parsed.content or content
            if parsed.layout_view and not parsed.embeds:
                t_content = None
            sent_msg = await _deliver(t_content, embeds, t_view)
        else:
            embeds = [embed] if embed else None
            sent_msg = await _deliver(content, embeds, view)

        if sent_msg is None:
            return

        if row["delete_after"]:
            try:
                await sent_msg.delete(delay=int(row["delete_after"]))
            except discord.HTTPException:
                pass
        if row["delete_trigger"]:
            try:
                await message.delete()
            except discord.HTTPException:
                pass

        reactions = list(row["reactions"] or [])
        if parsed is not None and getattr(parsed, "reactions", None):
            reactions = list(parsed.reactions) + reactions
        for emoji in reactions:
            try:
                await sent_msg.add_reaction(emoji)
            except discord.HTTPException:
                pass

        row["uses_count"] = int(row["uses_count"] or 0) + 1

    except discord.Forbidden:
        pass
    except Exception:
        log.exception(
            "Autoresponder failed for id=%s trigger=%r", row.get("id"), row.get("trigger")
        )
