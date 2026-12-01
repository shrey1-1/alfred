# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
import discord
from discord.ui import (
    Select,
    Button,
)
from discord import (
    SelectOption,
    Interaction,
    File,
    Message,
)
from typing import (
    Callable,
    Optional,
    List,
)
from bot.slug.paginator import Paginator  # slug's full view-based paginator


class PeriodSelect(Select):
    @classmethod
    def get_interval(cls, period: str) -> str:
        intervals = {
            "Today": "1 day",
            "Last Week": "7 days",
            "1 Month": "1 month",
            "2 Months": "2 months",
            "Half Annual": "6 months",
            "Annual": "1 year",
            "All Time": "100 years",
        }
        return intervals.get(period, "1 month")

    def __init__(
        self,
        current_period: str = "All Time",
        custom_id: str = "period_select",
    ):
        options = [
            SelectOption(
                label="All Time",
                value="All Time",
            ),
            SelectOption(
                label="Today",
                value="Today",
            ),
            SelectOption(
                label="Last Week",
                value="Last Week",
            ),
            SelectOption(
                label="1 Month",
                value="1 Month",
            ),
            SelectOption(
                label="2 Months",
                value="2 Months",
            ),
            SelectOption(
                label="Half Annual",
                value="Half Annual",
            ),
            SelectOption(
                label="Annual",
                value="Annual",
            ),
        ]

        for opt in options:
            if opt.value == current_period:
                opt.default = True

        super().__init__(
            placeholder="Select a time period",
            min_values=1,
            max_values=1,
            options=options,
            custom_id=custom_id,
        )

    async def callback(
        self,
        interaction: Interaction,
    ):
        if hasattr(self.view, "on_period_change"):
            await self.view.on_period_change(interaction, self.values[0])


class PeriodPaginator(Paginator):
    def __init__(
        self,
        ctx,
        *args,
        data_fetcher: Optional[Callable] = None,
        current_period: str = "1 Month",
        hide_page_text: bool = False,
        response_buttons: Optional[List[Button]] = None,
        **kwargs,
    ):
        self.data_fetcher = data_fetcher
        self.current_period = current_period
        self.response_buttons = response_buttons or []
        super().__init__(ctx, *args, hide_page_text=hide_page_text, **kwargs)
        self.period_select = PeriodSelect(current_period=current_period)
        self.period_select.row = 1
        self.add_item(self.period_select)

        for btn in self.response_buttons:
            btn.row = 2
            self.add_item(btn)

    async def start(self, content: str = None, files: Optional[List[File]] = None) -> Message:
        if len(self.entries) <= 1:
            for item in list(self.children):
                if getattr(item, "custom_id", None) in ("previous", "next", "navigation", "cancel"):
                    self.remove_item(item)

        if not self.entries:
            raise ValueError("no entries were provided")
        page = self.entries[self.index]
        is_embed = isinstance(page, discord.Embed)
        page_files = await self._page_files(self.index, files)

        self.message = await self.ctx.send(
            content=content or (None if is_embed else page),
            embed=page if is_embed else None,
            view=self,
            files=page_files or [],
        )
        return self.message

    async def on_period_change(
        self,
        interaction: Interaction,
        new_period: str,
    ):
        self.current_period = new_period

        for opt in self.period_select.options:
            opt.default = opt.value == new_period

        if self.data_fetcher:
            await interaction.response.defer()
            new_entries, new_file_factory = await self.data_fetcher(new_period, interaction)

            self.entries = self.prepare_entries(
                entries=new_entries, embed=None, per_page=10, counter=True, hide_index=False
            )
            self.file_factory = new_file_factory
            self.index = 0

            page = self.entries[self.index]
            kwargs = {
                "content": None if isinstance(page, discord.Embed) else page,
                "embed": page if isinstance(page, discord.Embed) else None,
                "view": self,
                "attachments": await self._page_files(self.index) if self.file_factory else [],
            }
            await self.message.edit(**kwargs)

    async def handle_button_click(
        self,
        interaction: Interaction,
        custom_id: str,
    ):
        for btn in self.response_buttons:
            if btn.custom_id == custom_id:
                btn.style = discord.ButtonStyle.primary
                btn.disabled = True
            else:
                btn.style = discord.ButtonStyle.secondary
                btn.disabled = False

        await self.on_period_change(interaction, self.current_period)
