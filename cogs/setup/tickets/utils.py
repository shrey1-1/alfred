# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

import asyncio
import datetime
import io
import json
import os
import re
import uuid
from typing import TYPE_CHECKING

import discord

from bot.slug.compat import log
from bot.slug.compat import resolve_locale, tr
from bot.slug.compat import COLORS

if TYPE_CHECKING:
    from bot.slug.compat import Slug

_create_locks: dict[tuple[int, int], asyncio.Lock] = {}
_close_locks: dict[int, asyncio.Lock] = {}


def attach_template_links(view, response) -> None:
    source = getattr(response, "layout_view", None) or getattr(response, "view", None)
    if source is None or view is None:
        return

    try:
        children = list(source.walk_children())
    except AttributeError:
        children = list(getattr(source, "children", []))

    for child in children:
        if not isinstance(child, discord.ui.Button):
            continue
        if child.style is not discord.ButtonStyle.link or not child.url:
            continue
        try:
            view.add_item(
                discord.ui.Button(
                    style=discord.ButtonStyle.link,
                    label=child.label,
                    url=child.url,
                    emoji=child.emoji,
                    disabled=child.disabled,
                )
            )
        except ValueError:
            break


def participant_overwrite(**extra) -> discord.PermissionOverwrite:
    perms = dict(
        view_channel=True,
        send_messages=True,
        read_message_history=True,
        attach_files=True,
        embed_links=True,
        add_reactions=True,
        use_external_emojis=True,
        use_external_stickers=True,
    )
    perms.update(extra)
    return discord.PermissionOverwrite(**perms)


def build_ticket_extras(
    *,
    ticket_row=None,
    channel: "discord.TextChannel | None" = None,
    creator: "discord.Member | None" = None,
    topic_row=None,
    closer: "discord.Member | None" = None,
    claimer: "discord.Member | None" = None,
    transcript_url: str | None = None,
) -> dict:
    extras: dict = {}

    def _member(prefix: str, m: "discord.Member") -> None:
        extras[f"{prefix}"] = m.mention
        extras[f"{prefix}.mention"] = m.mention
        extras[f"{prefix}.name"] = m.name
        extras[f"{prefix}.display_name"] = m.display_name
        extras[f"{prefix}.id"] = str(m.id)
        extras[f"{prefix}.full"] = str(m)
        extras[f"{prefix}.tag"] = str(m)
        extras[f"{prefix}.avatar"] = m.display_avatar.url
        extras[f"{prefix}.display_avatar"] = m.display_avatar.url
        extras[f"{prefix}.bot"] = "yes" if m.bot else "no"
        if hasattr(m, "joined_at") and m.joined_at:
            extras[f"{prefix}.joined_at"] = discord.utils.format_dt(m.joined_at)
            extras[f"{prefix}.joined_at_timestamp"] = str(int(m.joined_at.timestamp()))
        if m.created_at:
            extras[f"{prefix}.created_at"] = discord.utils.format_dt(m.created_at)
            extras[f"{prefix}.created_at_timestamp"] = str(int(m.created_at.timestamp()))
        if hasattr(m, "color"):
            extras[f"{prefix}.color"] = str(m.color)
        if hasattr(m, "top_role"):
            extras[f"{prefix}.top_role"] = m.top_role.mention if m.top_role else ""
        if hasattr(m, "roles"):
            role_mentions = [r.mention for r in m.roles if r.name != "@everyone"]
            extras[f"{prefix}.role_list"] = ", ".join(role_mentions)
            extras[f"{prefix}.role_count"] = str(len(role_mentions))

    if channel:
        extras["ticket.channel"] = channel.mention
        extras["ticket.channel.mention"] = channel.mention
        extras["ticket.channel.name"] = channel.name
        extras["ticket.channel.id"] = str(channel.id)

    if ticket_row:
        extras["ticket.id"] = str(ticket_row.get("channel_id", ""))
        extras["ticket.status"] = ticket_row.get("status", "open")
        extras["ticket.priority"] = ticket_row.get("priority") or "none"
        if ticket_row.get("opened_at"):
            extras["ticket.opened_at"] = discord.utils.format_dt(ticket_row["opened_at"])
            extras["ticket.opened_at.raw"] = str(int(ticket_row["opened_at"].timestamp()))
            extras["ticket.opened_at.short"] = discord.utils.format_dt(
                ticket_row["opened_at"], style="d"
            )
        if ticket_row.get("closed_at"):
            extras["ticket.closed_at"] = discord.utils.format_dt(ticket_row["closed_at"])
            extras["ticket.closed_at.raw"] = str(int(ticket_row["closed_at"].timestamp()))
            extras["ticket.closed_at.short"] = discord.utils.format_dt(
                ticket_row["closed_at"], style="d"
            )
        extras["ticket.case"] = str(ticket_row.get("id", ""))
        extras["ticket.open"] = "yes" if ticket_row.get("status") == "open" else "no"
        extras["ticket.deleted"] = "yes" if ticket_row.get("status") == "deleted" else "no"
        extras["ticket.closed_automatically"] = (
            "yes" if ticket_row.get("closed_automatically") else "no"
        )
        extras["ticket.reason.closed"] = ticket_row.get("close_reason") or ""
        extras["ticket.reason.claimed"] = ticket_row.get("claim_reason") or ""
        extras["ticket.reason.reopened"] = ticket_row.get("reopen_reason") or ""
        extras["ticket.reason.deleted"] = ticket_row.get("delete_reason") or ""
        extras["ticket.reason.migrated"] = ticket_row.get("move_reason") or ""
        for ts_key, ts_val in [
            ("ticket.reopened_at", ticket_row.get("reopened_at")),
            ("ticket.deleted_at", ticket_row.get("deleted_at")),
            ("ticket.claimed_at", ticket_row.get("claimed_at")),
            ("ticket.last_author_message_at", ticket_row.get("last_message_at")),
        ]:
            if ts_val:
                extras[ts_key] = discord.utils.format_dt(ts_val)
                extras[f"{ts_key}.raw"] = str(int(ts_val.timestamp()))
                extras[f"{ts_key}.short"] = discord.utils.format_dt(ts_val, style="d")

    if creator:
        _member("ticket.creator", creator)
        _member("ticket.author", creator)
    if closer:
        _member("ticket.closer", closer)
    if claimer:
        _member("ticket.claimer", claimer)

    if topic_row:
        extras["ticket.topic"] = topic_row.get("name", "")
        extras["ticket.topic.name"] = topic_row.get("name", "")
        extras["ticket.topic.description"] = topic_row.get("description") or ""
        extras["ticket.topic.emoji"] = topic_row.get("emoji") or ""
        extras["ticket.option.label"] = topic_row.get("name", "")
        extras["ticket.option.emoji"] = topic_row.get("emoji") or ""
        extras["ticket.option.description"] = topic_row.get("description") or ""
        extras["ticket.option.disabled"] = "yes" if topic_row.get("disabled") else "no"
        extras["ticket.option.style"] = topic_row.get("style") or "primary"
        for timer_key, col in [
            ("ticket.option.inactivity_time", "inactivity_secs"),
            ("ticket.option.auto_close_after", "auto_close_secs"),
            ("ticket.option.auto_delete_after_close", "auto_delete_after_close_secs"),
        ]:
            secs = topic_row.get(col)
            if secs:
                extras[timer_key] = str(secs)
                m_total, s = divmod(secs, 60)
                h, m_part = divmod(m_total, 60)
                d, h = divmod(h, 24)
                human = (
                    (f"{d}d" if d else "")
                    + (f"{h}h" if h else "")
                    + (f"{m_part}m" if m_part else "")
                ) or "0m"
                extras[f"{timer_key}.human"] = human
        req_ids = topic_row.get("required_role_ids") or []
        extras["ticket.option.required_roles.count"] = str(len(req_ids))
        extras["ticket.option.required_roles.mode"] = (
            "All" if topic_row.get("require_all_roles") else "Any"
        )
        extras["ticket.option.required_roles.match_all"] = (
            "yes" if topic_row.get("require_all_roles") else "no"
        )
        extras["ticket.option.required_roles"] = ", ".join(str(r) for r in req_ids)
        extras["ticket.option.required_roles.names"] = extras["ticket.option.required_roles"]

    if transcript_url:
        extras["ticket.transcript.url"] = transcript_url

    return extras


