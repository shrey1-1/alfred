# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

import sys
import traceback
from typing import Any, Dict, List, Optional

import discord
from discord import ButtonStyle, ChannelType, Interaction
from discord.ui import (
    ActionRow,
    Button,
    ChannelSelect,
    Container,
    LayoutView,
    Modal,
    Section,
    Select,
    Separator,
    TextDisplay,
    TextInput,
)

from bot.slug.compat import COLORS, EMOJIS
from cogs.setup.modules.logging.constants import CATEGORY_EVENTS, CATEGORY_NAMES
from cogs.setup.modules.logging.modals import EventChannelConfigModal
from cogs.setup.modules.logging.storage import LoggingDatabaseManager


class LoggingPageNavigationModal(Modal):
    def __init__(self, parent_view: Any, max_pages: int) -> None:
        super().__init__(title="Page Navigation", timeout=120)
        self.parent_view = parent_view
        self.max_pages = max_pages
        self.page_input = TextInput(
            label=f"Enter page number (1-{max_pages})",
            placeholder="e.g. 2",
            min_length=1,
            max_length=len(str(max_pages)),
            required=True,
        )
        self.add_item(self.page_input)

    async def on_submit(self, interaction: Interaction) -> None:
        try:
            val = int(self.page_input.value)
            if 1 <= val <= self.max_pages:
                self.parent_view.current_page = val - 1
                if hasattr(self.parent_view, "pending_selected_sub_events"):
                    self.parent_view.pending_selected_sub_events = []
                new_v = await self.parent_view.build_view(interaction=interaction)
                await interaction.response.edit_message(embed=None, view=new_v)
            else:
                embed = discord.Embed(
                    color=COLORS.WARN,
                    description=f"{EMOJIS.CONTEXT.WARN} Please enter a number between 1 and {self.max_pages}.",
                )
                await interaction.response.send_message(embed=embed, ephemeral=True)
        except ValueError:
            embed = discord.Embed(
                color=COLORS.WARN,
                description=f"{EMOJIS.CONTEXT.WARN} Please enter a valid number.",
            )
            await interaction.response.send_message(embed=embed, ephemeral=True)


class BaseLoggingView(LayoutView):
    def __init__(
        self,
        author_id: int,
        timeout: float = 300.0,
        bot: Any = None,
    ) -> None:
        super().__init__(
            timeout=timeout,
        )
        self.author_id: int = author_id
        self.bot: Any = bot

    async def interaction_check(
        self,
        interaction: Interaction,
    ) -> bool:
        if interaction.user.id != self.author_id:
            embed = discord.Embed(
                color=COLORS.WARN,
                description=f"{EMOJIS.CONTEXT.WARN} Sorry, only <@{self.author_id}> can use these controls.",
            )
            await interaction.response.send_message(
                embed=embed,
                ephemeral=True,
            )
            return False
        return True

    async def on_error(
        self,
        interaction: Interaction,
        error: Exception,
        item: Any,
    ) -> None:
        print(
            f"[ERROR] View interaction error in {self.__class__.__name__} ({item}):",
            file=sys.stderr,
        )
        traceback.print_exception(
            type(error),
            error,
            error.__traceback__,
            file=sys.stderr,
        )
        if isinstance(error, discord.NotFound) and getattr(error, "code", None) == 10062:
            return
        if not interaction.response.is_done():
            try:
                embed = discord.Embed(
                    color=COLORS.WARN,
                    description=f"{EMOJIS.CONTEXT.WARN} Interaction error: `{error}`",
                )
                await interaction.response.send_message(
                    embed=embed,
                    ephemeral=True,
                )
            except discord.HTTPException:
                pass


class TrashButton(Button):
    def __init__(
        self,
        author_id: int,
    ) -> None:
        super().__init__(
            emoji=EMOJIS.CONTEXT.TRASH or "🗑️",
            style=ButtonStyle.gray,
        )
        self.author_id: int = author_id

    async def callback(
        self,
        interaction: Interaction,
    ) -> None:
        if interaction.user.id != self.author_id:
            embed = discord.Embed(
                color=COLORS.WARN,
                description=f"{EMOJIS.CONTEXT.WARN} Sorry, only <@{self.author_id}> can use this button.",
            )
            await interaction.response.send_message(
                embed=embed,
                ephemeral=True,
            )
            return
        await interaction.message.delete()


