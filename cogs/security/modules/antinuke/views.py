# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

import asyncio
from contextlib import suppress
from typing import Optional

import discord

from bot.slug.compat import COLORS, EMOJIS

_DANGEROUS_PERMS = dict(
    administrator=False,
    kick_members=False,
    ban_members=False,
    manage_guild=False,
    manage_roles=False,
    manage_channels=False,
    manage_webhooks=False,
    mention_everyone=False,
)


async def _do_lockdown(
    guild: discord.Guild,
) -> tuple[int, int]:
    async def _lock(ch: discord.abc.GuildChannel) -> None:
        ow = ch.overwrites_for(guild.default_role)
        ow.send_messages = False
        await ch.set_permissions(guild.default_role, overwrite=ow, reason="Slug panic mode: lock")

    results = await asyncio.gather(
        *[_lock(ch) for ch in guild.channels],
        return_exceptions=True,
    )
    ok = sum(1 for r in results if not isinstance(r, Exception))
    return ok, len(results) - ok


async def _do_hide(
    guild: discord.Guild,
) -> tuple[int, int]:
    async def _hide(ch: discord.abc.GuildChannel) -> None:
        ow = ch.overwrites_for(guild.default_role)
        ow.view_channel = False
        await ch.set_permissions(guild.default_role, overwrite=ow, reason="Slug panic mode: hide")

    results = await asyncio.gather(
        *[_hide(ch) for ch in guild.channels],
        return_exceptions=True,
    )
    ok = sum(1 for r in results if not isinstance(r, Exception))
    return ok, len(results) - ok


async def _do_clear_webhooks(
    guild: discord.Guild,
) -> tuple[int, int]:
    try:
        webhooks = await guild.webhooks()
    except discord.Forbidden:
        return 0, 0
    if not webhooks:
        return 0, 0
    results = await asyncio.gather(
        *[w.delete(reason="Slug panic mode") for w in webhooks],
        return_exceptions=True,
    )
    ok = sum(1 for r in results if not isinstance(r, Exception))
    return ok, len(results) - ok


async def _clear_channel_pings(
    channel: discord.TextChannel,
) -> int:
    deleted = 0
    with suppress(discord.Forbidden, discord.HTTPException):
        async for msg in channel.history(limit=500):
            if msg.mention_everyone:
                with suppress(discord.Forbidden, discord.HTTPException):
                    await msg.delete()
                    deleted += 1
    return deleted


async def _do_clear_pings(
    guild: discord.Guild,
) -> int:
    results = await asyncio.gather(
        *[_clear_channel_pings(ch) for ch in guild.text_channels],
        return_exceptions=True,
    )
    return sum(r for r in results if isinstance(r, int))


async def _do_emergency(
    guild: discord.Guild,
) -> tuple[int, int]:
    async def _strip(role: discord.Role) -> bool:
        if role.managed or role.is_default() or role >= guild.me.top_role:
            return False
        new_p = discord.Permissions(role.permissions.value)
        new_p.update(**_DANGEROUS_PERMS)
        if new_p.value == role.permissions.value:
            return False
        await role.edit(permissions=new_p, reason="Slug panic mode: emergency")
        return True

    results = await asyncio.gather(
        *[_strip(r) for r in guild.roles],
        return_exceptions=True,
    )
    ok = sum(1 for r in results if r is True)
    fail = sum(1 for r in results if isinstance(r, Exception))
    return ok, fail


async def _do_delete_channels(
    guild: discord.Guild,
) -> tuple[int, int]:
    results = await asyncio.gather(
        *[ch.delete(reason="Slug panic mode: delete channels") for ch in guild.channels],
        return_exceptions=True,
    )
    ok = sum(1 for r in results if not isinstance(r, Exception))
    return ok, len(results) - ok