async def get_ticket_config(bot: "Slug", guild_id: int) -> dict | None:
    return await bot.db.fetchrow(
        "SELECT * FROM tickets.config WHERE guild_id = $1",
        guild_id,
    )


async def is_ticket_channel(bot: "Slug", channel_id: int) -> bool:
    return bool(
        await bot.db.fetchval(
            "SELECT 1 FROM tickets.open WHERE channel_id = $1",
            channel_id,
        )
    )


async def get_ticket(bot: "Slug", channel_id: int) -> dict | None:
    return await bot.db.fetchrow(
        "SELECT * FROM tickets.open WHERE channel_id = $1",
        channel_id,
    )


async def is_ticket_support(
    bot: "Slug", guild: discord.Guild, user: discord.Member, topic_id: int | None = None
) -> bool:
    if user.guild_permissions.administrator:
        return True
    if user.guild_permissions.manage_channels:
        return True
    user_role_ids = {r.id for r in user.roles}
    config = await bot.db.fetchrow(
        "SELECT support_role_ids FROM tickets.config WHERE guild_id = $1",
        guild.id,
    )
    if config and config["support_role_ids"]:
        if any(rid in user_role_ids for rid in config["support_role_ids"]):
            return True
    if topic_id:
        rows = await bot.db.fetch(
            "SELECT role_id FROM tickets.topic_support_roles WHERE topic_id = $1",
            topic_id,
        )
        if any(r["role_id"] in user_role_ids for r in rows):
            return True
        topic_admin = await bot.db.fetchrow(
            "SELECT admin_role_ids FROM tickets.topics WHERE id = $1",
            topic_id,
        )
        if topic_admin and topic_admin["admin_role_ids"]:
            if any(int(rid) in user_role_ids for rid in topic_admin["admin_role_ids"]):
                return True
    return bool(
        await bot.db.fetchval(
            "SELECT 1 FROM tickets.admins WHERE guild_id = $1 AND user_id = $2",
            guild.id,
            user.id,
        )
    )


async def _transcript_view(
    bot: "Slug | None",
    transcript_url: str | None,
    channel: discord.TextChannel | None = None,
) -> "discord.ui.View | None":
    if not transcript_url and not channel:
        return None
    guild_id = channel.guild.id if channel and channel.guild else None
    locale = await resolve_locale(bot, guild_id=guild_id) if bot else "en"
    view = discord.ui.View()
    if channel:
        view.add_item(
            discord.ui.Button(
                label=await tr("cogs.tickets.buttons.go_to_ticket", locale=locale),
                url=channel.jump_url,
            )
        )
    if transcript_url:
        view.add_item(
            discord.ui.Button(
                label=await tr("cogs.tickets.buttons.view_transcript", locale=locale),
                url=transcript_url,
            )
        )
    return view


async def _build_log_embed(
    bot: "Slug",
    *,
    title: str,
    channel: discord.TextChannel | None,
    channel_label: str | None,
    ticket: dict | None,
    actor: discord.Member | None,
    ticket_user: discord.Member | None,
    extra_fields: dict | None,
) -> discord.Embed:
    title_l = title.lower()
    if "created" in title_l:
        state = "created"
    elif "reopened" in title_l:
        state = "reopened"
    elif "closed" in title_l:
        state = "closed"
    elif "deleted" in title_l:
        state = "deleted"
    else:
        state = "other"

    _STATE_EMOJI = {
        "created": "🎟️",
        "reopened": "🔓",
        "closed": "🔒",
        "deleted": "🗑️",
        "other": "🎫",
    }
    emoji = _STATE_EMOJI[state]

    guild_id = channel.guild.id if channel and channel.guild else None
    locale = await resolve_locale(bot, guild_id=guild_id)

    embed = discord.Embed(
        title=f"{emoji} {title}", color=COLORS.NEUTRAL, timestamp=discord.utils.utcnow()
    )

    _DESC_KEY = {
        "created": "cogs.tickets.log_embed.created_description",
        "reopened": "cogs.tickets.log_embed.reopened_description",
        "closed": "cogs.tickets.log_embed.closed_description",
        "deleted": "cogs.tickets.log_embed.deleted_description",
    }
    if state in _DESC_KEY:
        embed.description = await tr(_DESC_KEY[state], locale=locale)

    if actor:
        embed.set_author(
            name=actor.display_name,
            icon_url=actor.display_avatar.url if actor.display_avatar else None,
        )

    if ticket_user:
        embed.add_field(
            name=await tr("cogs.tickets.log_embed.ticket_owner", locale=locale),
            value=ticket_user.mention,
            inline=True,
        )

    ticket_name = channel.name if channel else (channel_label or "ticket")

    ticket_number = "Unknown"
    if ticket and ticket.get("id"):
        ticket_number = f"#{ticket['id']}"
    else:
        m = re.search(r"-(\d+)$", ticket_name)
        if m:
            ticket_number = f"#{m.group(1)}"

    embed.add_field(
        name=await tr("cogs.tickets.log_embed.ticket_name", locale=locale),
        value=ticket_name,
        inline=True,
    )

    panel_name = "None"
    topic_row = None
    if ticket and ticket.get("topic_id"):
        topic_row = await bot.db.fetchrow(
            "SELECT * FROM tickets.topics WHERE id = $1", ticket["topic_id"]
        )
        if topic_row and topic_row.get("panel_id"):
            panel_row = await bot.db.fetchrow(
                # slug selected a "name" column panels never had; the panel's name is its code
                "SELECT code FROM tickets.panels WHERE id = $1",
                topic_row["panel_id"],
            )
            if panel_row:
                panel_name = panel_row["code"]
    embed.add_field(
        name=await tr("cogs.tickets.log_embed.panel_name", locale=locale),
        value=panel_name,
        inline=True,
    )

    embed.add_field(
        name=await tr("cogs.tickets.log_embed.ticket_number", locale=locale),
        value=ticket_number,
        inline=True,
    )
    embed.add_field(
        name=await tr("cogs.tickets.log_embed.channel_id", locale=locale),
        value=str(channel.id if channel else (ticket.get("channel_id") if ticket else "Unknown")),
        inline=True,
    )
    if channel and channel.category:
        embed.add_field(
            name=await tr("cogs.tickets.log_embed.category", locale=locale),
            value=channel.category.name,
            inline=True,
        )
    else:
        embed.add_field(
            name=await tr("cogs.tickets.log_embed.category", locale=locale),
            value=await tr("cogs.tickets.log_embed.no_staff_role", locale=locale),
            inline=True,
        )

    staff_roles = []
    if topic_row:
        try:
            rows = await bot.db.fetch(
                "SELECT role_id FROM tickets.topic_support_roles WHERE topic_id = $1",
                topic_row["id"],
            )
            staff_roles = [f"<@&{r['role_id']}>" for r in rows]
        except Exception:
            pass
    if not staff_roles:
        staff_roles = [await tr("cogs.tickets.log_embed.no_staff_role", locale=locale)]

    embed.add_field(
        name=await tr("cogs.tickets.log_embed.staff_role", locale=locale),
        value=" ".join(staff_roles),
        inline=True,
    )

    _TIME_KEY = {
        "created": "cogs.tickets.log_embed.created_at",
        "reopened": "cogs.tickets.log_embed.reopened_at",
        "closed": "cogs.tickets.log_embed.closed_at",
        "deleted": "cogs.tickets.log_embed.deleted_at",
        "other": "cogs.tickets.log_embed.created_at",
    }
    time_label = await tr(_TIME_KEY[state], locale=locale)
    time_val = discord.utils.format_dt(discord.utils.utcnow(), style="f")
    embed.add_field(name=time_label, value=time_val, inline=True)

    _STATUS = {
        "created": ("🔓", "cogs.tickets.log_embed.status_open"),
        "reopened": ("🔓", "cogs.tickets.log_embed.status_open"),
        "closed": ("🔒", "cogs.tickets.log_embed.status_closed"),
        "deleted": ("🗑️", "cogs.tickets.log_embed.status_deleted"),
        "other": ("🔓", "cogs.tickets.log_embed.status_open"),
    }
    status_emoji, status_key = _STATUS[state]
    status_text = await tr(status_key, locale=locale)
    embed.add_field(
        name=await tr("cogs.tickets.log_embed.status", locale=locale),
        value=f"{status_emoji} {status_text}",
        inline=True,
    )

    if extra_fields:
        for k, v in extra_fields.items():
            embed.add_field(name=k, value=v, inline=True)

    channel_id_val = channel.id if channel else (ticket.get("channel_id") if ticket else "Unknown")
    embed.set_footer(text=f"Ticket ID: {channel_id_val}")

    return embed