class CategoryPaginatorView(BaseLoggingView):
    def __init__(
        self,
        guild_id: int,
        author_id: int,
        selected_categories: List[str],
        bot: Any = None,
    ) -> None:
        super().__init__(
            author_id=author_id,
            bot=bot,
        )
        self.guild_id: int = guild_id
        self.selected_categories: List[str] = selected_categories
        self.current_page: int = 0
        self.staged_config: Dict[str, int] = {}
        self.pending_selected_sub_events: List[str] = []
        self._config_loaded: bool = False

    def get_pages(self) -> List[Dict[str, Any]]:
        pages: List[Dict[str, Any]] = []
        for category_key in self.selected_categories:
            category_name = CATEGORY_NAMES.get(category_key, category_key.capitalize())
            sub_events = list(CATEGORY_EVENTS.get(category_key, {}).items())
            if not sub_events:
                continue
            chunks = list(discord.utils.as_chunks(sub_events, 5))
            for idx, chunk in enumerate(chunks):
                pages.append(
                    {
                        "category_key": category_key,
                        "category_name": category_name,
                        "events": dict(chunk),
                        "all_sub_events": dict(sub_events),
                        "sub_page": idx + 1,
                        "sub_total": len(chunks),
                    }
                )
        return pages

    def get_current_category(self) -> str:
        pages = self.get_pages()
        if not pages:
            return self.selected_categories[0] if self.selected_categories else "messages"
        idx = min(self.current_page, len(pages) - 1)
        return pages[idx]["category_key"]

    async def has_unsaved_changes(self, interaction: Interaction) -> bool:
        if not self.staged_config:
            return False
        db_config = await LoggingDatabaseManager.load_guild_config_async(
            bot=interaction.client,
            guild_id=self.guild_id,
        )
        for code, ch_id in self.staged_config.items():
            existing_ch_id = db_config.mappings.get(code)
            if existing_ch_id != ch_id:
                return True
        return False

    def is_category_fully_configured(self, category_key: str) -> bool:
        sub_events = CATEGORY_EVENTS.get(category_key, {})
        if not sub_events:
            return True
        for event_code in sub_events.keys():
            if not self.staged_config.get(event_code):
                return False
        return True

    def advance_to_next_unconfigured_page(self) -> None:
        pages = self.get_pages()
        total_pages = len(pages)
        if total_pages <= 1:
            return
        for offset in range(1, total_pages):
            next_idx = (self.current_page + offset) % total_pages
            next_cat = pages[next_idx]["category_key"]
            if not self.is_category_fully_configured(next_cat):
                self.current_page = next_idx
                return

    async def build_view(
        self,
        interaction: Interaction,
    ) -> CategoryPaginatorView:
        self.clear_items()
        if not self._config_loaded:
            db_config = await LoggingDatabaseManager.load_guild_config_async(
                bot=self.bot or interaction.client,
                guild_id=self.guild_id,
            )
            if db_config and db_config.mappings:
                self.staged_config = dict(db_config.mappings)
            self._config_loaded = True

        view = CategoryPaginatorView(
            guild_id=self.guild_id,
            author_id=self.author_id,
            selected_categories=self.selected_categories,
            bot=self.bot or interaction.client,
        )
        view.current_page = self.current_page
        view.staged_config = self.staged_config
        view._config_loaded = True
        view.pending_selected_sub_events = self.pending_selected_sub_events

        pages = view.get_pages()
        if not pages:
            container = Container(
                TextDisplay("## Category Setup"),
                Separator(),
                TextDisplay("No sub-events found for the selected categories."),
                accent_color=COLORS.NEUTRAL,
            )
            view.add_item(container)
            return view

        if view.current_page >= len(pages):
            view.current_page = max(0, len(pages) - 1)

        page_data = pages[view.current_page]
        category_key = page_data["category_key"]
        category_name = page_data["category_name"]
        events_on_page = page_data["events"]
        all_sub_events = page_data["all_sub_events"]
        sub_page = page_data["sub_page"]
        sub_total = page_data["sub_total"]

        page_title_suffix = f" ({sub_page}/{sub_total})" if sub_total > 1 else ""

        container_elements: List[Any] = [
            TextDisplay(
                f"## Category Setup: {category_name}{page_title_suffix}\n"
                "Use the sub-events dropdown menu below to configure multiple events, or click the **Configure** button on the right of any event to set its channel directly."
            ),
            Separator(),
        ]

        for event_code, event_name in events_on_page.items():
            staged_id = view.staged_config.get(event_code)
            if staged_id:
                event_status = f"• **{event_name}**: <#{staged_id}> (`{staged_id}`)"
            else:
                event_status = f"• **{event_name}**: *Not Configured*"

            section_button = Button(
                label="Configure",
                style=ButtonStyle.secondary,
                emoji=EMOJIS.CONTEXT.ARROW or "✏️",
            )

            def make_event_callback(code: str):
                async def section_button_callback(inter: Interaction) -> None:
                    modal = EventChannelConfigModal(
                        category_key=category_key,
                        selected_sub_events=[code],
                        parent_view=view,
                    )
                    await inter.response.send_modal(modal)

                return section_button_callback

            section_button.callback = make_event_callback(event_code)
            container_elements.append(
                Section(
                    TextDisplay(event_status),
                    accessory=section_button,
                )
            )

        container_elements.append(Separator())
        container_elements.append(TextDisplay(f"Page {view.current_page + 1}/{len(pages)}"))

        options = [
            discord.SelectOption(
                label="All Events",
                value="all",
                description=f"Configure all events for {category_name}",
                default=("all" in view.pending_selected_sub_events),
            )
        ]
        options.extend(
            [
                discord.SelectOption(
                    label=name,
                    value=code,
                    default=(code in view.pending_selected_sub_events),
                )
                for code, name in all_sub_events.items()
            ]
        )

        if options:
            sub_select = Select(
                placeholder=f"Select sub-events for {category_name}...",
                min_values=1,
                max_values=len(options),
                options=options,
            )

            async def sub_select_callback(inter: Interaction) -> None:
                try:
                    selected_vals = sub_select.values
                    if "all" in selected_vals:
                        view.pending_selected_sub_events = ["all"]
                    else:
                        view.pending_selected_sub_events = selected_vals

                    modal = EventChannelConfigModal(
                        category_key=category_key,
                        selected_sub_events=view.pending_selected_sub_events,
                        parent_view=view,
                    )
                    await inter.response.send_modal(modal)
                except Exception as err:
                    print(f"[ERROR] sub_select_callback exception: {err}", file=sys.stderr)
                    traceback.print_exc()

            sub_select.callback = sub_select_callback
            container_elements.append(Separator())
            container_elements.append(ActionRow(sub_select))

        if len(pages) > 1:
            total_pages = len(pages)
            is_first = view.current_page == 0
            is_last = view.current_page == total_pages - 1

            prev_btn = Button(
                style=ButtonStyle.secondary,
                emoji=EMOJIS.PAGINATOR.LEFT or "⬅️",
                disabled=is_first,
            )

            async def prev_callback(inter: Interaction) -> None:
                view.current_page -= 1
                view.pending_selected_sub_events = []
                new_view = await view.build_view(interaction=inter)
                await inter.response.edit_message(embed=None, view=new_view)

            prev_btn.callback = prev_callback

            next_btn = Button(
                style=ButtonStyle.secondary,
                emoji=EMOJIS.PAGINATOR.RIGHT or "➡️",
                disabled=is_last,
            )

            async def next_callback(inter: Interaction) -> None:
                view.current_page += 1
                view.pending_selected_sub_events = []
                new_view = await view.build_view(interaction=inter)
                await inter.response.edit_message(embed=None, view=new_view)

            next_btn.callback = next_callback

            nav_btn = Button(
                style=ButtonStyle.primary,
                emoji=EMOJIS.PAGINATOR.FILTER or "🔢",
            )

            async def nav_callback(inter: Interaction) -> None:
                await inter.response.send_modal(
                    LoggingPageNavigationModal(parent_view=view, max_pages=total_pages)
                )

            nav_btn.callback = nav_callback

            container_elements.append(ActionRow(prev_btn, next_btn, nav_btn))

        has_unsaved = await view.has_unsaved_changes(interaction)
        if has_unsaved:
            save_button = Button(
                label="Save",
                style=ButtonStyle.primary,
                disabled=False,
            )
        else:
            save_button = Button(
                label="Saved",
                style=ButtonStyle.secondary,
                disabled=True,
            )

        async def save_callback(inter: Interaction) -> None:
            try:
                if not view.staged_config:
                    return

                config_model = await LoggingDatabaseManager.load_guild_config_async(
                    bot=inter.client,
                    guild_id=view.guild_id,
                )
                for event_code, channel_id in view.staged_config.items():
                    config_model.set_mapping(
                        event_code=event_code,
                        channel_id=channel_id,
                    )
                await LoggingDatabaseManager.save_guild_config_async(
                    bot=inter.client,
                    config=config_model,
                )

                view.pending_selected_sub_events = []
                view.advance_to_next_unconfigured_page()

                new_v = await view.build_view(interaction=inter)
                await inter.response.edit_message(embed=None, view=new_v)
            except Exception as err:
                print(f"[ERROR] save_callback exception: {err}", file=sys.stderr)
                traceback.print_exc()

        save_button.callback = save_callback

        done_button = Button(
            label="Done",
            style=ButtonStyle.success,
        )

        async def done_callback(inter: Interaction) -> None:
            try:
                if view.staged_config:
                    config_model = await LoggingDatabaseManager.load_guild_config_async(
                        bot=inter.client,
                        guild_id=view.guild_id,
                    )
                    for event_code, channel_id in view.staged_config.items():
                        config_model.set_mapping(
                            event_code=event_code,
                            channel_id=channel_id,
                        )
                    await LoggingDatabaseManager.save_guild_config_async(
                        bot=inter.client,
                        config=config_model,
                    )

                home_view = await MainLoggingHomeView(
                    guild_id=view.guild_id,
                    author_id=view.author_id,
                    bot=view.bot,
                ).build_home_view(interaction=inter)
                await inter.response.edit_message(embed=None, view=home_view)
            except Exception as err:
                print(f"[ERROR] done_callback exception: {err}", file=sys.stderr)
                traceback.print_exc()

        done_button.callback = done_callback

        back_button = Button(
            label="Back",
            style=ButtonStyle.secondary,
        )

        async def back_callback(inter: Interaction) -> None:
            view.pending_selected_sub_events = []
            setup_view = await CategorySelectView(
                guild_id=view.guild_id,
                author_id=view.author_id,
                bot=view.bot,
            ).build_select_view(interaction=inter)
            await inter.response.edit_message(embed=None, view=setup_view)

        back_button.callback = back_callback

        trash_button = TrashButton(author_id=view.author_id)

        container_elements.append(
            ActionRow(
                save_button,
                done_button,
                back_button,
                trash_button,
            )
        )

        container = Container(
            *container_elements,
            accent_color=COLORS.NEUTRAL,
        )
        view.add_item(container)
        return view


