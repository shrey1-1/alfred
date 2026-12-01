# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
import asyncio
import os
import pathlib
import random
from typing import Optional

import discord
from discord.ext import commands


class FlagGuesser:
    """
    FlagGuesser Game
    """

    def __init__(self, difficulty: str = "moderate"):
        self.difficulty = difficulty.lower()
        if self.difficulty not in ["easy", "moderate", "hard", "extreme"]:
            self.difficulty = "moderate"

        self.timeouts = {"easy": 60, "moderate": 45, "hard": 30, "extreme": 15}
        self.timeout = self.timeouts[self.difficulty]
        self._flags_path = pathlib.Path(__file__).parent / "assets/country-flags"
        self.all_flags = os.listdir(self._flags_path)

    async def get_flag(self) -> discord.File:
        flag_file = random.choice(self.all_flags)
        self.country = flag_file.strip()[:-4].lower()
        file = os.path.join(self._flags_path, flag_file)
        return discord.File(file, "flag.png")

    def get_embed(self, ctx: commands.Context) -> discord.Embed:
        embed = discord.Embed(
            title="Guess the Flag!",
            description=(
                f"**Difficulty**: {self.difficulty.title()}\n"
                f"You have {self.timeout} seconds to guess the country.\n"
                "*Type your answer in the chat.*"
            ),
            color=discord.Color.from_rgb(43, 45, 49),
        )
        embed.set_author(
            name=ctx.author.display_name,
            icon_url=ctx.author.display_avatar.url if ctx.author.display_avatar else None,
        )
        embed.set_thumbnail(url="attachment://flag.png")
        return embed

    async def start(
        self,
        ctx: commands.Context[commands.Bot],
    ) -> discord.Message:
        file = await self.get_flag()
        self.embed = self.get_embed(ctx)

        self.message = await ctx.send(embed=self.embed, file=file)

        def check(m: discord.Message) -> bool:
            return (
                m.channel == ctx.channel
                and m.author != ctx.bot.user
                and m.content.strip().lower() == self.country
            )

        try:
            msg = await ctx.bot.wait_for("message", timeout=self.timeout, check=check)
            return await ctx.approve(f"Correct! The answer was **{self.country.title()}**")
        except asyncio.TimeoutError:
            return await ctx.error(
                f"Time's up! No one guessed the country. The correct answer was **{self.country.title()}**"
            )
