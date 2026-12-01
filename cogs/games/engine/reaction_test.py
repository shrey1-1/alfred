# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

from typing import Optional
import time
import random
import asyncio

import discord
from discord.ext import commands

from .utils import DiscordColor, DEFAULT_COLOR, GameView


class ReactionGameView(GameView):
    def __init__(self, game: ReactionGame, *, timeout: float = 15.0) -> None:
        super().__init__(timeout=timeout)
        self.game = game
        self.start_time: Optional[float] = None
        self.finished = False

        self.click_btn = discord.ui.Button(
            label="Click when ready!",
            style=discord.ButtonStyle.primary,
            disabled=True,
        )
        self.click_btn.callback = self._on_click
        self.add_item(self.click_btn)

    async def reveal(self) -> None:
        self.click_btn.disabled = False
        self.click_btn.label = "CLICK NOW!"
        self.click_btn.style = discord.ButtonStyle.success
        self.start_time = time.perf_counter()
        await self.message.edit(view=self)

    async def _on_click(self, interaction: discord.Interaction) -> None:
        if self.finished:
            return
        self.finished = True
        elapsed = time.perf_counter() - self.start_time
        self.click_btn.disabled = True
        self.click_btn.label = f"{elapsed:.2f}s"
        self.click_btn.style = discord.ButtonStyle.secondary

        embed = discord.Embed(
            title="Reaction Game",
            description=f"{interaction.user.mention} reacted in `{elapsed:.2f}s` !",
            color=discord.Color.green(),
        )
        await interaction.response.edit_message(embed=embed, view=self)
        self.stop()

    async def on_timeout(self) -> None:
        embed = discord.Embed(
            title="Reaction Game",
            description="Time's up! You didn't click in time.",
            color=discord.Color.red(),
        )
        self.disable_all()
        try:
            await self.message.edit(embed=embed, view=self)
        except discord.HTTPException:
            pass
        self.stop()


class ReactionGame:
    """
    Reaction Game
    """

    def __init__(self, emoji: str = "🖱️") -> None:
        self.emoji = emoji

    async def start(
        self,
        ctx: commands.Context[commands.Bot],
        *,
        timeout: Optional[float] = 15.0,
        embed_color: DiscordColor = DEFAULT_COLOR,
    ) -> discord.Message:
        embed = discord.Embed(
            title="Reaction Game",
            description=f"Click the button when the embed changes!",
            color=discord.Color.random(),
        )

        view = ReactionGameView(self, timeout=timeout or 15.0)
        self.message = await ctx.send(embed=embed, view=view)
        view.message = self.message

        pause = random.uniform(1.0, 5.0)
        await asyncio.sleep(pause)

        embed.description = f"Click the button now!"
        await self.message.edit(embed=embed)

        await view.reveal()

        await view.wait()
        return self.message
