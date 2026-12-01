# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

from typing import Optional, ClassVar, Literal
import asyncio

import io

import discord

from bot.render import chess_board
from discord.ext import commands
import chess

from .utils import DiscordColor, DEFAULT_COLOR, GameView


class ChessModal(discord.ui.Modal, title="Chess Move"):
    move = discord.ui.TextInput(
        label="UCI Notation",
        placeholder="e.g. e2e4, g1f3, e7e8q",
        min_length=4,
        max_length=5,
    )

    def __init__(self, view: ChessView) -> None:
        super().__init__()
        self._view = view

    async def on_submit(self, interaction: discord.Interaction) -> None:
        view = self._view
        game = view.game
        uci = self.move.value.strip().lower()

        if interaction.user != game.turn:
            return await interaction.response.send_message(
                f"It's {game.turn.mention}'s turn.", ephemeral=True
            )

        try:
            game.board.parse_uci(uci)
        except ValueError:
            return await interaction.response.send_message(
                f"Invalid move `{uci}`. Use UCI notation (e.g. `e2e4`).", ephemeral=True
            )

        await game.place_move(uci)

        if game.board.is_game_over():
            embed = await game.fetch_results()
            view.disable_all()
            await interaction.response.edit_message(
                embed=embed, view=view, attachments=[game.board_file()]
            )
            view.stop()
            return

        embed = await game.make_embed()
        await interaction.response.edit_message(
            embed=embed, view=view, attachments=[game.board_file()]
        )


class ChessView(GameView):
    def __init__(self, game: Chess, *, timeout: float = 300.0) -> None:
        super().__init__(timeout=timeout)
        self.game = game

        move_btn = discord.ui.Button(
            label="Move",
            style=discord.ButtonStyle.primary,
            row=0,
        )
        move_btn.callback = self._on_move
        self.add_item(move_btn)

        resign_btn = discord.ui.Button(
            label="Resign",
            style=discord.ButtonStyle.danger,
            row=0,
        )
        resign_btn.callback = self._on_resign
        self.add_item(resign_btn)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id not in (self.game.white.id, self.game.black.id):
            await interaction.response.send_message(
                "You're not a player in this game.", ephemeral=True
            )
            return False
        return True

    async def _on_move(self, interaction: discord.Interaction) -> None:
        if interaction.user != self.game.turn:
            return await interaction.response.send_message(
                f"It's {self.game.turn.mention}'s turn.", ephemeral=True
            )
        modal = ChessModal(self)
        await interaction.response.send_modal(modal)

    async def _on_resign(self, interaction: discord.Interaction) -> None:
        game = self.game
        resigner = interaction.user
        winner = game.white if resigner == game.black else game.black

        embed = discord.Embed(
            title="Chess Game",
            description=f"{resigner.mention} resigned!\n**{winner.mention} wins!** 🏆",
            color=discord.Color.red(),
        )
        embed.set_image(url="attachment://board.png")
        self.disable_all()
        await interaction.response.edit_message(
            embed=embed, view=self, attachments=[game.board_file()]
        )
        self.stop()


class Chess:
    def board_file(self) -> discord.File:
        """The board drawn locally (bot/render.py); slug linked fen-to-image.com."""
        pieces = {sq: p.symbol() for sq, p in self.board.piece_map().items()}
        return discord.File(io.BytesIO(chess_board(pieces)), filename="board.png")

    def __init__(self, *, white: discord.User, black: discord.User) -> None:
        self.white = white
        self.black = black
        self.turn = self.white

        self.winner: Optional[discord.User] = None
        self.message: Optional[discord.Message] = None

        self.board: chess.Board = chess.Board()

        self.last_move: dict[str, str] = {}

    def get_color(self) -> Literal["white", "black"]:
        return "white" if self.turn == self.white else "black"

    async def make_embed(self) -> discord.Embed:
        embed = discord.Embed(title="Chess Game", color=discord.Color.random())
        embed.description = (
            f"**Turn:** {self.turn.mention}\n"
            f"**Color:** `{self.get_color()}`\n"
            f"**Check:** `{self.board.is_check()}`"
        )
        embed.set_image(url="attachment://board.png")

        embed.add_field(
            name="Last Move",
            value=f"```yml\n{self.last_move.get('color', '-')}: {self.last_move.get('move', '-')}\n```",
        )
        return embed

    async def place_move(self, uci: str) -> chess.Board:
        self.last_move = {"color": self.get_color(), "move": f"{uci[:2]} -> {uci[2:]}"}
        self.board.push_uci(uci)
        self.turn = self.white if self.turn == self.black else self.black
        return self.board

    async def fetch_results(self) -> discord.Embed:
        results = self.board.result()
        embed = discord.Embed(title="Chess Game")

        if self.board.is_checkmate():
            embed.description = f"Game over\nCheckmate | Score: `{results}`"
        elif self.board.is_stalemate():
            embed.description = f"Game over\nStalemate | Score: `{results}`"
        elif self.board.is_insufficient_material():
            embed.description = (
                f"Game over\nInsufficient material left to continue the game | Score: `{results}`"
            )
        elif self.board.is_seventyfive_moves():
            embed.description = f"Game over\n75-moves rule | Score: `{results}`"
        elif self.board.is_fivefold_repetition():
            embed.description = f"Game over\nFive-fold repitition. | Score: `{results}`"
        else:
            embed.description = f"Game over\nVariant end condition. | Score: `{results}`"

        embed.set_image(url="attachment://board.png")
        return embed

    async def start(
        self,
        ctx: commands.Context[commands.Bot],
        *,
        timeout: Optional[float] = 300.0,
        embed_color: DiscordColor = 0x000000,
        **kwargs,
    ) -> discord.Message:
        self.embed_color = discord.Color.random()

        view = ChessView(self, timeout=timeout or 300.0)
        embed = await self.make_embed()
        self.message = await ctx.send(embed=embed, view=view, file=self.board_file(), **kwargs)
        view.message = self.message
        await view.wait()
        return self.message