class ConfigurePaginatorView(BaseLoggingView):
    def __init__(
        self,
        guild_id: int,
        author_id: int,
        cat_grouped: Dict[str, List[tuple[str, str, int]]],
        bot: Any = None,
    ) -> None:
        super().__init__(
            author_id=author_id,
            bot=bot,
        )
        self.guild_id: int = guild_id
        self.cat_grouped: Dict[str, List[tuple[str, str, int]]] = cat_grouped
        self.configured_categories: List[str] = list(cat_grouped.keys())
        self.current_page: int = 0

    def get_pages(self) -> List[Dict[str, Any]]:
        pages: List[Dict[str, Any]] = []
        for cat_key, event_items in self.cat_grouped.items():
            cat_title = CATEGORY_NAMES.get(cat_key, cat_key.capitalize())
            chunks = list(discord.utils.as_chunks(event_items, 5))
            for idx, chunk in enumerate(chunks):
                pages.append(
                    {
                        "cat_key": cat_key,
                        "cat_title": cat_title,
                        "event_items": chunk,
                        "sub_page": idx + 1,
                        "sub_total": len(chunks),
                    }
                )
        return pages

    async def build_view(
        self,
        interaction: Interaction,
    ) -> ConfigurePaginatorView:
        self.clear_items()
        view = ConfigurePaginatorView(
            guild_id=self.guild_id,
            author_id=self.author_id,
            cat_grouped=self.cat_grouped,
            bot=self.bot or interaction.client,
        )
        view.current_page = self.current_page

        guild_name = interaction.guild.name if interaction and interaction.guild else "Server"

        pages = view.get_pages()

        if not pages:
            container = Container(
                TextDisplay(f"## Active Logging Configuration — {guild_name}"),
                Separator(),
                TextDisplay("No active logging channels are currently configured for this server."),
                Separator(),
                ActionRow(
                    Button(
                        label="Back",
                        style=ButtonStyle.secondary,
                        custom_id="cfg_empty_back",
                    ),
                    TrashButton(author_id=view.author_id),
                ),
                accent_color=COLORS.NEUTRAL,
            )

            async def empty_back_cb(inter: Interaction) -> None:
                home_view = await MainLoggingHomeView(
                    guild_id=view.guild_id,
                    author_id=view.author_id,
                    bot=view.bot,
                ).build_home_view(interaction=inter)
                await inter.response.edit_message(embed=None, view=home_view)

            container.children[-1].children[0].callback = empty_back_cb
            view.add_item(container)
            return view

        if view.current_page >= len(pages):
            view.current_page = max(0, len(pages) - 1)

        page_data = pages[view.current_page]
        current_cat_key = page_data["cat_key"]
        cat_title = page_data["cat_title"]
        event_items = page_data["event_items"]
        sub_page = page_data["sub_page"]
        sub_total = page_data["sub_total"]

        page_title_suffix = f" ({sub_page}/{sub_total})" if sub_total > 1 else ""

        container_elements: List[Any] = [
            TextDisplay(
                f"## Active Logging Configuration — {guild_name}\n**{cat_title}**{page_title_suffix}"
            ),
            Separator(),
        ]

        for event_code, event_name, channel_id in event_items:
            event_text = f"• **{event_name}**: <#{channel_id}> (`{channel_id}`)"
            edit_btn = Button(
                label="Edit",
                style=ButtonStyle.secondary,
                emoji=EMOJIS.CONTEXT.ARROW or "✏️",
            )

            def make_edit_callback(c_key: str, e_code: str):
                async def edit_cb(inter: Interaction) -> None:
                    modal = EventChannelConfigModal(
                        category_key=c_key,
                        selected_sub_events=[e_code],
                        parent_view=view,
                    )
                    await inter.response.send_modal(modal)

                return edit_cb

            edit_btn.callback = make_edit_callback(current_cat_key, event_code)
            container_elements.append(
                Section(
                    TextDisplay(event_text),
                    accessory=edit_btn,
                )
            )

        container_elements.append(Separator())
        container_elements.append(TextDisplay(f"Page {view.current_page + 1}/{len(pages)}"))

        if len(pages) > 1:
            total_pages = len(pages)
            is_first = view.current_page == 0
            is_last = view.current_page == total_pages - 1

            prev_btn = Button(
                style=ButtonStyle.secondary,
                emoji=EMOJIS.PAGINATOR.LEFT or "⬅️",
                disabled=is_first,
            )

            async def prev_callback(inter: Interaction) -> None:
                view.current_page -= 1
                new_view = await view.build_view(interaction=inter)
                await inter.response.edit_message(embed=None, view=new_view)

            prev_btn.callback = prev_callback

            next_btn = Button(
                style=ButtonStyle.secondary,
                emoji=EMOJIS.PAGINATOR.RIGHT or "➡️",
                disabled=is_last,
            )

            async def next_callback(inter: Interaction) -> None:
                view.current_page += 1
                new_view = await view.build_view(interaction=inter)
                await inter.response.edit_message(embed=None, view=new_view)

            next_btn.callback = next_callback

            nav_btn = Button(
                style=ButtonStyle.primary,
                emoji=EMOJIS.PAGINATOR.FILTER or "🔢",
            )

            async def nav_callback(inter: Interaction) -> None:
                await inter.response.send_modal(
                    LoggingPageNavigationModal(parent_view=view, max_pages=total_pages)
                )

            nav_btn.callback = nav_callback

            container_elements.append(ActionRow(prev_btn, next_btn, nav_btn))

        back_button = Button(
            label="Back",
            style=ButtonStyle.secondary,
        )

        async def back_callback(inter: Interaction) -> None:
            home_view = await MainLoggingHomeView(
                guild_id=view.guild_id,
                author_id=view.author_id,
                bot=view.bot,
            ).build_home_view(interaction=inter)
            await inter.response.edit_message(embed=None, view=home_view)

        back_button.callback = back_callback
        trash_button = TrashButton(author_id=view.author_id)

        container_elements.append(
            ActionRow(
                back_button,
                trash_button,
            )
        )

        container = Container(
            *container_elements,
            accent_color=COLORS.NEUTRAL,
        )
        view.add_item(container)
        return view


