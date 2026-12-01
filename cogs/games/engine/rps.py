# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

import random
from typing import ClassVar, Optional

import discord
from discord.ext import commands

from .utils import DiscordColor, DEFAULT_COLOR, GameView


class RPSView(GameView):
    _BEATS: ClassVar[dict[str, str]] = {
        "rock": "scissors",
        "paper": "rock",
        "scissors": "paper",
    }
    _CHOICES: ClassVar[tuple[str, str, str]] = ("rock", "paper", "scissors")
    _EMOJIS: ClassVar[dict[str, str]] = {
        "rock": "\U0001faa8",
        "paper": "\U0001f4f0",
        "scissors": "\U00002702",
    }

    def __init__(self, game: RockPaperScissors, *, timeout: float = 60.0) -> None:
        super().__init__(timeout=timeout)
        self.game = game
        self.finished = False

        for choice in self._CHOICES:
            btn = discord.ui.Button(
                label=choice.title(),
                emoji=self._EMOJIS[choice],
                style=discord.ButtonStyle.secondary,
            )
            btn.callback = self._make_cb(choice)
            self.add_item(btn)

    def _make_cb(self, choice: str):
        async def cb(interaction: discord.Interaction) -> None:
            if self.finished:
                return
            self.finished = True
            game = self.game

            bot_choice = random.choice(self._CHOICES)
            user_choice = choice

            embed = discord.Embed(
                title="Rock Paper Scissors",
                color=discord.Color.random(),
            )

            if user_choice == bot_choice:
                embed.description = (
                    f"**Tie!**\n"
                    f"You picked {self._EMOJIS[user_choice]} and I picked {self._EMOJIS[bot_choice]}."
                )
            elif self._BEATS[user_choice] == bot_choice:
                embed.description = (
                    f"**You Won!**\n"
                    f"You picked {self._EMOJIS[user_choice]} and I picked {self._EMOJIS[bot_choice]}."
                )
                embed.colour = discord.Color.green()
            else:
                embed.description = (
                    f"**You Lost!**\n"
                    f"I picked {self._EMOJIS[bot_choice]} and you picked {self._EMOJIS[user_choice]}."
                )
                embed.colour = discord.Color.red()

            self.disable_all()
            await interaction.response.edit_message(embed=embed, view=self)
            self.stop()

        return cb

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return interaction.user.id == self.game.player.id


class RockPaperScissors:
    message: discord.Message

    def __init__(self) -> None:
        self.player: Optional[discord.User] = None

    async def start(
        self,
        ctx: commands.Context[commands.Bot],
        *,
        timeout: Optional[float] = 60.0,
        embed_color: DiscordColor = DEFAULT_COLOR,
    ) -> discord.Message:
        self.player = ctx.author

        embed = discord.Embed(
            title="Rock Paper Scissors",
            description="Choose your move!",
            color=discord.Color.random(),
        )
        view = RPSView(self, timeout=timeout or 60.0)
        self.message = await ctx.send(embed=embed, view=view)
        view.message = self.message
        await view.wait()
        return self.message
