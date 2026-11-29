# Copied from slug (https://github.com/slug-discord/slug), MIT License, Copyright (c) 2026 slug.
import discord
from discord.ui import View, Button, Select, button, select
from typing import Dict, Any, Optional


class ScriptLayoutView(discord.ui.LayoutView):
    def __init__(self, actions: Dict[str, Any], timeout=None):
        super().__init__(timeout=timeout)
        self.actions = actions

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return True

    async def handle_action(self, interaction: discord.Interaction, custom_id: str):
        if custom_id not in self.actions:
            return await interaction.response.send_message(
                f"Action '{custom_id}' not found.", ephemeral=True
            )

        action = self.actions[custom_id]

        from .executor import ActionExecutor

        try:
            await ActionExecutor.execute(interaction, action, interaction.client)
        except Exception as e:
            await interaction.response.send_message(f"Error executing action: {e}", ephemeral=True)


class ScriptView(View):
    def __init__(self, actions: Dict[str, Any]):
        super().__init__(timeout=None)
        self.actions = actions

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return True

    async def handle_action(self, interaction: discord.Interaction, custom_id: str):
        if not custom_id in self.actions:
            return await interaction.response.send_message(
                f"Action '{custom_id}' not found.", ephemeral=True
            )

        action = self.actions[custom_id]

        from .executor import ActionExecutor

        try:
            await ActionExecutor.execute(interaction, action, interaction.client)
        except Exception as e:
            await interaction.response.send_message(f"Error executing action: {e}", ephemeral=True)


class ScriptButton(Button):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)

    async def callback(self, interaction: discord.Interaction):
        view: ScriptView = self.view
        await view.handle_action(interaction, self.custom_id)


class ScriptSelect(Select):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)

    async def callback(self, interaction: discord.Interaction):

        view: ScriptView = self.view
        values = self.values

        if self.custom_id in view.actions:
            await view.handle_action(interaction, self.custom_id)
            return

        for val in values:
            key = f"{self.custom_id}:{val}"
            if key in view.actions:
                await view.handle_action(interaction, key)
            else:
                await interaction.response.send_message(
                    f"Selected: {val} (No action defined)", ephemeral=True
                )
