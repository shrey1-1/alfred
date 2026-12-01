# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

from typing import Optional, Union
import asyncio

import discord
from discord.ext import commands

from .utils import DiscordColor, DEFAULT_COLOR, GameView

RED = "🔴"
BLUE = "🔵"
BLANK = "⬛"


class ConnectFourButton(discord.ui.Button["ConnectFourView"]):
    def __init__(self, column: int) -> None:
        self.column = column
        label = f"{column + 1}"
        super().__init__(label=label, style=discord.ButtonStyle.secondary)

    async def callback(self, interaction: discord.Interaction) -> None:
        view = self.view
        game = view.game

        if interaction.user != game.turn:
            return await interaction.response.send_message(
                f"It's {game.turn.mention}'s turn.", ephemeral=True
            )

        if game.board[0][self.column] != BLANK:
            return await interaction.response.send_message("That column is full!", ephemeral=True)

        piece = game.player_to_emoji[game.turn]
        for x in range(5, -1, -1):
            if game.board[x][self.column] == BLANK:
                game.board[x][self.column] = piece
                break

        game.turn = game.red_player if game.turn == game.blue_player else game.blue_player
        embed = view.make_embed(status=False)

        if game.is_game_over():
            won = game.winner
            embed = view.make_embed(status=True)
            if won:
                embed.description = f"### 🎉 {won.mention} wins!"
            else:
                embed.description = "### It's a tie!"
            embed.colour = discord.Color.green() if won else discord.Color.dark_grey()
            view.disable_all()
            await interaction.response.edit_message(
                content=game.board_string(), embed=embed, view=view
            )
            view.stop()
            return

        await interaction.response.edit_message(content=game.board_string(), embed=embed, view=view)


class ConnectFourView(GameView):
    def __init__(self, game: ConnectFour, *, timeout: float = 120.0) -> None:
        super().__init__(timeout=timeout)
        self.game = game
        for c in range(7):
            self.add_item(ConnectFourButton(c))

    def make_embed(self, *, status: bool = False) -> discord.Embed:
        game = self.game
        embed = discord.Embed(color=discord.Color.random())
        if not status:
            embed.description = (
                f"**Turn:** {game.turn.mention}\n**Piece:** `{game.player_to_emoji[game.turn]}`"
            )
        else:
            status_ = f"{game.winner.mention} won!" if game.winner else "Tie"
            embed.description = f"**Game over**\n{status_}"
        return embed


class ConnectFour:
    """
    Connect-4 Game
    """

    def __init__(self, *, red: discord.User, blue: discord.User) -> None:
        self.red_player = red
        self.blue_player = blue

        self.board: list[list[str]] = [[BLANK for _ in range(7)] for _ in range(6)]

        self.turn = self.red_player
        self.message: Optional[discord.Message] = None
        self.winner: Optional[discord.User] = None

        self.player_to_emoji: dict[discord.User, str] = {
            self.red_player: RED,
            self.blue_player: BLUE,
        }
        self.emoji_to_player: dict[str, discord.User] = {
            v: k for k, v in self.player_to_emoji.items()
        }

    def board_string(self) -> str:
        board = "1️⃣2️⃣3️⃣4️⃣5️⃣6️⃣7️⃣\n"
        for row in self.board:
            board += "".join(row) + "\n"
        return board

    def make_embed(self, *, status: bool) -> discord.Embed:
        embed = discord.Embed(color=discord.Color.random())
        if not status:
            embed.description = (
                f"**Turn:** {self.turn.mention}\n**Piece:** `{self.player_to_emoji[self.turn]}`"
            )
        else:
            status_ = f"{self.winner.mention} won!" if self.winner else "Tie"
            embed.description = f"**Game over**\n{status_}"
        return embed

    def place_move(self, column: Union[str, int], user) -> list[list[str]]:
        if isinstance(column, str):
            column = int(column) - 1 if column.isdigit() else 0

        for x in range(5, -1, -1):
            if self.board[x][column] == BLANK:
                self.board[x][column] = self.player_to_emoji[user]
                break

        self.turn = self.red_player if user == self.blue_player else self.blue_player
        return self.board

    def is_game_over(self) -> bool:
        if all(i != BLANK for i in self.board[0]):
            return True

        for x in range(6):
            for i in range(4):
                if (
                    self.board[x][i]
                    == self.board[x][i + 1]
                    == self.board[x][i + 2]
                    == self.board[x][i + 3]
                    and self.board[x][i] != BLANK
                ):
                    self.winner = self.emoji_to_player[self.board[x][i]]
                    return True

        for x in range(3):
            for i in range(7):
                if (
                    self.board[x][i]
                    == self.board[x + 1][i]
                    == self.board[x + 2][i]
                    == self.board[x + 3][i]
                    and self.board[x][i] != BLANK
                ):
                    self.winner = self.emoji_to_player[self.board[x][i]]
                    return True

        for x in range(3):
            for i in range(4):
                if (
                    self.board[x][i]
                    == self.board[x + 1][i + 1]
                    == self.board[x + 2][i + 2]
                    == self.board[x + 3][i + 3]
                    and self.board[x][i] != BLANK
                ):
                    self.winner = self.emoji_to_player[self.board[x][i]]
                    return True

        for x in range(5, 2, -1):
            for i in range(4):
                if (
                    self.board[x][i]
                    == self.board[x - 1][i + 1]
                    == self.board[x - 2][i + 2]
                    == self.board[x - 3][i + 3]
                    and self.board[x][i] != BLANK
                ):
                    self.winner = self.emoji_to_player[self.board[x][i]]
                    return True

        return False

    async def start(
        self,
        ctx: commands.Context[commands.Bot],
        *,
        timeout: Optional[float] = 120.0,
        embed_color: DiscordColor = discord.Color.random(),
        **kwargs,
    ) -> discord.Message:
        self.embed_color = embed_color
        view = ConnectFourView(self, timeout=timeout or 120.0)
        embed = self.make_embed(status=False)
        self.message = await ctx.send(self.board_string(), embed=embed, view=view, **kwargs)
        view.message = self.message
        await view.wait()
        return self.message
