# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

import discord
from discord.ext import commands

from bot.slug.compat import Context
from asyncpg import UniqueViolationError
from bot.slug.compat import COLORS, EMOJIS

_VALID_MODULES = [
    "ban",
    "kick",
    "botadd",
    "channelcreate",
    "channeldelete",
    "rolecreate",
    "roledelete",
    "editrole",
    "giverole",
    "mute",
    "webhook",
    "vanity",
    "emoji_add",
    "emoji_remove",
    "emoji_update",
]


class WhitelistSelect(discord.ui.Select):
    def __init__(self, target, action: str, cog, ctx: Context):
        self.target = target
        self.action = action
        self.cog = cog
        self.ctx = ctx

        options = []
        for m in sorted(_VALID_MODULES):
            options.append(discord.SelectOption(label=m.capitalize(), value=m))

        super().__init__(
            placeholder=f"Select modules to {action}...",
            min_values=1,
            max_values=len(options),
            options=options,
        )

    async def callback(self, interaction: discord.Interaction):
        if interaction.user.id != self.ctx.author.id:
            return await interaction.response.send_message("This isn't your menu.", ephemeral=True)

        await interaction.response.defer()
        kind = "role" if isinstance(self.target, discord.Role) else "user"
        modules = self.values

        if self.action == "add":
            for mod in modules:
                try:
                    await self.cog.bot.db.execute(
                        "INSERT INTO antinuke.module_whitelist (guild_id, target_id, module, type) VALUES ($1, $2, $3, $4)",
                        self.ctx.guild.id,
                        self.target.id,
                        mod,
                        kind,
                    )
                except UniqueViolationError:
                    pass
                await self.cog.guardian.an_cache.add_module_whitelist(
                    self.ctx.guild.id, self.target.id, mod
                )

            desc = f"Successfully **added** {self.target.mention} to the antinuke whitelist for: "
            desc += ", ".join(f"`{m}`" for m in self.values)
            embed = discord.Embed(
                description=f"{EMOJIS.CONTEXT.APPROVE} " + desc, color=COLORS.APPROVE
            )
            await interaction.edit_original_response(embed=embed, view=None)

        elif self.action == "remove":
            if modules:
                await self.cog.bot.db.execute(
                    "DELETE FROM antinuke.module_whitelist WHERE guild_id = $1 AND target_id = $2 AND module = ANY($3)",
                    self.ctx.guild.id,
                    self.target.id,
                    modules,
                )
                for mod in modules:
                    await self.cog.guardian.an_cache.remove_module_whitelist(
                        self.ctx.guild.id, self.target.id, mod
                    )

            desc = (
                f"Successfully **removed** {self.target.mention} from the antinuke whitelist for: "
            )
            desc += ", ".join(f"`{m}`" for m in self.values)
            embed = discord.Embed(
                description=f"{EMOJIS.CONTEXT.APPROVE} " + desc, color=COLORS.APPROVE
            )
            await interaction.edit_original_response(embed=embed, view=None)


class GlobalButton(discord.ui.Button):
    def __init__(self, target, action: str, cog, ctx: Context):
        self.target = target
        self.action_type = action
        self.cog = cog
        self.ctx = ctx
        super().__init__(
            style=discord.ButtonStyle.secondary, label="Global", custom_id="whitelist_global_btn"
        )

    async def callback(self, interaction: discord.Interaction):
        if interaction.user.id != self.ctx.author.id:
            return await interaction.response.send_message("This isn't your menu.", ephemeral=True)

        await interaction.response.defer()
        kind = "role" if isinstance(self.target, discord.Role) else "user"

        if self.action_type == "add":
            try:
                await self.cog.bot.db.execute(
                    "INSERT INTO antinuke.whitelist (guild_id, target_id, type) VALUES ($1, $2, $3)",
                    self.ctx.guild.id,
                    self.target.id,
                    kind,
                )
            except UniqueViolationError:
                pass
            await self.cog.guardian.an_cache.add_whitelist(self.ctx.guild.id, self.target.id)

            desc = f"Successfully **added** {self.target.mention} to the global antinuke whitelist."
            embed = discord.Embed(
                description=f"{EMOJIS.CONTEXT.APPROVE} " + desc, color=COLORS.APPROVE
            )
            await interaction.edit_original_response(embed=embed, view=None)

        elif self.action_type == "remove":
            await self.cog.bot.db.execute(
                "DELETE FROM antinuke.whitelist WHERE guild_id = $1 AND target_id = $2",
                self.ctx.guild.id,
                self.target.id,
            )
            await self.cog.guardian.an_cache.remove_whitelist(self.ctx.guild.id, self.target.id)

            desc = f"Successfully **removed** {self.target.mention} from the global antinuke whitelist."
            embed = discord.Embed(
                description=f"{EMOJIS.CONTEXT.APPROVE} " + desc, color=COLORS.APPROVE
            )
            await interaction.edit_original_response(embed=embed, view=None)


class WhitelistView(discord.ui.View):
    def __init__(self, target, action: str, cog, ctx: Context):
        super().__init__(timeout=60)
        self.add_item(WhitelistSelect(target, action, cog, ctx))
        self.add_item(GlobalButton(target, action, cog, ctx))
