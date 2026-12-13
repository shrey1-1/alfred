"""Core commands: help, ping, about, invite, prefix, sync. Plus guild and usage logs."""

import platform
import time
from datetime import datetime

import discord
from discord import app_commands
from discord.ext import commands

from bot import command_sync, squall

from .help import send_help
from .selftest import selftest

INVITE_PERMISSIONS = discord.Permissions(administrator=True)  # anti-nuke needs to act on anything


class Core(commands.Cog):
    """Help, bot info, invite, prefix and no-prefix settings."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot

    # --- help -----------------------------------------------------------

    @commands.hybrid_command(name="help")
    @app_commands.describe(command="A command or category to show details for")
    async def help_(self, ctx: commands.Context, *, command: str | None = None):
        """List commands, or show details for one."""
        await send_help(ctx, command)

    # --- info -----------------------------------------------------------

    @commands.hybrid_command()
    async def ping(self, ctx: commands.Context):
        """Show gateway and REST latency."""
        start = time.perf_counter()
        msg = await ctx.send("Pinging…")
        rest = (time.perf_counter() - start) * 1000
        via = "squall" if squall.using_squall() else "direct"
        await msg.edit(
            content=f"Gateway {self.bot.latency * 1000:.0f} ms · REST {rest:.0f} ms ({via})"
        )

    @commands.hybrid_command()
    async def about(self, ctx: commands.Context):
        """About the bot."""
        up = int(time.time() - self.bot.started_at)
        e = discord.Embed(title=str(self.bot.user), description="An all-in-one Discord bot.")
        e.add_field(name="Servers", value=str(len(self.bot.guilds)))
        e.add_field(name="Uptime", value=f"{up // 86400}d {up % 86400 // 3600}h {up % 3600 // 60}m")
        e.add_field(name="REST", value="squall" if squall.using_squall() else "direct")
        e.set_footer(text=f"Python {platform.python_version()} · discord.py {discord.__version__}")
        await ctx.send(embed=e)

    @commands.hybrid_command()
    async def invite(self, ctx: commands.Context):
        """Get the link to add the bot to a server."""
        client_id = self.bot.cfg.client_id or self.bot.user.id
        await ctx.send(discord.utils.oauth_url(client_id, permissions=INVITE_PERMISSIONS))

    # --- settings -------------------------------------------------------

    @commands.hybrid_command()
    @commands.guild_only()
    @app_commands.describe(new="New prefix (1-10 characters), or 'reset'")
    async def prefix(self, ctx: commands.Context, new: str | None = None):
        """Show or change this server's prefix."""
        if new is None:
            current = await self.bot.settings.get(ctx.guild.id, "prefix") or ctx.bot.DEFAULT_PREFIX
            return await ctx.send(f"Prefix here is `{current}`.")
        if not ctx.author.guild_permissions.manage_guild:
            raise commands.MissingPermissions(["manage_guild"])
        if new.lower() == "reset":
            await self.bot.settings.set(ctx.guild.id, "prefix", None)
            return await ctx.send(f"Prefix reset to `{ctx.bot.DEFAULT_PREFIX}`.")
        if not 1 <= len(new) <= 10 or any(c.isspace() for c in new):
            raise commands.BadArgument("A prefix is 1-10 characters with no spaces.")
        await self.bot.settings.set(ctx.guild.id, "prefix", new)
        await ctx.send(f"Prefix set to `{new}`.")

    @commands.hybrid_command()
    @commands.guild_only()
    @commands.check_any(commands.is_owner(), commands.has_permissions(administrator=True))
    @app_commands.default_permissions(administrator=True)
    async def noprefix(self, ctx: commands.Context):
        """Toggle running commands without a prefix, for you in this server (admins, bot owners)."""
        users = await self.bot.noprefix_members(ctx.guild.id)
        if ctx.author.id in users:
            await self.bot.pool.execute(
                "DELETE FROM noprefix WHERE guild_id = $1 AND user_id = $2",
                ctx.guild.id,
                ctx.author.id,
            )
            users.discard(ctx.author.id)
            return await ctx.send("No-prefix is **off** for you here.", ephemeral=True)
        await self.bot.pool.execute(
            "INSERT INTO noprefix (guild_id, user_id) VALUES ($1, $2) ON CONFLICT DO NOTHING",
            ctx.guild.id,
            ctx.author.id,
        )
        users.add(ctx.author.id)
        await ctx.send(
            "No-prefix is **on** for you here: messages starting with a command name run it "
            "(e.g. `ban @user`). Run `noprefix` again to turn it off.",
            ephemeral=True,
        )

    # --- owner ----------------------------------------------------------

    @commands.command(name="selftest")
    @commands.check_any(commands.is_owner(), commands.has_permissions(administrator=True))
    @commands.guild_only()
    # One run per server at a time: a second `full` run would delete the first's sandbox.
    @commands.max_concurrency(1, per=commands.BucketType.guild, wait=False)
    async def selftest_(self, ctx: commands.Context, *, mode: str = ""):
        """Test commands that haven't passed a self-test yet and report which ones crash
        (server admins and the bot owner). Use a test channel. `selftest full` also runs
        setup/config commands against a temporary sandbox; add `all` (`selftest all`,
        `selftest full all`) to re-check everything."""
        words = set(mode.lower().split())
        await selftest(ctx, full="full" in words, everything="all" in words)

    @commands.command(hidden=True)
    @commands.is_owner()
    async def sync(self, ctx: commands.Context, scope: str = "global"):
        """Sync slash commands now and show which commands this version added or removed.
        The bot already syncs by itself when it starts with changed slash commands.
        'here' also removes this server's old per-server copies (they listed commands twice)."""
        if scope == "here" and ctx.guild:
            self.bot.tree.clear_commands(guild=ctx.guild)
            await self.bot.tree.sync(guild=ctx.guild)
        count = await command_sync.sync_slash(self.bot, force=True)
        slash = {c.qualified_name for c in self.bot.tree.walk_commands()}
        p = ctx.clean_prefix

        def names(items: list[str]) -> str:
            text = ", ".join(f"`/{n}`" if n in slash else f"`{p}{n}`" for n in items)
            return text if len(text) <= 1024 else text[:1000] + f" … ({len(items)} in all)"

        e = discord.Embed(
            title="Commands synced",
            description=f"{count} slash commands are live. Press Ctrl+R in Discord if the "
            "`/` menu hasn't updated.",
            color=discord.Color.green(),
        )
        changes = await command_sync.last_changes(self.bot)
        if changes:
            e.add_field(
                name=f"Added ({len(changes['added'])})",
                value=names(changes["added"]) or "none",
                inline=False,
            )
            e.add_field(
                name=f"Removed ({len(changes['removed'])})",
                value=names(changes["removed"]) or "none",
                inline=False,
            )
            e.set_footer(text="Changes in the version running since")
            e.timestamp = datetime.fromisoformat(changes["at"])
        else:
            e.add_field(
                name="Changes", value="None recorded yet: they're tracked from the next update on."
            )
        await ctx.send(embed=e)

    # --- logs -----------------------------------------------------------

    @commands.Cog.listener()
    async def on_guild_join(self, guild: discord.Guild):
        await self._guild_event(guild, "Joined", discord.Color.green())

    @commands.Cog.listener()
    async def on_guild_remove(self, guild: discord.Guild):
        await self._guild_event(guild, "Left", discord.Color.red())

    async def _guild_event(self, guild: discord.Guild, verb: str, color: discord.Color):
        cid = self.bot.cfg.guild_events_log_channel_id
        channel = self.bot.get_channel(cid) if cid else None
        if channel:
            e = discord.Embed(title=f"{verb} {guild.name}", color=color)
            e.add_field(name="ID", value=str(guild.id))
            e.add_field(name="Members", value=str(guild.member_count))
            e.set_footer(text=f"Now in {len(self.bot.guilds)} servers")
            await channel.send(embed=e)

    @commands.Cog.listener()
    async def on_command_completion(self, ctx: commands.Context):
        url = self.bot.cfg.command_webhook_url
        if not url:
            return
        where = f"{ctx.guild} ({ctx.guild.id})" if ctx.guild else "DM"
        kind = "/" if ctx.interaction else ctx.clean_prefix
        try:
            await discord.Webhook.from_url(url, client=self.bot).send(
                f"`{kind}{ctx.command.qualified_name}` by {ctx.author} ({ctx.author.id})"
                f" in {where}",
                allowed_mentions=discord.AllowedMentions.none(),
            )
        except discord.HTTPException:
            pass


async def setup(bot: commands.Bot):
    await bot.add_cog(Core(bot))