class CategorySelectView(BaseLoggingView):
    def __init__(
        self,
        guild_id: int,
        author_id: int,
        bot: Any = None,
    ) -> None:
        super().__init__(
            author_id=author_id,
            bot=bot,
        )
        self.guild_id: int = guild_id

    async def build_select_view(
        self,
        interaction: Interaction,
    ) -> CategorySelectView:
        self.clear_items()
        options = [
            discord.SelectOption(
                label=name,
                value=code,
            )
            for code, name in CATEGORY_NAMES.items()
        ]

        category_select = Select(
            placeholder="Select Categories to configure...",
            min_values=1,
            max_values=len(options),
            options=options,
        )

        async def on_category_select(inter: Interaction) -> None:
            paginator_view = CategoryPaginatorView(
                guild_id=self.guild_id,
                author_id=self.author_id,
                selected_categories=category_select.values,
                bot=self.bot,
            )
            new_v = await paginator_view.build_view(interaction=inter)
            await inter.response.edit_message(embed=None, view=new_v)

        category_select.callback = on_category_select

        back_button = Button(
            label="Back",
            style=ButtonStyle.secondary,
        )

        async def on_back_to_home(inter: Interaction) -> None:
            home_view = await MainLoggingHomeView(
                guild_id=self.guild_id,
                author_id=self.author_id,
                bot=self.bot,
            ).build_home_view(interaction=inter)
            await inter.response.edit_message(embed=None, view=home_view)

        back_button.callback = on_back_to_home
        trash_button = TrashButton(author_id=self.author_id)

        container = Container(
            TextDisplay(
                "## **Select Categories**\nChoose one or more categories from the dropdown below to configure."
            ),
            Separator(),
            ActionRow(category_select),
            ActionRow(
                back_button,
                trash_button,
            ),
            accent_color=COLORS.NEUTRAL,
        )
        self.add_item(container)
        return self


