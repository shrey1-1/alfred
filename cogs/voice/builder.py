# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
import discord
from discord.ui import (
    ActionRow,
    Button,
    Container,
    LayoutView,
    MediaGallery,
    Section,
    Select,
    Separator,
    TextDisplay,
    Thumbnail,
)

from .interface import INTERFACE_BUTTON_HANDLERS, Interface, InterfaceChecks


def _accent(layout: dict):
    raw = (layout.get("color") or "").strip().lstrip("#")
    if not raw:
        return None
    try:
        return int(raw, 16)
    except ValueError:
        return None


def _emoji(value: str):
    value = (value or "").strip()
    if not value:
        return None
    if value.startswith("<"):
        try:
            return discord.PartialEmoji.from_str(value)
        except Exception:
            return None
    return value


def normalize_layout(layout: dict) -> list:
    components = list(layout.get("components") or [])

    heading = []
    if title := (layout.get("title") or "").strip():
        heading.append(f"### {title}")
    if description := (layout.get("description") or "").strip():
        heading.append(description)

    legacy: list = []
    if heading:
        legacy.append(
            {
                "type": "text",
                "content": "\n".join(heading),
                "thumbnail": (layout.get("thumbnail") or "").strip(),
            }
        )
        legacy.append({"type": "separator", "divider": True})

    if image := (layout.get("image") or "").strip():
        legacy.append({"type": "gallery", "items": [{"url": image}]})

    return legacy + components


def _button(bot, item: dict) -> Button:
    action = item.get("action") or "information"
    handler = INTERFACE_BUTTON_HANDLERS.get(action)
    custom_id = f"voicemaster:{action}"

    if handler is None:
        return Button(
            style=discord.ButtonStyle(item.get("style", 2)),
            label=item.get("label", "") or None,
            emoji=_emoji(item.get("emoji")),
            custom_id=custom_id,
            disabled=True,
        )

    from .interface import InterfaceButton

    button = InterfaceButton(bot, action, item.get("label", "") or None, handler)
    button.style = discord.ButtonStyle(item.get("style", 2))
    if "emoji" in item:
        button.emoji = _emoji(item["emoji"])
    return button


def _select(item: dict) -> Select:
    options = [
        discord.SelectOption(
            label=opt.get("label", "Option"),
            value=opt.get("action", "information"),
            description=opt.get("description", "") or None,
            emoji=_emoji(opt.get("emoji")),
        )
        for opt in item.get("options", [])
    ]
    if not options:
        return None
    return Select(
        custom_id="voicemaster:menu",
        placeholder=item.get("placeholder", "More options..."),
        min_values=1,
        max_values=1,
        options=options,
    )


class CustomInterface(InterfaceChecks, LayoutView):
    def __init__(self, bot, layout: dict):
        self.bot = bot
        super().__init__(timeout=None)

        container = Container(accent_colour=_accent(layout))

        rows: dict[int, ActionRow] = {}

        for item in normalize_layout(layout):
            type_ = item.get("type", "button")

            if type_ == "button":
                index = int(item.get("row") or 0)
                row = rows.get(index)
                if row is None:
                    row = rows[index] = ActionRow()
                    container.add_item(row)
                row.add_item(_button(bot, item))
            elif type_ == "dropdown":
                if (select := _select(item)) is not None:
                    container.add_item(ActionRow(select))
            elif type_ == "text":
                if content := (item.get("content") or "").strip():
                    if thumbnail := (item.get("thumbnail") or "").strip():
                        container.add_item(
                            Section(TextDisplay(content), accessory=Thumbnail(thumbnail))
                        )
                    else:
                        container.add_item(TextDisplay(content))
            elif type_ == "separator":
                container.add_item(Separator(visible=item.get("divider", True)))
            elif type_ == "gallery":
                urls = [
                    url
                    for entry in item.get("items", [])
                    if (url := (entry.get("url") or "").strip())
                ]
                if urls:
                    gallery = MediaGallery()
                    for url in urls:
                        gallery.add_item(media=url)
                    container.add_item(gallery)

        self.add_item(container)


def build_custom_interface_view(bot, layout: dict) -> LayoutView:
    if not layout.get("components"):
        return Interface(bot)

    return CustomInterface(bot, layout)
