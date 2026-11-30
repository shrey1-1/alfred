# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

import json

from cogs.setup.modules._header import *
from bot.slug.compat import is_dangerous


def role_grant_problem(role: discord.Role, member: discord.Member) -> str | None:
    """Why `member` may not have applications hand out `role` (a locale key), or None.

    slug let anyone with Manage Server pick any role, including Administrator, and
    any reviewer then gave it out. Checked when the role is set and again on approval.
    """
    if role.is_default() or role.managed or not role.is_assignable():
        return "config.application.settings.role_unassignable"
    if is_dangerous(role):
        return "config.application.settings.role_dangerous"
    if member.id != member.guild.owner_id and role >= member.top_role:
        return "config.application.settings.role_above_you"
    return None


VALID_FIELD_TYPES = (
    "short_text",
    "long_text",
    "checkbox",
    "checkbox_group",
    "radio",
    "select",
    "role_select",
    "user_select",
    "channel_select",
    "file_upload",
)

FIELD_TYPE_ALIASES = {
    "short": "short_text",
    "text": "short_text",
    "long": "long_text",
    "paragraph": "long_text",
    "checkboxgroup": "checkbox_group",
    "checkboxes": "checkbox_group",
    "multi": "checkbox_group",
    "radiogroup": "radio",
    "radiobutton": "radio",
    "radiobuttons": "radio",
    "dropdown": "select",
    "roleselect": "role_select",
    "role": "role_select",
    "userselect": "user_select",
    "user": "user_select",
    "channelselect": "channel_select",
    "channel": "channel_select",
    "file": "file_upload",
    "files": "file_upload",
    "upload": "file_upload",
}

RESUBMIT_MODES = ("unlimited", "pending", "once")

FORMS_LIMIT = 25
FIELDS_LIMIT = 9


def resolve_field_type(raw: str) -> Optional[str]:
    key = (raw or "").strip().lower().replace(" ", "_")
    if key in VALID_FIELD_TYPES:
        return key
    return FIELD_TYPE_ALIASES.get(key.replace("_", ""))


def load_config(value) -> dict:
    if isinstance(value, str):
        try:
            return json.loads(value) or {}
        except (ValueError, TypeError):
            return {}
    return dict(value) if value else {}


def load_responses(value) -> list:
    if isinstance(value, str):
        try:
            return json.loads(value) or []
        except (ValueError, TypeError):
            return []
    return list(value) if value else []


FILE_TYPE_GROUPS = {
    "images": ["png", "jpg", "jpeg", "gif", "webp", "bmp", "heic"],
    "videos": ["mp4", "mov", "webm", "mkv", "avi"],
    "audio": ["mp3", "wav", "ogg", "flac", "m4a"],
    "documents": ["pdf", "doc", "docx", "txt", "rtf", "odt"],
    "archives": ["zip", "rar", "7z", "tar", "gz"],
}


def parse_options(cfg: dict) -> list[dict]:
    raw = cfg.get("options", [])
    parsed: list[dict] = []
    if isinstance(raw, str):
        raw = [o.strip() for o in raw.split(",") if o.strip()]
    if isinstance(raw, list):
        for o in raw:
            if isinstance(o, dict):
                label = str(o.get("label") or o.get("value") or "").strip()
                if not label:
                    continue
                parsed.append(
                    {
                        "label": label[:100],
                        "value": str(o.get("value") or label)[:100],
                        "description": (
                            str(o["description"])[:100] if o.get("description") else None
                        ),
                        "emoji": (str(o["emoji"]) if o.get("emoji") else None),
                    }
                )
            elif isinstance(o, str) and o.strip():
                parsed.append(
                    {
                        "label": o.strip()[:100],
                        "value": o.strip()[:100],
                        "description": None,
                        "emoji": None,
                    }
                )
    if not parsed:
        parsed = [{"label": "Option 1", "value": "option_1", "description": None, "emoji": None}]
    return parsed[:10]


def resolve_select_bounds(cfg: dict, *, required: bool, option_count: int) -> tuple[int, int]:
    sel = cfg.get("select") or {}
    default_min = 1 if required else 0
    try:
        lo = int(sel.get("min", default_min))
    except (TypeError, ValueError):
        lo = default_min
    try:
        hi = int(sel.get("max", 1))
    except (TypeError, ValueError):
        hi = 1
    lo = max(0, lo)
    hi = max(1, hi)
    if option_count:
        hi = min(hi, option_count)
    lo = min(lo, hi)
    return lo, hi


def file_rules(cfg: dict) -> dict:
    """Normalized file-upload constraints from config.file with defaults."""
    f = cfg.get("file") or {}
    types = f.get("types") or []
    if isinstance(types, str):
        types = [t.strip().lower().lstrip(".") for t in types.split(",") if t.strip()]
    else:
        types = [str(t).strip().lower().lstrip(".") for t in types if str(t).strip()]
    try:
        max_mb = int(f.get("max_mb", 0)) or 0
    except (TypeError, ValueError):
        max_mb = 0
    try:
        lo = max(0, int(f.get("min", 0)))
    except (TypeError, ValueError):
        lo = 0
    try:
        hi = max(1, int(f.get("max", 1)))
    except (TypeError, ValueError):
        hi = 1
    return {
        "types": types,
        "image_only": bool(f.get("image_only", False)),
        "max_mb": max_mb,
        "min": min(lo, hi),
        "max": hi,
    }


class BaseApplicationMixin(MixinMeta):
    """Shared DB accessors for the application system."""

    async def _app_form(self, guild_id: int, name: str) -> Optional[dict]:
        row = await self.bot.db.fetchrow(
            "SELECT * FROM applications.forms WHERE guild_id = $1 AND LOWER(name) = LOWER($2)",
            guild_id,
            name,
        )
        return dict(row) if row else None

    async def _app_form_by_id(self, form_id: int) -> Optional[dict]:
        row = await self.bot.db.fetchrow("SELECT * FROM applications.forms WHERE id = $1", form_id)
        return dict(row) if row else None

    async def _app_forms(self, guild_id: int) -> list[dict]:
        rows = await self.bot.db.fetch(
            "SELECT * FROM applications.forms WHERE guild_id = $1 ORDER BY name",
            guild_id,
        )
        return [dict(r) for r in rows]

    async def _app_fields(self, form_id: int) -> list[dict]:
        rows = await self.bot.db.fetch(
            'SELECT * FROM applications.fields WHERE form_id = $1 ORDER BY "position", id',
            form_id,
        )
        return [dict(r) for r in rows]