class ResetCategorySelectView(BaseLoggingView):
    def __init__(
        self,
        guild_id: int,
        author_id: int,
        bot: Any = None,
    ) -> None:
        super().__init__(
            author_id=author_id,
            bot=bot,
        )
        self.guild_id: int = guild_id

    async def build_reset_view(
        self,
        interaction: Interaction,
    ) -> ResetCategorySelectView:
        self.clear_items()
        options = [
            discord.SelectOption(
                label="Reset All Categories",
                value="all",
                description="Clear all logging channels across all categories",
            )
        ]
        options.extend(
            [
                discord.SelectOption(
                    label=name,
                    value=code,
                )
                for code, name in CATEGORY_NAMES.items()
            ]
        )

        reset_select = Select(
            placeholder="Select categories to reset...",
            min_values=1,
            max_values=len(options),
            options=options,
        )

        async def on_reset_select(inter: Interaction) -> None:
            selected_vals = reset_select.values
            confirm_view = await ResetConfirmationView(
                guild_id=self.guild_id,
                author_id=self.author_id,
                selected_targets=selected_vals,
                bot=self.bot,
            ).build_confirm_view(interaction=inter)
            await inter.response.edit_message(embed=None, view=confirm_view)

        reset_select.callback = on_reset_select

        back_button = Button(
            label="Back",
            style=ButtonStyle.secondary,
        )

        async def on_back_to_home(inter: Interaction) -> None:
            home_view = await MainLoggingHomeView(
                guild_id=self.guild_id,
                author_id=self.author_id,
                bot=self.bot,
            ).build_home_view(interaction=inter)
            await inter.response.edit_message(embed=None, view=home_view)

        back_button.callback = on_back_to_home
        trash_button = TrashButton(author_id=self.author_id)

        container = Container(
            TextDisplay(
                "## **Reset Logging Configuration**\nSelect the categories you wish to reset from the dropdown below, or choose **Reset All Categories**."
            ),
            Separator(),
            ActionRow(reset_select),
            ActionRow(
                back_button,
                trash_button,
            ),
            accent_color=0xED4245,
        )
        self.add_item(container)
        return self


