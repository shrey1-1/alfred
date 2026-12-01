# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

from collections import deque
from typing import Optional, TYPE_CHECKING

import discord
from discord import ui
from discord.ext import commands

from .battleship import Board, BattleShip, SHIPS

if TYPE_CHECKING:
    Coords = tuple[int, int]


_LETTERS = ["a", "b", "c", "d", "e", "f", "g", "h", "i", "j"]


class _BattleShipView(ui.View):
    def __init__(self, game: "ButtonBattleShip", *, timeout: float = 180.0) -> None:
        super().__init__(timeout=timeout)
        self.game = game
        self._selected_letter: Optional[str] = None
        self._selected_number: Optional[int] = None

        self.letter_select = ui.Select(
            placeholder="Pick a row (A–J)",
            min_values=1,
            max_values=1,
            options=[discord.SelectOption(label=L.upper(), value=L) for L in _LETTERS],
            row=0,
        )
        self.letter_select.callback = self._on_letter
        self.add_item(self.letter_select)

        for i in range(1, 11):
            btn = ui.Button(
                label=str(i),
                style=discord.ButtonStyle.secondary,
                row=1 if i <= 5 else 2,
                custom_id=f"bs:n{i}",
            )
            btn.callback = self._make_number_cb(i)
            self.add_item(btn)

        self.fire_btn = ui.Button(
            label="Fire",
            emoji="🎯",
            style=discord.ButtonStyle.primary,
            row=3,
        )
        self.fire_btn.callback = self._on_fire
        self.add_item(self.fire_btn)

        self.cancel_btn = ui.Button(
            label="Cancel",
            style=discord.ButtonStyle.danger,
            row=3,
        )
        self.cancel_btn.callback = self._on_cancel
        self.add_item(self.cancel_btn)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.game.turn.id:
            await interaction.response.send_message(
                f"It's {self.game.turn.mention}'s turn, not yours.",
                ephemeral=True,
            )
            return False
        return True

    async def on_timeout(self) -> None:
        for item in self.children:
            item.disabled = True
        if self.game.message:
            try:
                await self.game.message.edit(
                    content=f"Battleship timed out — {self.game.turn.mention} didn't move in time.",
                    view=self,
                )
            except discord.HTTPException:
                pass

    def _make_number_cb(self, n: int):
        async def cb(interaction: discord.Interaction) -> None:
            self._selected_number = n
            await self._refresh(interaction)

        return cb

    async def _on_letter(self, interaction: discord.Interaction) -> None:
        self._selected_letter = self.letter_select.values[0]
        await self._refresh(interaction)

    async def _on_cancel(self, interaction: discord.Interaction) -> None:
        for item in self.children:
            item.disabled = True
        await interaction.response.edit_message(
            content=f"Battleship cancelled by {interaction.user.mention}.",
            attachments=[],
            view=self,
        )
        self.stop()

    async def _on_fire(self, interaction: discord.Interaction) -> None:
        if not self._selected_letter or not self._selected_number:
            return await interaction.response.send_message(
                "Select a row letter and a column number first.",
                ephemeral=True,
            )

        col = self._selected_number
        row = ord(self._selected_letter) - ord("a") + 1
        coords = (col, row)

        my_board = self.game.bs.get_board(self.game.turn)
        if coords in (my_board.my_hits + my_board.my_misses):
            return await interaction.response.send_message(
                f"You've already attacked `{self._selected_letter.upper()}{col}`.",
                ephemeral=True,
            )

        sunk, hit = self.game.bs.place_move(self.game.turn, coords)
        raw = f"{self._selected_letter.upper()}{col}"
        attacker = self.game.turn
        defender = self.game.other(attacker)

        if hit and sunk:
            self.game.log_event(f"+ {attacker.display_name} fired {raw} — HIT and SUNK a ship!")
        elif hit:
            self.game.log_event(f"+ {attacker.display_name} fired {raw} — HIT")
        else:
            self.game.log_event(f"- {attacker.display_name} fired {raw} — miss")

        winner = self.game.bs.who_won()
        if winner is not None:
            for item in self.children:
                item.disabled = True
            top_file, bot_file, body = await self.game._render_message(reveal=True)
            await interaction.response.edit_message(
                content=body + f"\n\n**{winner.mention} wins!** 🏆",
                attachments=[top_file, bot_file],
                view=self,
            )
            self.stop()
            return

        self.game.turn = defender
        self._selected_letter = None
        self._selected_number = None
        top_file, bot_file, body = await self.game._render_message()
        await interaction.response.edit_message(
            content=body,
            attachments=[top_file, bot_file],
            view=self,
        )

    async def _refresh(self, interaction: discord.Interaction) -> None:
        _, _, body = await self.game._render_message(images=False)
        await interaction.response.edit_message(
            content=body,
            view=self,
        )


class ButtonBattleShip:
    def __init__(
        self,
        player1: discord.User,
        player2: discord.User,
        *,
        log_size: int = 5,
    ) -> None:
        self.player1 = player1
        self.player2 = player2
        self.bs = BattleShip(player1=player1, player2=player2, random=True)
        self.turn: discord.User = player1
        self.message: Optional[discord.Message] = None
        self._log: deque[str] = deque(maxlen=log_size)
        self.view: Optional[_BattleShipView] = None

    def other(self, player: discord.User) -> discord.User:
        return self.player2 if player == self.player1 else self.player1

    def log_event(self, line: str) -> None:
        self._log.append(line)

    async def _render_message(
        self, *, reveal: bool = False, images: bool = True
    ) -> tuple[Optional[discord.File], Optional[discord.File], str]:

        top_file = bot_file = None
        if images:
            opponent_board = self.bs.get_board(self.turn, other=True)
            top_buf = await opponent_board.to_image(hide=not reveal)
            top_file = discord.File(top_buf, "opponent.png")

            own_board = self.bs.get_board(self.turn)
            bot_buf = await own_board.to_image(hide=False)
            bot_file = discord.File(bot_buf, "you.png")

        view = self.view
        sel = ""
        if view and (view._selected_letter or view._selected_number):
            sel_l = view._selected_letter.upper() if view._selected_letter else "?"
            sel_n = view._selected_number if view._selected_number else "?"
            sel = f"\nselected: `{sel_l}{sel_n}`"

        if self._log:
            log_block = "**Log**\n```diff\n" + "\n".join(self._log) + "\n```"
        else:
            log_block = ""

        body = (
            f"**Battleship** — {self.player1.mention} vs {self.player2.mention}\n"
            f"{log_block}\n"
            f"> turn: {self.turn.mention}{sel}"
        )
        return top_file, bot_file, body

    async def start(
        self,
        ctx: commands.Context,
        *,
        timeout: float = 180.0,
    ) -> discord.Message:
        self.view = _BattleShipView(self, timeout=timeout)
        top_file, bot_file, body = await self._render_message()
        self.message = await ctx.send(
            content=body,
            files=[top_file, bot_file],
            view=self.view,
        )
        return self.message


__all__ = ("ButtonBattleShip",)
