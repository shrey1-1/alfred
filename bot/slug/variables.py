# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Template variables ({user.name} etc.) for tags.
# ruff: noqa: E501, UP006, UP035, UP045
from __future__ import annotations

from datetime import datetime
from typing import *  # noqa: F403

from discord import *  # noqa: F403
from discord.utils import escape_markdown


def comma(value) -> str:
    return f"{int(value):,}"


def ordinal(value) -> str:
    n = int(value)
    suffix = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def format_timestamp(dt: datetime) -> str:
    return dt.strftime("%m/%d/%Y, %I:%M %p")


def resolve_variables(script: str, **kwargs) -> str:
    if guild := kwargs.get("guild"):
        member_count = guild.member_count or len(guild.members)
        replacements = {
            "{guild}": str(guild),
            "{guild.id}": str(guild.id),
            "{guild.name}": str(guild.name),
            "{guild.icon}": str(guild.icon or "https://cdn.discordapp.com/embed/avatars/1.png"),
            "{guild.banner}": str(guild.banner or "No banner"),
            "{guild.splash}": str(guild.splash or "No splash"),
            "{guild.discovery_splash}": str(guild.discovery_splash or "No discovery splash"),
            "{guild.owner}": str(guild.owner),
            "{guild.owner_id}": str(guild.owner_id),
            "{guild.count}": str(comma(member_count)),
            "{guild.members}": str(comma(member_count)),
            "{len(guild.members)}": str(comma(member_count)),
            "{guild.channels}": str(comma(len(guild.channels))),
            "{guild.channel_count}": str(comma(len(guild.channels))),
            "{guild.category_channels}": str(comma(len(guild.categories))),
            "{guild.category_channel_count}": str(comma(len(guild.categories))),
            "{guild.text_channels}": str(comma(len(guild.text_channels))),
            "{guild.text_channel_count}": str(comma(len(guild.text_channels))),
            "{guild.voice_channels}": str(comma(len(guild.voice_channels))),
            "{guild.voice_channel_count}": str(comma(len(guild.voice_channels))),
            "{guild.roles}": str(comma(len(guild.roles))),
            "{guild.role_count}": str(comma(len(guild.roles))),
            "{guild.emojis}": str(comma(len(guild.emojis))),
            "{guild.emoji_count}": str(comma(len(guild.emojis))),
            "{guild.created_at}": format_timestamp(guild.created_at),
            "{unix(guild.created_at)}": str(int(guild.created_at.timestamp())),
            "{guild.boost_count}": str(comma(guild.premium_subscription_count)),
            "{guild.vanity}": str(guild.vanity_url_code or "None"),
        }

        for k, v in replacements.items():
            script = script.replace(k, v)

    if channel := kwargs.get("channel"):
        if isinstance(channel, TextChannel):
            script = (
                script.replace("{channel}", str(channel))
                .replace("{channel.id}", str(channel.id))
                .replace("{channel.type}", str(channel.type))
                .replace("{channel.position}", str(channel.position))
                .replace("{channel.category}", str(channel.category))
                .replace("{channel.category.id}", str(channel.category.id))
                .replace("{channel.category.name}", str(channel.category.name))
                .replace("{channel.slowmode_delay}", str(channel.slowmode_delay))
                .replace("{channel.mention}", str(channel.mention))
                .replace("{channel.name}", str(channel.name))
                .replace("{channel.topic}", str(channel.topic))
                .replace("{channel.created_at}", format_timestamp(channel.created_at))
                .replace("{unix(channel.created_at)}", str(int(channel.created_at.timestamp())))
            )

    if role := kwargs.get("role"):
        script = (
            script.replace("{role}", str(role))
            .replace("{role.id}", str(role.id))
            .replace("{role.mention}", str(role.mention))
            .replace("{role.name}", str(role.name))
            .replace("{role.color}", str(role.color))
            .replace("{role.created_at}", format_timestamp(role.created_at))
            .replace("{unix(role.created_at)}", str(int(role.created_at.timestamp())))
            .replace("{role.position}", str(role.position))
        )

    if roles := kwargs.get("roles"):
        script = script.replace("{roles}", " ".join(map(str, roles)))

    if user := kwargs.get("user"):
        script = script.replace("{member", "{user")
        script = (
            script.replace("{user}", str(user))
            .replace("{user.id}", str(user.id))
            .replace("{user.mention}", str(user.mention))
            .replace("{user.name}", str(user.name))
            .replace("{user.bot}", "Yes" if user.bot else "No")
            .replace("{user.color}", str(user.color))
            .replace("{user.avatar}", str(user.display_avatar))
            .replace("{user.nickname}", str(user.display_name))
            .replace("{user.nick}", str(user.display_name))
            .replace("{user.created_at}", format_timestamp(user.created_at))
            .replace("{unix(user.created_at)}", str(int(user.created_at.timestamp())))
        )

        if isinstance(user, Member):
            script = (
                script.replace("{user.joined_at}", format_timestamp(user.joined_at))
                .replace("{unix(user.joined_at)}", str(int(user.joined_at.timestamp())))
                .replace("{user.boost}", "Yes" if user.premium_since else "No")
                .replace(
                    "{user.boosted_at}",
                    format_timestamp(user.premium_since) if user.premium_since else "Never",
                )
                .replace(
                    "{unix(user.boosted_at)}",
                    str(int(user.premium_since.timestamp())) if user.premium_since else "Never",
                )
                .replace(
                    "{user.boost_since}",
                    format_timestamp(user.premium_since) if user.premium_since else "Never",
                )
            )

    if moderator := kwargs.get("moderator"):
        script = (
            script.replace("{moderator}", str(moderator))
            .replace("{moderator.id}", str(moderator.id))
            .replace("{moderator.mention}", str(moderator.mention))
            .replace("{moderator.name}", str(moderator.name))
            .replace("{moderator.bot}", "Yes" if moderator.bot else "No")
            .replace("{moderator.color}", str(moderator.color))
            .replace("{moderator.avatar}", str(moderator.display_avatar))
            .replace("{moderator.nickname}", str(moderator.display_name))
            .replace("{moderator.nick}", str(moderator.display_name))
            .replace("{moderator.created_at}", format_timestamp(moderator.created_at))
            .replace("{unix(moderator.created_at)}", str(int(moderator.created_at.timestamp())))
        )

        if isinstance(moderator, Member):
            join_pos = (
                sorted(moderator.guild.members, key=lambda m: m.joined_at).index(moderator) + 1
            )

            script = (
                script.replace("{moderator.joined_at}", format_timestamp(moderator.joined_at))
                .replace("{unix(moderator.joined_at)}", str(int(moderator.joined_at.timestamp())))
                .replace("{moderator.join_position}", str(join_pos))
                .replace("{suffix(moderator.join_position)}", ordinal(join_pos))
                .replace("{moderator.boost}", "Yes" if moderator.premium_since else "No")
                .replace(
                    "{moderator.boosted_at}",
                    format_timestamp(moderator.premium_since)
                    if moderator.premium_since
                    else "Never",
                )
            )

    if case_id := kwargs.get("case_id"):
        script = (
            script.replace("{case}", str(case_id))
            .replace("{case.id}", str(case_id))
            .replace("{case_id}", str(case_id))
        )

    for key in (
        "reason",
        "duration",
        "image",
        "option",
        "text",
        "name",
        "color",
        "tags",
        "tag_count",
    ):
        if key in kwargs:
            value = kwargs[key]
            script = script.replace(f"{{{key}}}", str(value)).replace(f"{{colour}}", str(value))
        elif key in ("tags", "tag_count"):
            script = script.replace(f"{{{key}}}", "0")

    if emoji := kwargs.get("emoji"):
        script = (
            script.replace("{emoji}", str(emoji))
            .replace("{emoji.id}", str(emoji.id))
            .replace("{emoji.name}", str(emoji.name))
            .replace("{emoji.animated}", "Yes" if emoji.animated else "No")
            .replace("{emoji.url}", str(emoji.url))
        )

    if emojis := kwargs.get("emojis"):
        script = script.replace("{emojis}", str(emojis))

    if sticker := kwargs.get("sticker"):
        script = (
            script.replace("{sticker}", str(sticker))
            .replace("{sticker.id}", str(sticker.id))
            .replace("{sticker.name}", str(sticker.name))
            .replace("{sticker.animated}", "Yes" if sticker.animated else "No")
            .replace("{sticker.url}", str(sticker.url))
        )

    if "hoist" in kwargs:
        script = script.replace("{hoist}", "Yes" if kwargs["hoist"] else "No")
        script = script.replace("{hoisted}", "Yes" if kwargs["hoist"] else "No")

    if "mentionable" in kwargs:
        script = script.replace("{mentionable}", "Yes" if kwargs["mentionable"] else "No")

    if lastfm := kwargs.get("lastfm"):
        script = (
            script.replace("{lastfm}", lastfm.name)
            .replace("{lastfm.name}", lastfm.name)
            .replace("{lastfm.url}", lastfm.url)
            .replace("{lastfm.avatar}", lastfm.avatar or "")
            .replace("{lastfm.plays}", str(comma(lastfm.scrobbles)))
            .replace("{lastfm.scrobbles}", str(comma(lastfm.scrobbles)))
            .replace("{lastfm.library}", str(comma(lastfm.scrobbles)))
            .replace("{lastfm.library.artists}", str(comma(lastfm.artists)))
            .replace("{lastfm.library.albums}", str(comma(lastfm.albums)))
            .replace("{lastfm.library.tracks}", str(comma(lastfm.tracks)))
        )

    for key in ("artist", "album", "track"):
        if obj := kwargs.get(key):
            name = escape_markdown(obj.name)
            script = (
                script.replace(f"{{{key}}}", name)
                .replace(f"{{{key}.name}}", name)
                .replace(f"{{{key}.url}}", obj.url)
                .replace(f"{{{key}.image}}", obj.image or "")
                .replace(f"{{{key}.cover}}", getattr(obj, "cover", obj.image or ""))
                .replace(f"{{lower({key})}}", name.lower())
                .replace(f"{{upper({key})}}", name.upper())
                .replace(f"{{title({key})}}", name.title())
            )

    return script