class ResetConfirmationView(BaseLoggingView):
    def __init__(
        self,
        guild_id: int,
        author_id: int,
        selected_targets: List[str],
        bot: Any = None,
    ) -> None:
        super().__init__(
            author_id=author_id,
            bot=bot,
        )
        self.guild_id: int = guild_id
        self.selected_targets: List[str] = selected_targets

    async def build_confirm_view(
        self,
        interaction: Interaction,
    ) -> ResetConfirmationView:
        self.clear_items()
        if "all" in self.selected_targets:
            target_text = "• **All Categories & Events**"
        else:
            names = [CATEGORY_NAMES.get(c, c) for c in self.selected_targets]
            target_text = "\n".join([f"• **{n}**" for n in names])

        confirm_button = Button(
            label="Confirm Reset",
            style=ButtonStyle.danger,
            emoji=EMOJIS.CONTEXT.TRASH or "🗑️",
        )

        async def on_confirm(inter: Interaction) -> None:
            try:
                if "all" in self.selected_targets:
                    await LoggingDatabaseManager.reset_guild_config_async(
                        bot=inter.client,
                        guild_id=self.guild_id,
                    )
                else:
                    config_model = await LoggingDatabaseManager.load_guild_config_async(
                        bot=inter.client,
                        guild_id=self.guild_id,
                    )
                    for cat_key in self.selected_targets:
                        sub_map = CATEGORY_EVENTS.get(cat_key, {})
                        for event_code in sub_map.keys():
                            config_model.remove_mapping(event_code)
                    await LoggingDatabaseManager.save_guild_config_async(
                        bot=inter.client,
                        config=config_model,
                    )

                back_btn = Button(
                    label="Back",
                    style=ButtonStyle.secondary,
                )

                async def back_to_home_cb(home_inter: Interaction) -> None:
                    h_view = await MainLoggingHomeView(
                        guild_id=self.guild_id,
                        author_id=self.author_id,
                        bot=self.bot,
                    ).build_home_view(interaction=home_inter)
                    await home_inter.response.edit_message(embed=None, view=h_view)

                back_btn.callback = back_to_home_cb
                trash_btn = TrashButton(author_id=self.author_id)

                result_container = Container(
                    TextDisplay(
                        f"{EMOJIS.CONTEXT.APPROVE} Successfully reset logging configuration for:\n\n{target_text}"
                    ),
                    Separator(),
                    ActionRow(
                        back_btn,
                        trash_btn,
                    ),
                    accent_color=0x57F287,
                )
                done_view = BaseLoggingView(author_id=self.author_id, bot=self.bot)
                done_view.add_item(result_container)

                await inter.response.edit_message(embed=None, view=done_view)
            except Exception as err:
                print(f"[ERROR] Reset confirmation failure: {err}", file=sys.stderr)
                traceback.print_exc()

        confirm_button.callback = on_confirm

        cancel_button = Button(
            label="Cancel",
            style=ButtonStyle.secondary,
            emoji=EMOJIS.CONTEXT.DENY or "❌",
        )

        async def on_cancel(inter: Interaction) -> None:
            home_view = await MainLoggingHomeView(
                guild_id=self.guild_id,
                author_id=self.author_id,
                bot=self.bot,
            ).build_home_view(interaction=inter)
            await inter.response.edit_message(embed=None, view=home_view)

        cancel_button.callback = on_cancel
        trash_button = TrashButton(author_id=self.author_id)

        container = Container(
            TextDisplay(
                f"## {EMOJIS.CONTEXT.WARN} **Confirm Reset**\nAre you sure you want to reset logging configurations for:\n\n{target_text}\n\n*This action will remove assigned channels for the selected categories.*"
            ),
            Separator(),
            ActionRow(
                confirm_button,
                cancel_button,
                trash_button,
            ),
            accent_color=0xED4245,
        )
        self.add_item(container)
        return self


