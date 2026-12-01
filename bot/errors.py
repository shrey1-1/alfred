"""One place that turns command errors into replies and error reports."""

import logging
import traceback
import uuid

import discord
from discord import app_commands
from discord.ext import commands

log = logging.getLogger(__name__)


class UserError(commands.CommandError):
    """Raise with a message to show it to the user as-is."""


def _perms(names: list[str]) -> str:
    return ", ".join(n.replace("_", " ").replace("guild", "server").title() for n in names)


def user_message(error: Exception) -> str | None:
    """A reply for errors caused by the user, or None for bugs."""
    match error:
        case commands.CommandNotFound():
            return ""  # stay quiet
        case commands.MissingPermissions() | app_commands.MissingPermissions():
            return f"You need **{_perms(error.missing_permissions)}** to do that."
        case commands.BotMissingPermissions() | app_commands.BotMissingPermissions():
            return f"I need **{_perms(error.missing_permissions)}** to do that."
        case commands.NoPrivateMessage():
            return "That only works in a server."
        case commands.NotOwner():
            return "That command is for the bot owner."
        case commands.CommandOnCooldown():
            return f"Slow down. Try again in {error.retry_after:.0f}s."
        case commands.MaxConcurrencyReached():
            return "You're already running that. Wait for it to finish."
        case UserError() | commands.UserInputError():
            return str(error)
        case commands.CheckFailure() | app_commands.CheckFailure():
            return "You can't use that here."
        case discord.Forbidden():
            return "Discord says I'm not allowed to do that. Check my role and channel permissions."
    return None


def unwrap(error: Exception) -> Exception:
    while isinstance(
        error,
        commands.CommandInvokeError | commands.HybridCommandError | app_commands.CommandInvokeError,
    ):
        error = error.original
    return error


async def handle(ctx: commands.Context, error: Exception) -> None:
    error = unwrap(error)
    msg = user_message(error)
    if msg == "":
        return
    if msg is not None:
        if isinstance(error, commands.UserInputError) and ctx.command:
            msg += (
                f"\nUsage: `{ctx.clean_prefix}{ctx.command.qualified_name} {ctx.command.signature}`"
            )
        await _reply(ctx, msg)
        return

    ref = uuid.uuid4().hex[:8]
    tb = "".join(traceback.format_exception(error))
    log.error("command %s failed [%s]\n%s", ctx.command, ref, tb)
    await _reply(ctx, f"Something went wrong on my end. Reference: `{ref}`")
    await report(
        ctx.bot,
        f"`{ref}` **{ctx.command}** by {ctx.author} ({ctx.author.id})"
        f" in {ctx.guild} ({getattr(ctx.guild, 'id', 'DM')})",
        tb,
    )


async def report(bot: commands.Bot, title: str, tb: str) -> None:
    channel_id = bot.cfg.error_log_channel_id
    channel = bot.get_channel(channel_id) if channel_id else None
    if channel is None:
        return
    try:
        await channel.send(f"{title}\n```py\n{tb[-1800:]}\n```")
    except discord.HTTPException:
        log.exception("could not post to the error log channel")


async def _reply(ctx: commands.Context, msg: str) -> None:
    try:
        await ctx.send(msg, ephemeral=True)
    except discord.HTTPException:
        pass
