"""Permission and role-hierarchy checks shared by moderation commands."""

import discord
from discord import app_commands
from discord.ext import commands

from bot.errors import UserError


def mod_perms(**perms: bool):
    """Require these permissions from the author and the bot, server only.

    Also sets the slash command's default permissions, which hybrid commands
    do not derive from has_permissions on their own.
    """

    def decorator(func):
        func = commands.guild_only()(func)
        func = commands.has_permissions(**perms)(func)
        func = commands.bot_has_permissions(**perms)(func)
        return app_commands.default_permissions(**perms)(func)

    return decorator


def check_hierarchy(ctx: commands.Context, target: discord.Member | discord.User) -> None:
    """Refuse the owner, yourself, the bot, and anyone ranked at or above you or the bot."""
    action = ctx.command.name if ctx.command else "act on"
    guild = ctx.guild
    if target.id == guild.owner_id:
        raise UserError(f"You can't {action} the server owner.")
    if target.id == ctx.author.id:
        raise UserError(f"You can't {action} yourself.")
    if target.id == ctx.bot.user.id:
        raise UserError(f"I can't {action} myself.")
    if not isinstance(target, discord.Member):
        return  # not in the server: no roles to compare
    if ctx.author.id != guild.owner_id and target.top_role >= ctx.author.top_role:
        raise UserError(f"{target.mention}'s top role is equal to or above yours.")
    if target.top_role >= guild.me.top_role:
        raise UserError(f"{target.mention}'s top role is equal to or above mine. Move my role up.")