class MainLoggingHomeView(BaseLoggingView):
    def __init__(
        self,
        guild_id: int,
        author_id: int,
        bot: Any = None,
    ) -> None:
        super().__init__(
            author_id=author_id,
            bot=bot,
        )
        self.guild_id: int = guild_id

    async def build_home_view(
        self,
        interaction: Interaction,
    ) -> MainLoggingHomeView:
        self.clear_items()
        guild_name = interaction.guild.name if interaction and interaction.guild else "Server"

        setup_button = Button(
            label="Setup",
            style=ButtonStyle.primary,
        )

        async def on_setup_click(inter: Interaction) -> None:
            setup_view = await CategorySelectView(
                guild_id=self.guild_id,
                author_id=self.author_id,
                bot=self.bot,
            ).build_select_view(interaction=inter)
            await inter.response.edit_message(embed=None, view=setup_view)

        setup_button.callback = on_setup_click

        configure_button = Button(
            label="Configure",
            style=ButtonStyle.secondary,
        )

        async def on_configure_click(inter: Interaction) -> None:
            config_model = await LoggingDatabaseManager.load_guild_config_async(
                bot=inter.client,
                guild_id=self.guild_id,
            )
            cat_grouped: Dict[str, List[tuple[str, str, int]]] = {}
            for event_code, channel_id in config_model.mappings.items():
                found_cat = "other"
                for cat_key, sub_map in CATEGORY_EVENTS.items():
                    if event_code in sub_map:
                        found_cat = cat_key
                        break
                if found_cat not in cat_grouped:
                    cat_grouped[found_cat] = []
                event_name = CATEGORY_EVENTS.get(found_cat, {}).get(event_code, event_code)
                cat_grouped[found_cat].append((event_code, event_name, channel_id))

            cfg_paginator = await ConfigurePaginatorView(
                guild_id=self.guild_id,
                author_id=self.author_id,
                cat_grouped=cat_grouped,
                bot=self.bot,
            ).build_view(interaction=inter)
            await inter.response.edit_message(embed=None, view=cfg_paginator)

        configure_button.callback = on_configure_click

        reset_button = Button(
            label="Reset",
            style=ButtonStyle.danger,
        )

        async def on_reset_click(inter: Interaction) -> None:
            reset_select_view = await ResetCategorySelectView(
                guild_id=self.guild_id,
                author_id=self.author_id,
                bot=self.bot,
            ).build_reset_view(interaction=inter)
            await inter.response.edit_message(embed=None, view=reset_select_view)

        reset_button.callback = on_reset_click
        trash_button = TrashButton(author_id=self.author_id)

        container = Container(
            TextDisplay(f"# Logging Setup: {guild_name}"),
            Separator(),
            TextDisplay("Select an action below to manage event channels and audit settings."),
            Separator(),
            TextDisplay(
                "**Setup**\nConfigure logging categories and assign target channels for server events.\n"
                "**Configure**\nView all currently active event mappings and assigned channels.\n"
                "**Reset**\nReset and clear all configured logging events for this server."
            ),
            Separator(),
            ActionRow(
                setup_button,
                configure_button,
                reset_button,
                trash_button,
            ),
            accent_color=COLORS.NEUTRAL,
        )
        self.add_item(container)
        return self
