# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

import asyncio
from typing import Callable, Optional

import discord
from discord import ui

from .payload import ALL_COMPONENTS


COMPONENT_LABELS = {
    "roles": "Roles + permissions",
    "categories": "Categories",
    "channels": "Channels",
    "overwrites": "Channel permission overwrites",
    "emojis": "Custom emojis",
    "stickers": "Stickers",
    "settings": "Server settings (name, icon, etc.)",
}


class ComponentSelect(ui.Select):
    def __init__(
        self,
        defaults: list[str],
    ) -> None:
        options = [
            discord.SelectOption(
                label=COMPONENT_LABELS[c],
                value=c,
                default=c in defaults,
            )
            for c in ALL_COMPONENTS
        ]
        super().__init__(
            placeholder="Choose components…",
            min_values=1,
            max_values=len(options),
            options=options,
        )

    async def callback(
        self,
        interaction: discord.Interaction,
    ) -> None:
        await interaction.response.defer()


class ComponentPickerView(ui.View):
    def __init__(
        self,
        author_id: int,
        defaults: list[str],
        action_label: str,
        timeout: float = 120.0,
    ) -> None:
        super().__init__(timeout=timeout)
        self.author_id = author_id
        self.value: Optional[list[str]] = None
        self.cancelled = False

        self.select = ComponentSelect(defaults)
        self.add_item(self.select)

        self.confirm_btn = ui.Button(
            label=action_label,
            style=discord.ButtonStyle.success,
        )
        self.confirm_btn.callback = self._confirm
        self.add_item(self.confirm_btn)

        self.cancel_btn = ui.Button(
            label="Cancel",
            style=discord.ButtonStyle.secondary,
        )
        self.cancel_btn.callback = self._cancel
        self.add_item(self.cancel_btn)

    async def interaction_check(
        self,
        interaction: discord.Interaction,
    ) -> bool:
        if interaction.user.id != self.author_id:
            await interaction.response.send_message(
                "This menu isn't for you.",
                ephemeral=True,
            )
            return False
        return True

    async def _confirm(
        self,
        interaction: discord.Interaction,
    ) -> None:
        if self.select.values:
            self.value = list(self.select.values)
        else:
            self.value = [o.value for o in self.select.options if o.default]
        await interaction.response.defer()
        self.stop()

    async def _cancel(
        self,
        interaction: discord.Interaction,
    ) -> None:
        self.cancelled = True
        await interaction.response.defer()
        self.stop()


class BackupActionsView(ui.View):
    """Buttons rendered next to `backup info` so the user can chain into load/delete."""

    def __init__(
        self,
        author_id: int,
        short_id: str,
        prefix: str,
        timeout: float = 300.0,
    ) -> None:
        super().__init__(timeout=timeout)
        self.author_id = author_id
        self.short_id = short_id
        self.prefix = prefix

    async def interaction_check(
        self,
        interaction: discord.Interaction,
    ) -> bool:
        if interaction.user.id != self.author_id:
            await interaction.response.send_message(
                "These buttons aren't for you.",
                ephemeral=True,
            )
            return False
        return True

    @ui.button(label="Load this backup", style=discord.ButtonStyle.success)
    async def load_btn(
        self,
        interaction: discord.Interaction,
        _: ui.Button,
    ) -> None:
        await interaction.response.send_message(
            f"Run `{self.prefix}backup load {self.short_id}` in the **target server** "
            f"to apply it. The target server's owner must run the command.",
            ephemeral=True,
        )

    @ui.button(label="Delete this backup", style=discord.ButtonStyle.danger)
    async def delete_btn(
        self,
        interaction: discord.Interaction,
        _: ui.Button,
    ) -> None:
        await interaction.response.send_message(
            f"Run `{self.prefix}backup delete {self.short_id}` to remove it permanently.",
            ephemeral=True,
        )


class GuildNameConfirmModal(ui.Modal):
    def __init__(
        self,
        expected_name: str,
        on_submit_cb: Callable[[discord.Interaction, bool], asyncio.Future],
    ) -> None:
        super().__init__(title="Confirm restore")
        self.expected_name = expected_name
        self.on_submit_cb = on_submit_cb

        self.name_input = ui.TextInput(
            label=f"Type the server name to confirm",
            placeholder=expected_name,
            required=True,
            max_length=100,
        )
        self.add_item(self.name_input)

    async def on_submit(
        self,
        interaction: discord.Interaction,
    ) -> None:
        matches = self.name_input.value.strip() == self.expected_name
        await self.on_submit_cb(interaction, matches)


class RestoreConfirmView(ui.View):
    """Single button → opens guild-name modal."""

    def __init__(
        self,
        author_id: int,
        expected_name: str,
        on_confirmed: Callable[[discord.Interaction], asyncio.Future],
        on_cancel: Optional[Callable[[], asyncio.Future]] = None,
        timeout: float = 60.0,
    ) -> None:
        super().__init__(timeout=timeout)
        self.author_id = author_id
        self.expected_name = expected_name
        self.on_confirmed = on_confirmed
        self.on_cancel = on_cancel
        self.cancelled = False

    async def _do_cancel(self) -> None:
        if self.on_cancel:
            await self.on_cancel()

    async def on_timeout(self) -> None:
        await self._do_cancel()

    async def interaction_check(
        self,
        interaction: discord.Interaction,
    ) -> bool:
        if interaction.user.id != self.author_id:
            await interaction.response.send_message(
                "Only the invoker can confirm.",
                ephemeral=True,
            )
            return False
        return True

    @ui.button(label="I understand, restore now", style=discord.ButtonStyle.danger)
    async def confirm(
        self,
        interaction: discord.Interaction,
        _: ui.Button,
    ) -> None:
        async def _on_modal(
            modal_inter: discord.Interaction,
            matched: bool,
        ) -> None:
            if not matched:
                await modal_inter.response.send_message(
                    "Server name did not match. Restore cancelled.",
                    ephemeral=True,
                )
                await self._do_cancel()
                return
            await self.on_confirmed(modal_inter)

        modal = GuildNameConfirmModal(self.expected_name, _on_modal)
        await interaction.response.send_modal(modal)
        self.stop()

    @ui.button(label="Cancel", style=discord.ButtonStyle.secondary)
    async def cancel(
        self,
        interaction: discord.Interaction,
        _: ui.Button,
    ) -> None:
        self.cancelled = True
        await interaction.response.edit_message(
            content="Restore cancelled.",
            view=None,
        )
        await self._do_cancel()
        self.stop()
