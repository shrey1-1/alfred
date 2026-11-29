# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

import re
import secrets
import string

import discord


def generate_code() -> str:
    return "".join(secrets.choice(string.ascii_letters + string.digits) for _ in range(8))


def get_button_style(style: str) -> discord.ButtonStyle:
    return {
        "primary": discord.ButtonStyle.primary,
        "blue": discord.ButtonStyle.primary,
        "secondary": discord.ButtonStyle.secondary,
        "gray": discord.ButtonStyle.secondary,
        "grey": discord.ButtonStyle.secondary,
        "success": discord.ButtonStyle.success,
        "green": discord.ButtonStyle.success,
        "danger": discord.ButtonStyle.danger,
        "red": discord.ButtonStyle.danger,
    }.get(style.lower(), discord.ButtonStyle.primary)


def parse_emoji(
    emoji_str: str | None,
) -> discord.PartialEmoji | str | None:
    if not emoji_str:
        return None
    m = re.match(r"<(a?):(\w+):(\d+)>", emoji_str)
    if m:
        return discord.PartialEmoji(
            animated=bool(m.group(1)),
            name=m.group(2),
            id=int(m.group(3)),
        )
    if len(emoji_str) <= 2:
        return emoji_str
    return None