_ACTION_META: dict[str, tuple[str, str]] = {
    "auto_safety": (
        "Auto Safety Module",
        "Lock channels + clear webhooks + clear @everyone pings",
    ),
    "lockdown": (
        "Lock Channels",
        "Deny sending in all channels (channels stay visible)",
    ),
    "hide": (
        "Hide Channels",
        "Hide all channels from @everyone",
    ),
    "delete_channels": (
        "Delete Channels",
        "Permanently delete all channels",
    ),
    "emergency": (
        "Emergency Mode",
        "Strip dangerous permissions from all roles",
    ),
    "clear_webhooks": (
        "Clear Webhooks",
        "Delete all existing webhooks",
    ),
    "clear_pings": (
        "Clear @everyone Pings",
        "Delete messages containing @everyone or @here",
    ),
}

_ACTION_ORDER = [
    "auto_safety",
    "emergency",
    "clear_webhooks",
    "clear_pings",
    "lockdown",
    "hide",
    "delete_channels",
]


def _partial(emoji_str: str) -> discord.PartialEmoji | None:
    if not emoji_str:
        return None
    try:
        return discord.PartialEmoji.from_str(emoji_str)
    except Exception:
        return None


async def _run_action(guild: discord.Guild, action: str) -> str | None:
    if action == "auto_safety":
        (lo, lf), (wo, wf), pings = await asyncio.gather(
            _do_lockdown(guild),
            _do_clear_webhooks(guild),
            _do_clear_pings(guild),
        )
        return f"**Auto Safety:** {lo} locked, {wo} webhooks cleared, {pings} pings deleted"
    if action == "lockdown":
        ok, fail = await _do_lockdown(guild)
        return f"**Lock Channels:** {ok} locked · {fail} skipped"
    if action == "hide":
        ok, fail = await _do_hide(guild)
        return f"**Hide Channels:** {ok} hidden · {fail} skipped"
    if action == "delete_channels":
        ok, fail = await _do_delete_channels(guild)
        return f"**Delete Channels:** {ok} deleted · {fail} skipped"
    if action == "emergency":
        ok, fail = await _do_emergency(guild)
        return f"**Emergency Mode:** {ok} roles stripped · {fail} failed"
    if action == "clear_webhooks":
        ok, fail = await _do_clear_webhooks(guild)
        return f"**Clear Webhooks:** {ok} deleted · {fail} skipped"
    if action == "clear_pings":
        deleted = await _do_clear_pings(guild)
        return f"**Clear @everyone Pings:** {deleted} deleted"
    return None


class PanicModeSelect(discord.ui.Select):
    def __init__(self, author_id: int) -> None:
        self.author_id = author_id
        icon = _partial(getattr(EMOJIS.CONTEXT, "NEUTRAL", None) or "")
        options = [
            discord.SelectOption(
                label=label,
                value=key,
                description=desc,
                emoji=icon,
            )
            for key, (label, desc) in _ACTION_META.items()
        ]
        super().__init__(
            placeholder="Select one or more panic actions...",
            min_values=1,
            max_values=len(options),
            options=options,
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        if interaction.user.id != self.author_id:
            return await interaction.response.send_message(
                "This panel isn't yours.", ephemeral=True
            )

        await interaction.response.defer(ephemeral=True)
        guild = interaction.guild

        selected = sorted(
            self.values,
            key=lambda a: _ACTION_ORDER.index(a) if a in _ACTION_ORDER else 99,
        )
        lines: list[str] = []
        for action in selected:
            line = await _run_action(guild, action)
            if line:
                lines.append(line)

        emoji = getattr(EMOJIS.CONTEXT, "NEUTRAL", None) or ""
        title = f"{emoji} Panic Mode".strip()
        embed = discord.Embed(
            title=title,
            description="\n".join(lines) or "No actions were run.",
            color=COLORS.APPROVE,
        )
        embed.set_footer(text=f"Executed by {interaction.user} · {interaction.user.id}")
        await interaction.followup.send(embed=embed, ephemeral=True)


class PanicModeView(discord.ui.View):
    def __init__(self, author_id: int, *, timeout: float = 120.0) -> None:
        super().__init__(timeout=timeout)
        self.response: Optional[discord.Message] = None
        self.add_item(PanicModeSelect(author_id))

    async def on_timeout(self) -> None:
        for child in self.children:
            child.disabled = True
        with suppress(discord.HTTPException, discord.NotFound):
            if self.response:
                await self.response.edit(view=self)