async def _send_ticket_log(
    bot: "Slug",
    guild: discord.Guild,
    config: dict | None,
    *,
    title: str,
    channel: discord.TextChannel | None = None,
    channel_label: str | None = None,
    ticket: dict | None = None,
    actor: discord.Member | None = None,
    ticket_user: discord.Member | None = None,
    extra_fields: dict | None = None,
    transcript_url: str | None = None,
    transcript_bytes: bytes | None = None,
) -> discord.Embed | None:
    embed = await _build_log_embed(
        bot,
        title=title,
        channel=channel,
        channel_label=channel_label,
        ticket=ticket,
        actor=actor,
        ticket_user=ticket_user,
        extra_fields=extra_fields,
    )

    if not config or not config.get("log_channel_id"):
        return embed
    log_ch = guild.get_channel(config["log_channel_id"])
    if not log_ch:
        return embed

    try:
        kwargs = {
            "embed": embed,
            "view": await _transcript_view(bot, transcript_url, channel),
        }
        if transcript_bytes:
            kwargs["file"] = discord.File(
                fp=io.BytesIO(transcript_bytes),
                filename=f"transcript-{channel.name if channel else (ticket.get('channel_id') if ticket else 'ticket')}.html",
            )
        await log_ch.send(**kwargs)
    except discord.HTTPException:
        pass
    return embed


async def send_rating_log(
    bot: "Slug",
    guild_id: int,
    channel_id: int,
    user_id: int,
    stars: int,
    reason: str | None,
    rater_name: str,
    ticket_name: str | None = None,
) -> None:
    """Post a ticket rating/feedback entry to the dedicated ratings log channel
    (falling back to the main ticket log channel if a dedicated one isn't set)."""
    config = await bot.db.fetchrow(
        "SELECT log_channel_id, rating_log_channel_id FROM tickets.config WHERE guild_id = $1",
        guild_id,
    )
    if not config:
        return
    target_id = config["rating_log_channel_id"] or config["log_channel_id"]
    if not target_id:
        return
    guild = bot.get_guild(guild_id)
    if not guild:
        return
    log_ch = guild.get_channel(target_id)
    if not isinstance(log_ch, discord.TextChannel):
        return

    filled = "★" * stars
    empty = "☆" * (5 - stars)
    color = 0x57F287 if stars >= 4 else (0xFEE75C if stars == 3 else 0xED4245)
    embed = discord.Embed(
        title=f"{filled}{empty}  {stars}/5",
        color=color,
        timestamp=datetime.datetime.now(datetime.timezone.utc),
    )
    embed.add_field(
        name="Ticket", value=(f"#{ticket_name}" if ticket_name else f"`{channel_id}`"), inline=True
    )
    embed.add_field(name="Rated by", value=f"<@{user_id}> ({rater_name})", inline=True)
    if reason:
        embed.add_field(name="Feedback", value=reason[:1024], inline=False)
    embed.set_footer(text=f"Ticket ID: {channel_id}")

    try:
        await log_ch.send(embed=embed)
    except discord.HTTPException:
        pass


async def create_ticket(
    bot: "Slug",
    guild: discord.Guild,
    user: discord.Member,
    topic_record=None,
    modal_responses: dict | None = None,
    panel_id: int | None = None,
    selected_users: list[int] | None = None,
) -> tuple[discord.TextChannel | None, str | None]:
    lock = _create_locks.setdefault((guild.id, user.id), asyncio.Lock())
    async with lock:
        return await _create_ticket_locked(
            bot,
            guild,
            user,
            topic_record,
            modal_responses,
            panel_id,
            selected_users,
        )


