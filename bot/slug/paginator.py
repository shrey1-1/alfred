# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations
from contextlib import suppress
from inspect import isawaitable
from math import ceil
from typing import (
    Awaitable,
    TYPE_CHECKING,
    List,
    Optional,
    Union,
    Callable,
    cast,
)

from discord import (
    ButtonStyle,
    HTTPException,
    Interaction,
    Message,
    Embed,
    TextStyle,
    File,
)
from discord.ui import (
    TextInput,
    Modal,
)
from discord.utils import as_chunks

from bot.slug.compat import COLORS, EMOJIS
from discord import ButtonStyle
from discord.ui import Button as OriginalButton
from discord.ui import View as OriginalView


# from slug bot/pipeline/tools.py (only what this paginator uses)
class View(OriginalView):
    ctx: "Context"

    async def callback(self, interaction: Interaction, button: OriginalButton):
        raise NotImplementedError

    async def on_timeout(self) -> None:
        self.stop()

    async def interaction_check(self, interaction: Interaction) -> bool:
        if interaction.user != self.ctx.author:
            # slug patched interaction.warn onto discord.py; a private reply does the same
            await interaction.response.send_message(
                "You are **not** the author of this embed!", ephemeral=True
            )
        return interaction.user == self.ctx.author


class Button(OriginalButton):
    view: View
    custom_id: str

    def __init__(
        self,
        *,
        style=ButtonStyle.gray,
        label=None,
        disabled=False,
        custom_id=None,
        url=None,
        emoji=None,
        row=None,
    ):
        super().__init__(
            style=style,
            label=label,
            disabled=disabled,
            custom_id=custom_id,
            url=url,
            emoji=emoji,
            row=row,
        )

    async def callback(self, interaction: Interaction):
        await self.view.callback(interaction, self)


if TYPE_CHECKING:
    from bot.slug.compat import Context


class PageNavigationModal(Modal):
    def __init__(self, paginator, max_pages: int, translations: dict):
        super().__init__(title=translations.get("TITLE", "Page Navigation"), timeout=300)
        self.paginator = paginator
        self.max_pages = max_pages
        self.translations = translations

        self.page_input = TextInput(
            label=translations.get("LABEL_FMT", f"Enter page number (1-{max_pages})"),
            placeholder=translations.get("PLACEHOLDER", "e.g., 5"),
            min_length=1,
            max_length=len(str(max_pages)),
            required=True,
            style=TextStyle.short,
        )
        self.add_item(self.page_input)

    async def on_submit(self, interaction: Interaction):
        try:
            page_num = int(self.page_input.value)
            if 1 <= page_num <= self.max_pages:
                self.paginator.index = page_num - 1
                page = self.paginator.entries[self.paginator.index]
                is_embed_list = isinstance(page, list) and page and isinstance(page[0], Embed)
                is_embed = isinstance(page, Embed)
                edit_kwargs = {
                    "content": None if (is_embed or is_embed_list) else page,
                    "view": self.paginator,
                }
                if is_embed:
                    edit_kwargs["embed"] = page
                elif is_embed_list:
                    edit_kwargs["embeds"] = page
                else:
                    edit_kwargs["embeds"] = []
                await self.paginator.message.edit(**edit_kwargs)
                msg = self.translations.get("NAVIGATED_FMT", "Navigated to page {page_num}").format(
                    page_num=page_num
                )
                await interaction.response.send_message(msg, ephemeral=True)
            else:
                msg = self.translations.get(
                    "INVALID_RANGE_FMT", f"Please enter a number between 1 and {self.max_pages}"
                )
                await interaction.response.send_message(msg, ephemeral=True)
        except ValueError:
            msg = self.translations.get("INVALID_NUMBER", "Please enter a valid number")
            await interaction.response.send_message(msg, ephemeral=True)


