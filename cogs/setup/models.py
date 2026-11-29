# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

import re

import discord
from discord.ext import commands
from discord.ext.commands import FlagConverter


class AutoresponderFlags(FlagConverter):
    not_strict: bool = commands.flag(
        default=False,
        description="Match trigger anywhere in message",
    )
    self_destruct: int | None = commands.flag(
        default=None,
        description="Auto-delete response after N seconds",
    )
    reply: bool = commands.flag(
        default=False,
        description="Reply to the trigger message",
    )
    dm: bool = commands.flag(
        default=False,
        description="DM the response to the triggering user",
    )


class GreedyPrize(commands.Converter):
    async def convert(self, ctx, argument: str) -> str:
        parts = [argument]
        view = ctx.view
        while True:
            saved = view.index
            view.skip_ws()
            if view.eof:
                break
            if view.buffer[view.index : view.index + 2] == "--":
                view.index = saved
                break
            word = view.get_quoted_word()
            if not word:
                break
            parts.append(word)
        return " ".join(parts)


class RoleListConverter(commands.Converter):
    async def convert(self, ctx: commands.Context, argument: str) -> list[discord.Role]:
        roles = []
        for arg in argument.split(","):
            arg = arg.strip()
            if not arg:
                continue
            role = await commands.RoleConverter().convert(ctx, arg)
            roles.append(role)
        if len(roles) > 5:
            raise commands.BadArgument("You can specify a maximum of 5 bonus roles.")
        return roles


class GiveawayFlags(FlagConverter, prefix="--", delimiter=" "):
    schedule: str | None = commands.flag(
        default=None,
        description="Schedule in advance (e.g. 1h)",
    )
    role: discord.Role | None = commands.flag(
        default=None,
        description="Set a required role",
    )
    bonus: list[discord.Role] | None = commands.flag(
        default=None,
        converter=RoleListConverter,
        description="Set up to 5 bonus entry roles separated by comma",
    )
    messages: int | None = commands.flag(
        default=None,
        description="Set a required messages count",
    )
    level: int | None = commands.flag(
        default=None,
        description="Set a required level",
    )
    invites: int | None = commands.flag(
        default=None,
        description="Set a required invites count",
    )
    ignore: discord.Role | None = commands.flag(
        default=None,
        description="Set a required ignore role",
    )
    dm: bool = commands.flag(
        default=False,
        description="DM the winner on end",
    )
    reaction: bool = commands.flag(
        default=False,
        description="Use a 🎉 reaction to join instead of buttons",
    )

    @classmethod
    async def convert(cls, ctx, argument: str):
        for name, flag in cls.__commands_flags__.items():
            if flag.annotation is bool:
                argument = re.sub(
                    rf"--{re.escape(name)}(?=\s+--|\s*$)",
                    f"--{name} true",
                    argument,
                    flags=re.IGNORECASE,
                )
        return await super().convert(ctx, argument + " ")