async def _create_ticket_locked(
    bot: "Slug",
    guild: discord.Guild,
    user: discord.Member,
    topic_record,
    modal_responses: dict | None,
    panel_id: int | None,
    selected_users: list[int] | None,
) -> tuple[discord.TextChannel | None, str | None]:
    config = await get_ticket_config(bot, guild.id)
    locale = await resolve_locale(bot, user_id=user.id, guild_id=guild.id)
    if not config or not config["enabled"]:
        return None, await tr("cogs.tickets.create.disabled", locale=locale)
    if topic_record is not None:
        # slug never checked these, so a stale panel or a disabled, closed or
        # role-restricted topic still opened tickets. Every open path comes through here.
        topic = dict(topic_record)
        if (
            topic.get("guild_id") != guild.id
            or topic.get("disabled")
            or topic.get("status", "open") != "open"
        ):
            return None, await tr("cogs.tickets.create.topic_unavailable", locale=locale)
        if not await check_required_roles(bot, user, topic):
            return None, await tr("cogs.tickets.create.missing_roles", locale=locale)

    panel_row = None
    if panel_id:
        panel_row = await bot.db.fetchrow("SELECT * FROM tickets.panels WHERE id = $1", panel_id)

        if panel_row and panel_row.get("code"):
            panel_config = await bot.db.fetchrow(
                "SELECT * FROM tickets.panel_configs WHERE guild_id = $1 AND name = $2",
                guild.id,
                panel_row["code"],
            )
            if panel_config:
                panel_row = dict(panel_row)
                for source, target in (
                    ("auto_pin", "pin_controls"),
                    ("claims_enabled", "claiming_enabled"),
                    ("max_open", "max_open"),
                    ("delete_delay_secs", "delete_delay_secs"),
                    ("default_category_id", "category_id"),
                ):
                    value = panel_config.get(source)
                    if value is not None:
                        panel_row[target] = value

    if await bot.db.fetchval(
        "SELECT 1 FROM tickets.blacklist WHERE guild_id = $1 AND user_id = $2",
        guild.id,
        user.id,
    ):
        return None, await tr("cogs.tickets.create.blacklisted", locale=locale)

    limit = (
        panel_row["max_open"]
        if panel_row and panel_row.get("max_open")
        else config["limit_per_user"]
    )
    open_count = await bot.db.fetchval(
        "SELECT COUNT(*) FROM tickets.open WHERE guild_id = $1 AND user_id = $2 AND status = 'open'",
        guild.id,
        user.id,
    )
    if open_count >= limit:
        return None, await tr(
            "cogs.tickets.create.limit_exceeded",
            locale=locale,
            count=open_count,
            limit=limit,
        )

    category_id = (
        topic_record["category_id"]
        if topic_record and topic_record.get("category_id")
        else (
            panel_row["category_id"]
            if panel_row and panel_row.get("category_id")
            else config["category_id"]
        )
    )
    category = guild.get_channel(int(category_id)) if category_id else None

    claiming_enabled = (
        bool(panel_row["claiming_enabled"])
        if panel_row and panel_row.get("claiming_enabled") is not None
        else bool(config["claiming_enabled"])
    )
    pin_controls = bool(panel_row.get("pin_controls")) if panel_row else False

    ticket_num = config["ticket_count"] + 1 if config["counting_enabled"] else None
    template = "ticket-{user}"
    if topic_record:
        template = (
            topic_record.get("naming_pattern")
            or topic_record.get("channel_name")
            or "ticket-{user}"
        )
    topic_name_slug = re.sub(
        r"[^a-z0-9-]",
        "-",
        (topic_record["name"] if topic_record else "general").lower(),
    ).strip("-")
    channel_name = (
        template.replace("{user}", user.name.lower())
        .replace("{username}", user.name.lower())
        .replace("{number}", str(ticket_num or ""))
        .replace("{count}", str(ticket_num or ""))
        .replace("{topic}", topic_name_slug)
    )
    channel_name = re.sub(r"[^a-z0-9-]", "-", channel_name.lower()).strip("-")[:100]

    overwrites = {
        guild.default_role: discord.PermissionOverwrite(view_channel=False),
        user: participant_overwrite(),
        guild.me: discord.PermissionOverwrite(
            view_channel=True,
            send_messages=True,
            manage_channels=True,
            manage_messages=True,
        ),
    }

    if config["support_role_ids"]:
        for role_id in config["support_role_ids"]:
            role = guild.get_role(role_id)
            if role:
                overwrites[role] = participant_overwrite()

    if topic_record:
        for row in await bot.db.fetch(
            "SELECT role_id FROM tickets.topic_support_roles WHERE topic_id = $1",
            topic_record["id"],
        ):
            role = guild.get_role(row["role_id"])
            if role:
                overwrites[role] = participant_overwrite()
        admin_role_ids = topic_record.get("admin_role_ids") or []
        for role_id in admin_role_ids:
            role = guild.get_role(int(role_id))
            if role:
                overwrites[role] = participant_overwrite(
                    manage_channels=True,
                    manage_messages=True,
                )

    channel_topic_text = topic_record.get("channel_topic") if topic_record else None
    try:
        channel = await guild.create_text_channel(
            name=channel_name,
            category=category,
            topic=channel_topic_text,
            overwrites=overwrites,
            reason=f"Ticket opened by {user}",
        )
    except discord.HTTPException as e:
        if e.code == 50035 and "parent_id" in (e.text or ""):
            return None, await tr("cogs.tickets.create.category_full", locale=locale)
        if e.code == 50035:
            channel = await guild.create_text_channel(
                name=f"ticket-{uuid.uuid4().hex[:6]}",
                category=category,
                topic=channel_topic_text,
                overwrites=overwrites,
                reason=f"Ticket opened by {user}",
            )
        else:
            raise

    if config["counting_enabled"]:
        await bot.db.execute(
            "UPDATE tickets.config SET ticket_count = ticket_count + 1 WHERE guild_id = $1",
            guild.id,
        )

    await bot.db.execute(
        """INSERT INTO tickets.open (guild_id, channel_id, user_id, topic_id, modal_responses)
        VALUES ($1, $2, $3, $4, $5::jsonb)""",
        guild.id,
        channel.id,
        user.id,
        topic_record["id"] if topic_record else None,
        json.dumps(modal_responses) if modal_responses else None,
    )

    if config["owner_role_id"]:
        owner_role = guild.get_role(config["owner_role_id"])
        if owner_role and owner_role.is_assignable() and not owner_role.permissions.administrator:
            try:
                await user.add_roles(owner_role, reason="Ticket opened")
            except discord.HTTPException:
                pass

    await _send_opening_embed(
        bot,
        channel,
        user,
        topic_record,
        modal_responses,
        config,
        claiming_enabled=claiming_enabled,
        pin_controls=pin_controls,
    )

    ticket = await get_ticket(bot, channel.id)

    if topic_record and topic_record.get("greeting_dm"):
        dm_extras = build_ticket_extras(
            ticket_row=ticket, channel=channel, creator=user, topic_row=topic_record
        )
        await send_lifecycle_message(
            bot, user, guild.id, topic_record["greeting_dm"], dm_extras, member=user
        )

    await _send_ticket_log(
        bot,
        guild,
        config,
        title="Ticket Created",
        channel=channel,
        ticket=ticket,
        actor=user,
        ticket_user=user,
    )

    if selected_users:
        for uid in selected_users:
            u = guild.get_member(uid)
            if not u:
                try:
                    u = await guild.fetch_member(uid)
                except discord.HTTPException:
                    continue

            if u and not u.bot:
                try:
                    await channel.set_permissions(
                        u,
                        view_channel=True,
                        send_messages=True,
                        read_message_history=True,
                        attach_files=True,
                    )
                    await channel.send(
                        await tr(
                            "cogs.tickets.create.member_added",
                            locale=locale,
                            user=u.mention,
                            adder=user.mention,
                        )
                    )
                except discord.HTTPException:
                    pass

    return channel, None


