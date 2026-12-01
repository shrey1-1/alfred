# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

from typing import Optional, ClassVar

import discord
from discord.ext import commands

from .utils import DiscordColor, DEFAULT_COLOR, GameView


class TicTacToeButton(discord.ui.Button["TicTacToeView"]):
    def __init__(self, row: int, col: int) -> None:
        self.row = row
        self.col = col
        super().__init__(label="\u200b", style=discord.ButtonStyle.secondary, row=row)

    async def callback(self, interaction: discord.Interaction) -> None:
        view = self.view
        game = view.game

        if interaction.user != game.turn:
            return await interaction.response.send_message(
                f"It's {game.turn.mention}'s turn.", ephemeral=True
            )

        piece = game.player_to_emoji[game.turn]
        if piece == game.CROSS:
            self.label = "❌"
            self.style = discord.ButtonStyle.danger
        else:
            self.label = "⭕"
            self.style = discord.ButtonStyle.success
        self.disabled = True

        game.board[self.row][self.col] = piece
        game._moves_made += 1

        game.turn = game.circle if game.turn == game.cross else game.cross
        embed = view.make_embed()

        if game.is_game_over():
            won = game.winner
            if won:
                embed.description = f"### 🎉 {won.mention} wins!"
            else:
                embed.description = "### It's a tie!"
            view.disable_all()
            embed.colour = discord.Color.green() if won else discord.Color.dark_grey()
            await interaction.response.edit_message(content=None, embed=embed, view=view)
            view.stop()
            return

        await interaction.response.edit_message(content=None, embed=embed, view=view)


class TicTacToeView(GameView):
    def __init__(self, game: Tictactoe, *, timeout: float = 120.0) -> None:
        super().__init__(timeout=timeout)
        self.game = game

        for r in range(3):
            for c in range(3):
                self.add_item(TicTacToeButton(r, c))

    def make_embed(self) -> discord.Embed:
        game = self.game
        embed = discord.Embed(color=discord.Color.random())
        embed.description = (
            f"**Turn:** {game.turn.mention}\n**Piece:** `{game.player_to_emoji[game.turn]}`"
        )
        return embed


class Tictactoe:
    """
    TicTacToe Game
    """

    BLANK: ClassVar[str] = "⬛"
    CIRCLE: ClassVar[str] = "⭕"
    CROSS: ClassVar[str] = "❌"

    _WINNERS: ClassVar[tuple[tuple[tuple[int, int], ...], ...]] = (
        ((0, 0), (0, 1), (0, 2)),
        ((1, 0), (1, 1), (1, 2)),
        ((2, 0), (2, 1), (2, 2)),
        ((0, 0), (1, 0), (2, 0)),
        ((0, 1), (1, 1), (2, 1)),
        ((0, 2), (1, 2), (2, 2)),
        ((0, 0), (1, 1), (2, 2)),
        ((0, 2), (1, 1), (2, 0)),
    )

    def __init__(self, cross: discord.User, circle: discord.User) -> None:
        self.cross = cross
        self.circle = circle

        self.board: list[list[str]] = [[self.BLANK for _ in range(3)] for _ in range(3)]
        self.turn: discord.User = self.cross

        self.winner: Optional[discord.User] = None
        self.message: Optional[discord.Message] = None
        self._moves_made: int = 0

        self.emoji_to_player: dict[str, discord.User] = {
            self.CIRCLE: self.circle,
            self.CROSS: self.cross,
        }
        self.player_to_emoji: dict[discord.User, str] = {
            v: k for k, v in self.emoji_to_player.items()
        }

    def board_string(self) -> str:
        board = ""
        for row in self.board:
            board += "".join(row) + "\n"
        return board

    def is_game_over(self) -> bool:
        for possibility in self._WINNERS:
            row = [self.board[r][c] for r, c in possibility]
            if len(set(row)) == 1 and row[0] != self.BLANK:
                self.winner = self.emoji_to_player[row[0]]
                return True

        if self._moves_made >= 9:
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
        view = TicTacToeView(self, timeout=timeout or 120.0)
        embed = view.make_embed()
        self.message = await ctx.send(embed=embed, view=view, **kwargs)
        view.message = self.message
        await view.wait()
        return self.message