class Paginator(View):
    __slots__ = ("ctx", "entries", "message", "index", "file_factory")

    def __init__(
        self,
        ctx: "Context",
        *,
        entries: List[Union[str, dict, Embed, List[Embed]]],
        embed: Optional[Embed] = None,
        per_page: int = 10,
        counter: bool = True,
        hide_index: bool = False,
        hide_page_text: bool = False,
        file_factory: Optional[Callable[[int], Union[List[File], Awaitable[List[File]]]]] = None,
    ):
        super().__init__(timeout=300)
        self.ctx = ctx
        self.file_factory = file_factory
        self.hide_page_text = hide_page_text
        self.entries = self.prepare_entries(entries, embed, per_page, counter, hide_index)
        self.message: Optional[Message] = None
        self.index: int = 0
        self.add_buttons()

    async def interaction_check(self, interaction: Interaction) -> bool:
        if interaction.user != self.ctx.author:
            msg = await self.ctx.tr("ui.paginator.unauthorized_interaction")
            await interaction.response.send_message(
                embed=Embed(
                    color=COLORS.WARN,
                    description=f"{EMOJIS.CONTEXT.WARN} {msg}",
                ),
                ephemeral=True,
            )
            return False
        return True

    async def on_timeout(self) -> None:
        if self.message:
            with suppress(HTTPException):
                await self.message.edit(view=None)
        self.stop()

    def add_buttons(self) -> None:
        buttons = (
            ("previous", EMOJIS.PAGINATOR.LEFT or "⬅️", ButtonStyle.secondary),
            ("next", EMOJIS.PAGINATOR.RIGHT or "➡️", ButtonStyle.secondary),
            ("navigation", EMOJIS.PAGINATOR.FILTER or "🔢", ButtonStyle.primary),
            ("cancel", EMOJIS.PAGINATOR.DENY or "⏹️", ButtonStyle.danger),
        )
        for custom_id, emoji, style in buttons:
            self.add_item(Button(custom_id=custom_id, style=style, emoji=emoji))

    @staticmethod
    def _format_footer(footer, compiled_len: int, pages: int) -> tuple[str, str | None]:
        page_text = f"Page {compiled_len + 1} of {pages:,}"
        if not footer or not footer.text:
            return page_text, None
        return " \u2022 ".join([page_text, footer.text]), footer.icon_url

    def prepare_entries(
        self,
        entries: List[Union[str, dict, Embed, List[Embed]]],
        embed: Optional[Embed],
        per_page: int,
        counter: bool,
        hide_index: bool = False,
    ) -> List[Union[str, Embed, List[Embed]]]:
        if not entries and embed:
            return [embed]

        compiled: List[Union[str, Embed, List[Embed]]] = []
        pages = ceil(len(entries) / per_page) if entries else 1

        if entries and isinstance(entries[0], str):
            entries = cast(List[str], entries)
            return [
                f"({i + 1}/{len(entries)}) {entry}"
                if "page" not in entry and counter and not hide_index
                else entry.format(page=i + 1, pages=len(entries))
                for i, entry in enumerate(entries)
            ]

        elif entries and isinstance(entries[0], dict) and embed:
            entries = cast(List[dict], entries)
            for chunk in as_chunks(entries, per_page):
                entry = embed.copy()
                if not entry.color:
                    entry.color = self.ctx.color
                for field in chunk:
                    entry.add_field(**field)
                if pages > 1 and not self.hide_page_text:
                    text, icon_url = self._format_footer(entry.footer, len(compiled), pages)
                    entry.set_footer(text=text, icon_url=icon_url)
                compiled.append(entry)

        elif entries and isinstance(entries[0], Embed):
            for entry in entries:
                entry = cast(Embed, entry)
                if not entry.color:
                    entry.color = self.ctx.color
                if len(entries) > 1 and not self.hide_page_text:
                    text, icon_url = self._format_footer(entry.footer, len(compiled), len(entries))
                    entry.set_footer(text=text, icon_url=icon_url)
                compiled.append(entry)

        elif entries and isinstance(entries[0], list):
            for entry_list in entries:
                entry_list = cast(List[Embed], entry_list)
                if len(entries) > 1 and not self.hide_page_text and entry_list:
                    last_embed = entry_list[-1]
                    if isinstance(last_embed, Embed):
                        text, icon_url = self._format_footer(
                            last_embed.footer, len(compiled), len(entries)
                        )
                        last_embed.set_footer(text=text, icon_url=icon_url)
                compiled.append(entry_list)

        return compiled

    async def _page_files(self, index: int, files: Optional[List[File]] = None) -> List[File]:
        if not self.file_factory:
            return files or []

        result = self.file_factory(index)
        if isawaitable(result):
            result = await result
        return result or []

    async def start(self, content: str = None, files: Optional[List[File]] = None) -> Message:
        if not self.entries:
            raise ValueError("no entries were provided")
        page = self.entries[self.index]
        is_embed_list = isinstance(page, list) and page and isinstance(page[0], Embed)
        is_embed = isinstance(page, Embed)
        page_files = await self._page_files(self.index, files)

        send_kwargs = {
            "content": content or (None if (is_embed or is_embed_list) else page),
            "files": page_files or [],
        }
        if is_embed:
            send_kwargs["embed"] = page
        elif is_embed_list:
            send_kwargs["embeds"] = page

        if len(self.entries) != 1:
            send_kwargs["view"] = self

        self.message = await self.ctx.send(**send_kwargs)
        return self.message

    async def callback(self, interaction: Interaction, button: Button) -> None:
        match button.custom_id:
            case "previous":
                self.index = len(self.entries) - 1 if self.index <= 0 else self.index - 1
                await self.update_message(interaction)
            case "next":
                self.index = 0 if self.index >= (len(self.entries) - 1) else self.index + 1
                await self.update_message(interaction)
            case "navigation":
                await self._handle_navigation(interaction)
            case "cancel":
                await interaction.response.defer()
                with suppress(HTTPException):
                    await self.message.delete()
                    await self.ctx.message.delete()
                self.stop()

    async def update_message(self, interaction: Interaction):
        await interaction.response.defer()
        page = self.entries[self.index]
        is_embed_list = isinstance(page, list) and page and isinstance(page[0], Embed)
        is_embed = isinstance(page, Embed)
        kwargs = {
            "content": None if (is_embed or is_embed_list) else page,
            "view": self,
        }
        if is_embed:
            kwargs["embed"] = page
        elif is_embed_list:
            kwargs["embeds"] = page
        else:
            kwargs["embeds"] = []

        if self.file_factory:
            kwargs["attachments"] = await self._page_files(self.index)
        with suppress(HTTPException):
            await self.message.edit(**kwargs)

    async def _handle_navigation(self, interaction: Interaction) -> None:
        max_pages = len(self.entries)
        translations = {
            "TITLE": await self.ctx.tr("ui.paginator.modal_title"),
            "LABEL_FMT": await self.ctx.tr("ui.paginator.modal_label_fmt", max_pages=max_pages),
            "PLACEHOLDER": await self.ctx.tr("ui.paginator.modal_placeholder"),
            "NAVIGATED_FMT": await self.ctx.tr("ui.paginator.navigation_success"),
            "INVALID_RANGE_FMT": await self.ctx.tr(
                "ui.paginator.invalid_range", max_pages=max_pages
            ),
            "INVALID_NUMBER": await self.ctx.tr("ui.paginator.invalid_number"),
        }
        modal = PageNavigationModal(self, len(self.entries), translations)
        await interaction.response.send_modal(modal)