async def resolve_embed_template(bot, guild_id: int, ref) -> str | None:
    if ref is None:
        return None
    ref_s = str(ref).strip()
    if not ref_s:
        return None
    payload = None
    if ref_s.isdigit():
        payload = await bot.db.fetchval(
            "SELECT payload FROM dashboard.embeds WHERE guild_id = $1 AND id = $2",
            guild_id,
            int(ref_s),
        )
    if payload is None:
        payload = await bot.db.fetchval(
            "SELECT payload FROM dashboard.embeds WHERE guild_id = $1 AND name = $2",
            guild_id,
            ref_s,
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


async def _send_opening_embed(
    bot,
    channel,
    user,
    topic_record,
    modal_responses,
    config,
    *,
    claiming_enabled: bool | None = None,
    pin_controls: bool = False,
):

    if claiming_enabled is None:
        claiming_enabled = bool(config["claiming_enabled"])
    embed_code = None
    if topic_record:
        embed_code = await resolve_embed_template(
            bot, channel.guild.id, topic_record.get("greeting_message")
        )
        if not embed_code:
            embed_code = await resolve_embed_template(
                bot, channel.guild.id, topic_record.get("welcome_template")
            )
        if not embed_code:
            embed_code = topic_record.get("embed_code")
    show_form_answers = topic_record.get("show_form_answers", True) if topic_record else True
    action_buttons = topic_record.get("action_buttons") if topic_record else None

    from cogs.setup.tickets.views import TicketControlView

    control_view = TicketControlView(
        bot,
        claiming_enabled=claiming_enabled,
        action_buttons=action_buttons,
    )

    image_embeds = []
    if modal_responses and show_form_answers:
        image_exts = (".png", ".jpg", ".jpeg", ".gif", ".webp")
        for q, a in modal_responses.items():
            val = str(a).strip()
            if val.startswith("http"):
                base_url = val.split("?")[0].lower()
                if any(base_url.endswith(ext) for ext in image_exts):
                    img_emb = discord.Embed(color=COLORS.NEUTRAL, description=f"**{q}**")
                    img_emb.set_image(url=val)
                    image_embeds.append(img_emb)

    if embed_code:
        from bot.slug.parser.parser import EmbedParser
        from bot.slug.parser.TagScript.executor import ActionExecutor

        class _DummyCtx:
            def __init__(self, member, channel):
                self.author = member
                self.guild = member.guild
                self.channel = channel
                self.bot = member.guild.me._state._get_client()

        try:
            fresh_ticket = await bot.db.fetchrow(
                "SELECT * FROM tickets.open WHERE channel_id = $1", channel.id
            )
            ticket_extras = build_ticket_extras(
                ticket_row=fresh_ticket,
                channel=channel,
                creator=user,
                topic_row=topic_record,
            )
            script = ActionExecutor._replace_placeholders(
                embed_code, _DummyCtx(user, channel), extras=ticket_extras
            )
            response = EmbedParser().parse(script)
            support_role_ids = list(config.get("support_role_ids") or [])
            topic_support_ids = []
            if topic_record and topic_record.get("id"):
                try:
                    rows = await bot.db.fetch(
                        "SELECT role_id FROM tickets.topic_support_roles WHERE topic_id = $1",
                        topic_record["id"],
                    )
                    topic_support_ids = [r["role_id"] for r in rows]
                except Exception:
                    pass
            all_ping_ids = list(dict.fromkeys([*support_role_ids, *topic_support_ids]))
            ping_str = " ".join(f"<@&{rid}>" for rid in all_ping_ids)
            content_str = f"{user.mention} {ping_str}".strip()

            attach_template_links(control_view, response)

            if response.embeds:
                if modal_responses and show_form_answers:
                    for q, a in modal_responses.items():
                        response.embeds[0].add_field(
                            name=str(q)[:256],
                            value=str(a)[:1024] or "None",
                            inline=False,
                        )

                final_embeds = (response.embeds + image_embeds)[:10]
                msg = await channel.send(
                    content=content_str,
                    embeds=final_embeds,
                    view=control_view,
                    allowed_mentions=discord.AllowedMentions(roles=True, users=True),
                )
            else:
                content = response.content or ""
                final_content = f"{content_str}\n{content}".strip()
                final_embeds = image_embeds[:10]
                kwargs = {
                    "content": final_content,
                    "view": control_view,
                    "allowed_mentions": discord.AllowedMentions(roles=True, users=True),
                }
                if final_embeds:
                    kwargs["embeds"] = final_embeds
                msg = await channel.send(**kwargs)
            await bot.db.execute(
                "UPDATE tickets.open SET opening_message_id = $1, last_message_at = NOW() WHERE channel_id = $2",
                msg.id,
                channel.id,
            )
            if pin_controls:
                try:
                    await msg.pin()
                except discord.HTTPException:
                    pass
            return
        except Exception:
            pass

    support_role_ids = list(config.get("support_role_ids") or [])
    topic_support_ids = []
    if topic_record and topic_record.get("id"):
        try:
            rows = await bot.db.fetch(
                "SELECT role_id FROM tickets.topic_support_roles WHERE topic_id = $1",
                topic_record["id"],
            )
            topic_support_ids = [r["role_id"] for r in rows]
        except Exception:
            pass
    all_ping_ids = list(dict.fromkeys([*support_role_ids, *topic_support_ids]))
    ping_str = " ".join(f"<@&{rid}>" for rid in all_ping_ids)
    content_str = f"{user.mention} {ping_str}".strip()

    embed = discord.Embed(color=COLORS.NEUTRAL)
    locale = await resolve_locale(
        bot, user_id=user.id, guild_id=channel.guild.id if channel.guild else None
    )
    embed.description = (
        f"> {await tr('cogs.tickets.opening_embed.description', locale=locale, user=user.mention)}"
    )
    if topic_record:
        name = topic_record["name"]
        icon_url = None
        emoji_raw = topic_record.get("emoji")
        if emoji_raw:
            m = re.match(r"<(a?):\w+:(\d+)>", emoji_raw)
            if m:
                ext = "gif" if m.group(1) == "a" else "png"
                icon_url = f"https://cdn.discordapp.com/emojis/{m.group(2)}.{ext}"
            else:
                name = f"{emoji_raw} {name}"
        embed.set_author(name=name, icon_url=icon_url)
    if modal_responses and show_form_answers:
        for q, a in modal_responses.items():
            embed.add_field(name=str(q)[:256], value=str(a)[:1024] or "None", inline=False)

    final_embeds = ([embed] + image_embeds)[:10]
    msg = await channel.send(
        content_str,
        embeds=final_embeds,
        view=control_view,
        allowed_mentions=discord.AllowedMentions(roles=True, users=True),
    )
    await bot.db.execute(
        "UPDATE tickets.open SET opening_message_id = $1, last_message_at = NOW() WHERE channel_id = $2",
        msg.id,
        channel.id,
    )
    if pin_controls:
        try:
            await msg.pin()
        except discord.HTTPException:
            pass


async def close_ticket(
    bot: "Slug",
    channel: discord.TextChannel,
    closer: discord.Member,
) -> bool:
    lock = _close_locks.setdefault(channel.id, asyncio.Lock())
    if lock.locked():
        return False
    async with lock:
        return await _close_ticket_inner(bot, channel, closer)


async def _close_ticket_inner(
    bot: "Slug",
    channel: discord.TextChannel,
    closer: discord.Member,
) -> bool:
    ticket = await get_ticket(bot, channel.id)
    if not ticket or ticket["status"] != "open":
        return False

    config = await get_ticket_config(bot, channel.guild.id)

    ticket_user = channel.guild.get_member(ticket["user_id"])
    is_creator_close = closer.id == ticket["user_id"]

    if ticket_user:
        try:
            await channel.set_permissions(ticket_user, view_channel=False)
        except discord.HTTPException:
            pass
        if config and config["owner_role_id"]:
            owner_role = channel.guild.get_role(config["owner_role_id"])
            if owner_role and owner_role in ticket_user.roles:
                try:
                    await ticket_user.remove_roles(owner_role, reason="Ticket closed")
                except discord.HTTPException:
                    pass

    # Remove view access for allowed users/roles
    support_role_ids = set(config["support_role_ids"] or []) if config else set()
    if ticket and ticket.get("topic_id"):
        try:
            topic_roles = await bot.db.fetch(
                "SELECT role_id FROM tickets.topic_support_roles WHERE topic_id = $1",
                ticket["topic_id"],
            )
            support_role_ids.update(r["role_id"] for r in topic_roles)
        except Exception:
            pass

    for target, overwrite in list(channel.overwrites.items()):
        if isinstance(target, discord.Role):
            if target.id in support_role_ids or target.managed or target.permissions.administrator:
                continue
            if overwrite.view_channel is True:
                try:
                    await channel.set_permissions(target, view_channel=False)
                except discord.HTTPException:
                    pass
        elif isinstance(target, discord.Member):
            if (
                target.id == ticket["user_id"]
                or target.bot
                or target.guild_permissions.administrator
            ):
                continue
            if any(role.id in support_role_ids for role in target.roles):
                continue
            if overwrite.view_channel is True:
                try:
                    await channel.set_permissions(target, view_channel=False)
                except discord.HTTPException:
                    pass

    topic_closed_cat_id = None
    topic_row = None
    if ticket and ticket.get("topic_id"):
        topic_row = await bot.db.fetchrow(
            "SELECT closed_category_id, close_dm FROM tickets.topics WHERE id = $1",
            ticket["topic_id"],
        )
        if topic_row:
            topic_closed_cat_id = topic_row.get("closed_category_id")
    closed_cat_id = topic_closed_cat_id or (config["closed_category_id"] if config else None)
    if closed_cat_id:
        cat = channel.guild.get_channel(int(closed_cat_id))
        if cat and isinstance(cat, discord.CategoryChannel):
            try:
                await channel.edit(category=cat, reason=f"Ticket closed by {closer}")
            except discord.HTTPException:
                pass

    msg_count = 0
    att_count = 0
    participants = set()
    try:
        async for msg in channel.history(limit=2000):
            msg_count += 1
            att_count += len(msg.attachments)
            participants.add(msg.author.id)
    except Exception:
        pass
    p_array = list(participants)

    await bot.db.execute(
        "UPDATE tickets.open SET status = 'closed', closed_at = NOW(), closer_id = $1, message_count = $2, attachment_count = $3, participant_ids = $4 WHERE channel_id = $5",
        closer.id,
        msg_count,
        att_count,
        p_array,
        channel.id,
    )

    from cogs.setup.tickets.views import TicketClosedView
    from bot.slug.compat import COLORS

    closed_view = TicketClosedView(bot)
    locale = await resolve_locale(
        bot, user_id=closer.id, guild_id=channel.guild.id if channel.guild else None
    )
    closed_description = (
        f"> {await tr('cogs.tickets.closed_embed.description', locale=locale, user=closer.mention)}"
    )
    if ticket["opening_message_id"]:
        try:
            msg = await channel.fetch_message(ticket["opening_message_id"])
            embeds = list(msg.embeds) if msg.embeds else [discord.Embed(color=COLORS.NEUTRAL)]
            embeds[0].color = discord.Color.from_str("#2b2d31")
            embeds[0].set_footer(text=f"Closed by {closer.display_name}")
            await msg.edit(embeds=embeds, view=closed_view)
        except (discord.NotFound, discord.HTTPException, IndexError):
            await channel.send(
                embed=discord.Embed(
                    description=closed_description,
                    color=discord.Color.from_str("#2b2d31"),
                ),
                view=closed_view,
            )
    else:
        await channel.send(
            embed=discord.Embed(
                description=closed_description,
                color=discord.Color.from_str("#2b2d31"),
            ),
            view=closed_view,
        )

    transcript_url, transcript_bytes = await create_transcript(bot, channel, ticket_user, closer)

    if transcript_url:
        await bot.db.execute(
            "UPDATE tickets.open SET transcript_url = $1 WHERE channel_id = $2",
            transcript_url,
            channel.id,
        )

    log_embed = await _send_ticket_log(
        bot,
        channel.guild,
        config,
        title="Ticket Closed",
        channel=channel,
        ticket=ticket,
        actor=closer,
        ticket_user=ticket_user,
        transcript_url=transcript_url,
        transcript_bytes=transcript_bytes,
    )

    if ticket_user and log_embed:
        try:
            kwargs = {
                "embed": log_embed,
                "view": await _transcript_view(bot, transcript_url, channel),
            }
            if transcript_bytes:
                import io

                kwargs["file"] = discord.File(
                    fp=io.BytesIO(transcript_bytes),
                    filename=f"transcript-{channel.name}.html",
                )
            await ticket_user.send(**kwargs)
        except discord.HTTPException:
            pass

    if ticket_user and topic_row and topic_row.get("close_dm"):
        dm_extras = build_ticket_extras(
            ticket_row=ticket, channel=channel, creator=ticket_user, closer=closer
        )
        await send_lifecycle_message(
            bot, ticket_user, channel.guild.id, topic_row["close_dm"], dm_extras, member=closer
        )

    if not is_creator_close and ticket_user and (config or {}).get("rating_enabled"):
        from cogs.setup.tickets.views import DmRatingSelectView

        already_rated = await bot.db.fetchval(
            "SELECT 1 FROM tickets.ratings WHERE channel_id = $1",
            channel.id,
        )
        if not already_rated:
            rating_view = DmRatingSelectView(
                channel_id=channel.id,
                guild_id=channel.guild.id,
                user_id=ticket_user.id,
                opening_message_id=ticket.get("opening_message_id"),
                rater_name=ticket_user.display_name,
            )
            rating_embed = discord.Embed(
                title="How was your support experience?",
                description=(
                    f"Your ticket in **{channel.guild.name}** was closed by staff.\n"
                    "Select your rating below — valid for 2 hours."
                ),
                color=COLORS.NEUTRAL,
            )
            try:
                dm_msg = await ticket_user.send(embed=rating_embed, view=rating_view)
                rating_view.message = dm_msg
            except discord.HTTPException:
                pass

    return True


async def reopen_ticket(
    bot: "Slug",
    channel: discord.TextChannel,
    opener: discord.Member,
) -> bool:
    ticket = await get_ticket(bot, channel.id)
    if not ticket or ticket["status"] != "closed":
        return False

    config = await get_ticket_config(bot, channel.guild.id)
    ticket_user = channel.guild.get_member(ticket["user_id"])

    if ticket_user:
        try:
            await channel.set_permissions(
                ticket_user,
                view_channel=True,
                send_messages=True,
                read_message_history=True,
            )
        except discord.HTTPException:
            pass
        if config and config["owner_role_id"]:
            owner_role = channel.guild.get_role(config["owner_role_id"])
            if (
                owner_role
                and owner_role.is_assignable()
                and not owner_role.permissions.administrator
            ):
                try:
                    await ticket_user.add_roles(owner_role, reason="Ticket reopened")
                except discord.HTTPException:
                    pass

    # Restore view access for allowed users/roles
    support_role_ids = set(config["support_role_ids"] or []) if config else set()
    if ticket and ticket.get("topic_id"):
        try:
            topic_roles = await bot.db.fetch(
                "SELECT role_id FROM tickets.topic_support_roles WHERE topic_id = $1",
                ticket["topic_id"],
            )
            support_role_ids.update(r["role_id"] for r in topic_roles)
        except Exception:
            pass

    for target, overwrite in list(channel.overwrites.items()):
        if isinstance(target, discord.Role):
            if target.id in support_role_ids or target.managed or target.permissions.administrator:
                continue
            if overwrite.view_channel is False:
                try:
                    await channel.set_permissions(target, view_channel=True)
                except discord.HTTPException:
                    pass
        elif isinstance(target, discord.Member):
            if (
                target.id == ticket["user_id"]
                or target.bot
                or target.guild_permissions.administrator
            ):
                continue
            if any(role.id in support_role_ids for role in target.roles):
                continue
            if overwrite.view_channel is False:
                try:
                    await channel.set_permissions(target, view_channel=True)
                except discord.HTTPException:
                    pass

    topic_row = None
    if ticket.get("topic_id"):
        topic_row = await bot.db.fetchrow(
            "SELECT category_id, reopen_message, reopen_dm FROM tickets.topics WHERE id = $1",
            ticket["topic_id"],
        )
        cat_id = (
            topic_row["category_id"]
            if topic_row and topic_row["category_id"]
            else (config["category_id"] if config else None)
        )
    else:
        cat_id = config["category_id"] if config else None

    if cat_id:
        cat = channel.guild.get_channel(int(cat_id))
        if cat and isinstance(cat, discord.CategoryChannel):
            try:
                await channel.edit(category=cat, reason=f"Ticket reopened by {opener}")
            except discord.HTTPException:
                pass

    await bot.db.execute(
        "UPDATE tickets.open SET status = 'open', closed_at = NULL WHERE channel_id = $1",
        channel.id,
    )

    from cogs.setup.tickets.views import TicketControlView

    control_view = TicketControlView(
        bot, claiming_enabled=bool(config["claiming_enabled"]) if config else False
    )

    if ticket["opening_message_id"]:
        try:
            msg = await channel.fetch_message(ticket["opening_message_id"])
            embeds = list(msg.embeds) if msg.embeds else [discord.Embed(color=COLORS.NEUTRAL)]
            embeds[0].color = COLORS.NEUTRAL
            embeds[0].remove_footer()
            await msg.edit(embeds=embeds, view=control_view)
        except (discord.NotFound, discord.HTTPException):
            pass

    if topic_row and (topic_row.get("reopen_message") or topic_row.get("reopen_dm")):
        reopen_extras = build_ticket_extras(ticket_row=ticket, channel=channel, creator=ticket_user)
        if topic_row.get("reopen_message"):
            await send_lifecycle_message(
                bot,
                channel,
                channel.guild.id,
                topic_row["reopen_message"],
                reopen_extras,
                member=opener,
            )
        if topic_row.get("reopen_dm") and ticket_user:
            await send_lifecycle_message(
                bot,
                ticket_user,
                channel.guild.id,
                topic_row["reopen_dm"],
                reopen_extras,
                member=opener,
            )

    await _send_ticket_log(
        bot,
        channel.guild,
        config,
        title="Ticket Reopened",
        channel=channel,
        ticket=ticket,
        actor=opener,
        ticket_user=ticket_user,
    )

    return True


async def delete_ticket(
    bot: "Slug",
    channel: discord.TextChannel,
    deleter: discord.Member | None = None,
) -> None:
    ticket = await get_ticket(bot, channel.id)
    config = await get_ticket_config(bot, channel.guild.id) if channel.guild else None
    ticket_user = channel.guild.get_member(ticket["user_id"]) if ticket else None

    transcript_bytes = None
    transcript_url = None
    if ticket and deleter is not None:
        transcript_url, transcript_bytes = await create_transcript(
            bot, channel, ticket_user, deleter
        )

    msg_count = 0
    att_count = 0
    participants = set()
    if ticket and ticket.get("status") != "closed":
        try:
            async for msg in channel.history(limit=None):
                msg_count += 1
                att_count += len(msg.attachments)
                participants.add(msg.author.id)
        except Exception:
            pass

    p_array = list(participants)

    if ticket and ticket.get("status") != "closed":
        await bot.db.execute(
            "UPDATE tickets.open SET status = 'deleted', deleter_id = $1, deleted_at = NOW(), message_count = $2, attachment_count = $3, participant_ids = $4, transcript_url = $5 WHERE channel_id = $6",
            deleter.id if deleter else None,
            msg_count,
            att_count,
            p_array,
            transcript_url,
            channel.id,
        )
    else:
        await bot.db.execute(
            "UPDATE tickets.open SET status = 'deleted', deleter_id = $1, deleted_at = NOW(), transcript_url = $2 WHERE channel_id = $3",
            deleter.id if deleter else None,
            transcript_url,
            channel.id,
        )

    if ticket:
        await _send_ticket_log(
            bot,
            channel.guild,
            config,
            title="Ticket Deleted",
            channel=channel,
            channel_label=f"#{channel.name}",
            ticket=ticket,
            actor=deleter,
            ticket_user=ticket_user,
            transcript_url=transcript_url,
            transcript_bytes=transcript_bytes,
        )

    try:
        await channel.delete(reason="Ticket deleted")
    except discord.HTTPException:
        pass


async def log_ticket_member_change(
    bot: "Slug",
    channel: discord.TextChannel,
    target: discord.Member | discord.Role,
    *,
    action: str,
    actor: discord.Member,
):
    config = await get_ticket_config(bot, channel.guild.id)
    ticket = await get_ticket(bot, channel.id)
    ticket_user = channel.guild.get_member(ticket["user_id"]) if ticket else None

    await _send_ticket_log(
        bot,
        channel.guild,
        config,
        title=f"Member {'Added to' if action == 'add' else 'Removed from'} Ticket",
        channel=channel,
        ticket=ticket,
        actor=actor,
        ticket_user=ticket_user,
        extra_fields={"Target": target.mention},
    )


async def create_transcript(
    bot: "Slug",
    channel: discord.TextChannel,
    ticket_user: discord.Member | None = None,
    closer: discord.Member | None = None,
    is_ticket: bool = True,
) -> tuple[str | None, bytes | None]:
    from cogs.setup.tickets.transcripts import create_transcript as _create_transcript

    return await _create_transcript(
        bot,
        channel,
        user_id=ticket_user.id if ticket_user else None,
    )


async def update_ticket_priority(
    bot: "Slug", channel: discord.TextChannel, priority: str | None
) -> None:
    PRIORITY_PREFIXES = {
        "urgent": "🔴 URGENT",
        "high": "🟠 HIGH",
        "medium": "🟡 MEDIUM",
        "low": "🟢 LOW",
    }
    await bot.db.execute(
        "UPDATE tickets.open SET priority = $1 WHERE channel_id = $2",
        priority,
        channel.id,
    )
    base_topic = channel.topic or ""
    for prefix in PRIORITY_PREFIXES.values():
        if base_topic.startswith(prefix):
            base_topic = base_topic[len(prefix) :].lstrip(" |—-").strip()
            break
    if priority and priority.lower() in PRIORITY_PREFIXES:
        new_topic = f"{PRIORITY_PREFIXES[priority.lower()]} | {base_topic}".strip(" |")
    else:
        new_topic = base_topic
    try:
        await channel.edit(topic=new_topic or None)
    except discord.HTTPException:
        pass


def parse_duration_to_secs(s: str) -> "int | None":
    """Parse '30m', '2h', '1d12h', '0', 'none', 'off' to seconds. Returns None to disable."""
    s = s.strip().lower()
    if s in ("0", "none", "off", "disable", "disabled"):
        return None
    total = 0
    for num, unit in re.findall(r"(\d+)\s*([smhd])", s):
        n = int(num)
        if unit == "s":
            total += n
        elif unit == "m":
            total += n * 60
        elif unit == "h":
            total += n * 3600
        elif unit == "d":
            total += n * 86400
    return total if total > 0 else None


async def render_lifecycle_message(
    bot: "Slug",
    guild_id: int,
    template_ref,
    extras: dict,
    *,
    member: "discord.Member | None" = None,
    channel: "discord.TextChannel | None" = None,
) -> "tuple[str | None, list] | None":
    if not template_ref:
        return None
    try:
        from bot.slug.parser.parser import EmbedParser
        from bot.slug.parser.TagScript.executor import ActionExecutor

        template_code = await resolve_embed_template(bot, guild_id, template_ref)
        if not template_code:
            return None

        class _DummyCtx:
            def __init__(self, member, channel):
                self.author = member
                self.guild = getattr(channel, "guild", None) if channel else None
                self.channel = channel
                self.bot = bot

        script = await ActionExecutor.replace_placeholders_async(
            template_code, _DummyCtx(member, channel), extras=extras, bot=bot
        )
        response = EmbedParser().parse(script)
        if not response.embeds and not response.content:
            return None
        return response.content, response.embeds
    except Exception as e:
        log.warning("Failed to render lifecycle message: %s", e)
        return None


async def send_lifecycle_message(
    bot: "Slug",
    destination,
    guild_id: int,
    template_ref,
    extras: dict,
    *,
    member: "discord.Member | None" = None,
) -> "discord.Message | None":
    """Render and send a lifecycle message (greeting, claim, close, etc.) to a channel or DM."""
    if not destination:
        return None
    channel_arg = destination if isinstance(destination, discord.TextChannel) else None
    rendered = await render_lifecycle_message(
        bot, guild_id, template_ref, extras, member=member, channel=channel_arg
    )
    if not rendered:
        return None
    content, embeds = rendered
    try:
        if embeds:
            return await destination.send(content=content, embeds=embeds)
        return await destination.send(content=content)
    except discord.HTTPException:
        return None


async def check_required_roles(
    bot: "Slug",
    member: "discord.Member",
    topic_row: dict,
) -> bool:
    """Returns True if member passes required roles check. True if no required roles."""
    req_ids = topic_row.get("required_role_ids") or []
    if not req_ids:
        return True
    member_role_ids = {r.id for r in member.roles}
    if topic_row.get("require_all_roles"):
        return all(rid in member_role_ids for rid in req_ids)
    return any(rid in member_role_ids for rid in req_ids)


async def has_ticket_access(
    bot: "Slug",
    member: "discord.Member",
    ticket_row: dict,
    topic_row: "dict | None",
    *,
    for_action: str = "general",
) -> bool:
    """
    Check if member has ticket action access.
    for_action: 'claim', 'close', 'general' (covers delete/reopen/move/transcript/allow/deny/unclaim)
    Role priority: support > trainee > staff
    """
    if member.guild_permissions.administrator or member.id == member.guild.owner_id:
        return True
    if ticket_row.get("claimed_by") == member.id:
        return True

    if for_action == "close" and topic_row and topic_row.get("creator_can_close"):
        if ticket_row.get("user_id") == member.id:
            return True

    member_role_ids = {r.id for r in member.roles}

    topic_id = ticket_row.get("topic_id")
    if topic_id:
        support_roles = await bot.db.fetch(
            "SELECT role_id FROM tickets.topic_support_roles WHERE topic_id = $1",
            topic_id,
        )
        if support_roles:
            option_support_ids = {r["role_id"] for r in support_roles}
            if member_role_ids & option_support_ids:
                if ticket_row.get("claimed_by") and ticket_row["claimed_by"] != member.id:
                    if topic_row and topic_row.get("keep_staff_visible_on_claim"):
                        return True
                    return False
                return True
    if topic_row and for_action in ("claim", "close", "general"):
        trainee_ids = topic_row.get("trainee_role_ids") or []
        if member_role_ids & set(trainee_ids):
            if for_action == "claim" and topic_row.get("trainees_can_claim"):
                if not ticket_row.get("claimed_by"):
                    return True
            if for_action == "close" and topic_row.get("trainees_can_close"):
                if not ticket_row.get("claimed_by"):
                    return True
            if for_action == "general":
                return False

    config = await bot.db.fetchrow(
        "SELECT support_role_ids FROM tickets.config WHERE guild_id = $1",
        member.guild.id,
    )
    if config and config["support_role_ids"]:
        if member_role_ids & set(config["support_role_ids"]):
            if ticket_row.get("claimed_by") and ticket_row["claimed_by"] != member.id:
                return False
            return True

    return False


async def inactivity_check_loop(bot: "Slug") -> None:
    await bot.wait_until_ready()
    while not bot.is_closed():
        try:
            configs = await bot.db.fetch(
                "SELECT guild_id, inactivity_hours FROM tickets.config WHERE enabled = TRUE AND inactivity_hours IS NOT NULL AND inactivity_hours > 0"
            )
            for config in configs:
                guild = bot.get_guild(config["guild_id"])
                if not guild:
                    continue
                cutoff = discord.utils.utcnow() - datetime.timedelta(
                    hours=config["inactivity_hours"]
                )
                inactive_tickets = await bot.db.fetch(
                    """SELECT channel_id FROM tickets.open
                    WHERE guild_id = $1 AND status = 'open'
                    AND COALESCE(last_message_at, opened_at) < $2""",
                    config["guild_id"],
                    cutoff,
                )
                guild_locale = await resolve_locale(bot, guild_id=guild.id)
                for row in inactive_tickets:
                    channel = guild.get_channel(row["channel_id"])
                    if channel:
                        try:
                            await close_ticket(bot, channel, guild.me)
                            await channel.send(
                                embed=discord.Embed(
                                    description=f"> {await tr('cogs.tickets.inactivity.auto_closed', locale=guild_locale)}",
                                    color=discord.Color.from_str("#2b2d31"),
                                )
                            )
                        except Exception:
                            pass
        except Exception as e:
            log.error("Error in inactivity check loop: %s", e)
        await asyncio.sleep(300)


async def apply_claim_actions(bot, channel, user, ticket, config, topic, is_claiming: bool = True):

    guild = channel.guild
    effect = (topic.get("claim_effect") or "none") if topic else "none"

    if is_claiming:
        claim_cat_id = topic.get("claim_category_id") if topic else None
        if config and config.get("profiles_enabled"):
            prof = await bot.db.fetchrow(
                "SELECT claim_category_id FROM tickets.profiles WHERE guild_id = $1 AND user_id = $2 AND enabled = TRUE",
                guild.id,
                user.id,
            )
            if prof and prof["claim_category_id"]:
                claim_cat_id = prof["claim_category_id"]

        if claim_cat_id:
            cat = guild.get_channel(int(claim_cat_id))
            if isinstance(cat, discord.CategoryChannel):
                try:
                    await channel.edit(category=cat)
                except discord.HTTPException:
                    pass

        # --- Permission changes: independent of claim_effect ---
        # Always run this when keep_staff_visible_on_claim is explicitly set
        if topic is not None:
            keep_visible = bool(topic.get("keep_staff_visible_on_claim"))
            support_roles = list((config.get("support_role_ids") if config else None) or [])
            if topic.get("id"):
                try:
                    rows = await bot.db.fetch(
                        "SELECT role_id FROM tickets.topic_support_roles WHERE topic_id = $1",
                        topic["id"],
                    )
                    support_roles.extend([r["role_id"] for r in rows])
                except Exception:
                    pass

            try:
                for role_id in set(support_roles):
                    role = guild.get_role(role_id)
                    if role:
                        if keep_visible:
                            can_speak = topic.get("staff_can_speak_on_claim")
                            await channel.set_permissions(
                                role, view_channel=True, send_messages=bool(can_speak)
                            )
                        else:
                            # Deny view for all support roles — only claimer + creator can see
                            await channel.set_permissions(role, view_channel=False)

                # Explicitly grant creator view (their role perms may be denied now)
                ticket_creator = guild.get_member(ticket["user_id"])
                if ticket_creator:
                    await channel.set_permissions(
                        ticket_creator, view_channel=True, send_messages=True
                    )

                # Grant claimer explicit access
                await channel.set_permissions(user, view_channel=True, send_messages=True)
            except discord.HTTPException:
                pass

        # --- Claim effect: rename or hide (category move) ---
        if effect == "hide":
            pass  # permission changes already handled above

        elif effect == "rename":
            rename_template = topic.get("claim_rename_template") if topic else None
            if not rename_template:
                rename_template = "claimed-{user}"
            new_name = rename_template.replace("{user}", user.name).replace(
                "{user.name}", user.name
            )
            try:
                await channel.edit(name=new_name[:100])
            except discord.HTTPException:
                pass

    else:
        # --- UNCLAIM ---
        if topic and topic.get("category_id"):
            cat = guild.get_channel(int(topic["category_id"]))
            if isinstance(cat, discord.CategoryChannel):
                try:
                    await channel.edit(category=cat)
                    await channel.edit(sync_permissions=True)
                except discord.HTTPException:
                    pass
        else:
            try:
                await channel.edit(sync_permissions=True)
            except discord.HTTPException:
                pass

        ticket_creator = guild.get_member(ticket["user_id"])
        if ticket_creator:
            try:
                await channel.set_permissions(ticket_creator, view_channel=True, send_messages=True)
            except discord.HTTPException:
                pass

        try:
            await channel.set_permissions(user, overwrite=None)
        except discord.HTTPException:
            pass

        support_roles = list(config.get("support_role_ids") or [])
        if topic and topic.get("id"):
            try:
                rows = await bot.db.fetch(
                    "SELECT role_id FROM tickets.topic_support_roles WHERE topic_id = $1",
                    topic["id"],
                )
                support_roles.extend([r["role_id"] for r in rows])
            except Exception:
                pass
        try:
            for role_id in set(support_roles):
                role = guild.get_role(role_id)
                if role:
                    await channel.set_permissions(role, view_channel=True, send_messages=True)
        except discord.HTTPException:
            pass

        if effect == "rename":
            creator = guild.get_member(ticket["user_id"])
            creator_name = creator.name if creator else str(ticket["user_id"])
            try:
                await channel.edit(name=f"ticket-{creator_name}"[:100])
            except discord.HTTPException:
                pass
