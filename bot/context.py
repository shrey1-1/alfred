"""Command context with the helpers slug-derived cogs expect.

Message strings come from locales/en.json (moderation strings from slug, MIT,
Copyright (c) 2026 slug). Only English for now.
"""

import json
from contextlib import suppress
from pathlib import Path

import discord
from discord.ext import commands

_STRINGS: dict[str, str] = json.loads(
    (Path(__file__).resolve().parent.parent / "locales" / "en.json").read_text(encoding="utf-8")
)
EMOJI = {"approve": "✅", "warn": "⚠️", "error": "❌", "neutral": "ℹ️"}
COLOR = discord.Color(0x2B2D31)


class _Blank(dict):
    def __missing__(self, key):
        return "{" + key + "}"


def tr(key: str, **kwargs) -> str:
    text = _STRINGS.get(key, key)
    return text.format_map(_Blank(kwargs)) if kwargs else text


class LockSettings:
    """The per-server lockdown settings slug's lockdown module reads as ctx.settings."""

    def __init__(self, bot, guild: discord.Guild, lock_role_id, lock_ignore_ids):
        self.bot, self.guild = bot, guild
        self.lock_role_id = lock_role_id
        self.lock_ignore_ids: list[int] = list(lock_ignore_ids or [])

    @property
    def lock_role(self) -> discord.Role:
        return self.guild.get_role(self.lock_role_id or 0) or self.guild.default_role

    @property
    def lock_ignore(self) -> list:
        return [c for i in self.lock_ignore_ids if (c := self.guild.get_channel(i))]

    async def update(self, **values) -> None:
        for key, value in values.items():
            setattr(self, key, value)
        s = self.bot.settings
        await s.set(self.guild.id, "lock_role_id", self.lock_role_id)
        await s.set(self.guild.id, "lock_ignore_ids", self.lock_ignore_ids)


class _Confirm(discord.ui.View):
    def __init__(self, user_id: int, labels: dict, timeout: float):
        super().__init__(timeout=timeout)
        self.user_id, self.value = user_id, None
        self.yes.label = labels.get("approve", "Approve")
        self.no.label = labels.get("decline", "Decline")

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return interaction.user.id == self.user_id

    @discord.ui.button(style=discord.ButtonStyle.green)
    async def yes(self, interaction: discord.Interaction, _):
        self.value = True
        await interaction.response.defer()
        self.stop()

    @discord.ui.button(style=discord.ButtonStyle.red)
    async def no(self, interaction: discord.Interaction, _):
        self.value = False
        await interaction.response.defer()
        self.stop()


class Context(commands.Context):
    settings: LockSettings | None = None
    response: discord.Message | None = None  # last message sent by this context

    async def send(self, *args, **kwargs):
        message = await super().send(*args, **kwargs)
        self.response = message
        return message

    async def tr(self, key: str, **kwargs) -> str:
        return tr(key, **kwargs)

    @property
    def color(self) -> discord.Color:
        return COLOR

    @property
    def replied_message(self) -> discord.Message | None:
        ref = self.message.reference if self.message else None
        return ref.resolved if ref and isinstance(ref.resolved, discord.Message) else None

    async def _say(self, kind: str, message: str, *extra: str, patch=None):
        desc = "\n".join([f"{EMOJI[kind]} {self.author.mention}: {message}", *filter(None, extra)])
        embed = discord.Embed(color=COLOR, description=desc)
        if patch:
            return await patch.edit(embed=embed)
        return await self.send(embed=embed)

    async def approve(self, message: str, *extra: str, patch=None):
        return await self._say("approve", message, *extra, patch=patch)

    async def warn(self, message: str, *extra: str, patch=None):
        return await self._say("warn", message, *extra, patch=patch)

    async def error(self, message: str, *extra: str, patch=None):
        return await self._say("error", message, *extra, patch=patch)

    async def neutral(self, message: str, *extra: str, patch=None):
        return await self._say("neutral", message, *extra, patch=patch)

    async def check(self) -> None:
        if self.message and not self.interaction:
            with suppress(discord.HTTPException):
                await self.message.add_reaction(EMOJI["approve"])

    async def send_help(self, *args) -> None:
        target = args[0] if args else self.command
        name = getattr(target, "qualified_name", target)
        await self.invoke(self.bot.get_command("help"), command=name)

    async def prompt(
        self,
        description: str = "",
        title=None,
        *,
        user=None,
        timeout=60,  # noqa: ASYNC109 (slug's signature)
        message=None,
        labels=None,
        color=None,
        delete_after=True,
    ) -> bool | None:
        view = _Confirm((user or self.author).id, labels or {}, timeout)
        embed = discord.Embed(description=description, title=title, color=color or COLOR)
        if message:
            await message.edit(embed=embed, view=view)
        else:
            message = await self.send(embed=embed, view=view)
        await view.wait()
        if delete_after:
            with suppress(discord.HTTPException):
                await message.delete()
        return view.value

    confirm = prompt
