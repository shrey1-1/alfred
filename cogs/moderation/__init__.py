"""Moderation: punishments, warnings, cases, mod log, purge."""

import logging
from contextlib import suppress
from datetime import timedelta
from typing import Literal

import discord
from discord import app_commands
from discord.ext import commands, tasks
from discord.utils import utcnow

from bot.checks import check_hierarchy, mod_perms
from bot.errors import UserError
from bot.utils import Duration, human_duration

from . import appeals, cases

log = logging.getLogger(__name__)
MAX_TIMEOUT = timedelta(days=28)  # Discord's limit
NONE = discord.AllowedMentions.none()


def who(user: discord.abc.User) -> str:
    return f"**{user}** (`{user.id}`)"


def audit(ctx: commands.Context, reason: str | None) -> str:
    return f"{ctx.author} ({ctx.author.id}): {reason or 'no reason given'}"[:512]


async def dm(user: discord.abc.User, text: str, view: discord.ui.View | None = None) -> None:
    with suppress(discord.HTTPException):
        await user.send(text, view=view) if view else await user.send(text)


class Moderation(commands.Cog):
    """Bans, kicks, timeouts, warnings, cases, mod log, purge and ban appeals."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot

    async def cog_load(self) -> None:
        self.bot.add_dynamic_items(appeals.AppealButton, appeals.AppealDecision)
        self.expire.start()

    async def cog_unload(self) -> None:
        self.expire.cancel()

    async def log(
        self,
        guild: discord.Guild,
        action: str,
        target_id: int,
        moderator_id: int,
        reason: str | None,
        expires_at=None,
    ) -> int:
        """Record a case, post it to the mod log, and tell other cogs."""
        case = await cases.create(
            self.bot.pool, guild.id, action, target_id, moderator_id, reason, expires_at
        )
        channel_id = await self.bot.settings.get(guild.id, "modlog_channel_id")
        channel = guild.get_channel(channel_id) if channel_id else None
        if channel:
            try:
                await channel.send(embed=cases.embed(case), allowed_mentions=NONE)
            except discord.HTTPException:
                log.warning("mod log post failed in %s", guild.id)
        # slug's signature, which its logging listener (cogs/setup) expects.
        actor = await self._resolve(guild, moderator_id)
        target = guild.get_channel(target_id) or await self._resolve(guild, target_id)
        self.bot.dispatch("mod_action", guild, actor, target, action, reason or "", case["case_id"])
        return case["case_id"]

    async def _resolve(self, guild: discord.Guild, user_id: int):
        user = guild.get_member(user_id) or self.bot.get_user(user_id)
        if user is None:
            with suppress(discord.HTTPException):
                user = await self.bot.fetch_user(user_id)
        return user or discord.Object(user_id)

    # --- punishments ----------------------------------------------------

    @commands.hybrid_command()
    @mod_perms(ban_members=True)
    @app_commands.describe(duration="How long, e.g. 7d. Empty for permanent")
    async def ban(
        self,
        ctx: commands.Context,
        user: discord.Member | discord.User,
        duration: Duration | None = None,
        *,
        reason: str | None = None,
    ):
        """Ban a user, optionally for a while: `ban @user 7d spamming`."""
        check_hierarchy(ctx, user)
        await ctx.defer()
        length = f" for {human_duration(duration)}" if duration else ""
        if isinstance(user, discord.Member):
            appeal_on = await self.bot.settings.get(ctx.guild.id, "appeal_channel_id")
            await dm(
                user,
                f"You were banned from **{ctx.guild}**{length}. Reason: {reason or 'none given'}",
                appeals.ban_dm_view(ctx.guild.id, user.id) if appeal_on else None,
            )
        await ctx.guild.ban(user, reason=audit(ctx, reason), delete_message_seconds=0)
        await cases.deactivate(self.bot.pool, ctx.guild.id, user.id, "ban")  # replaces a temp ban
        expires = utcnow() + duration if duration else None
        n = await self.log(ctx.guild, "ban", user.id, ctx.author.id, reason, expires)
        await ctx.send(f"Banned {who(user)}{length} · case #{n}", allowed_mentions=NONE)

    @commands.hybrid_command()
    @mod_perms(ban_members=True)
    async def unban(self, ctx: commands.Context, user: discord.User, *, reason: str | None = None):
        """Lift a ban."""
        try:
            await ctx.guild.unban(user, reason=audit(ctx, reason))
        except discord.NotFound:
            raise UserError(f"{who(user)} isn't banned.") from None
        await cases.deactivate(self.bot.pool, ctx.guild.id, user.id, "ban")
        n = await self.log(ctx.guild, "unban", user.id, ctx.author.id, reason)
        await ctx.send(f"Unbanned {who(user)} · case #{n}", allowed_mentions=NONE)

    @commands.hybrid_command()
    @mod_perms(ban_members=True)
    async def softban(
        self, ctx: commands.Context, member: discord.Member, *, reason: str | None = None
    ):
        """Ban and unban at once to delete a member's last 7 days of messages."""
        check_hierarchy(ctx, member)
        await ctx.defer()
        await dm(member, f"You were kicked from **{ctx.guild}**. Reason: {reason or 'none given'}")
        await ctx.guild.ban(member, reason=audit(ctx, reason), delete_message_seconds=7 * 86400)
        await ctx.guild.unban(member, reason=audit(ctx, "softban"))
        n = await self.log(ctx.guild, "softban", member.id, ctx.author.id, reason)
        await ctx.send(f"Softbanned {who(member)} · case #{n}", allowed_mentions=NONE)

    @commands.hybrid_command()
    @mod_perms(kick_members=True)
    async def kick(
        self, ctx: commands.Context, member: discord.Member, *, reason: str | None = None
    ):
        """Kick a member."""
        check_hierarchy(ctx, member)
        await dm(member, f"You were kicked from **{ctx.guild}**. Reason: {reason or 'none given'}")
        await member.kick(reason=audit(ctx, reason))
        n = await self.log(ctx.guild, "kick", member.id, ctx.author.id, reason)
        await ctx.send(f"Kicked {who(member)} · case #{n}", allowed_mentions=NONE)

    @commands.hybrid_command(aliases=["mute"])
    @mod_perms(moderate_members=True)
    @app_commands.describe(duration="How long, e.g. 10m, 2h, 7d (max 28d). Default 10m")
    async def timeout(
        self,
        ctx: commands.Context,
        member: discord.Member,
        duration: Duration | None = None,
        *,
        reason: str | None = None,
    ):
        """Time a member out: `timeout @user 1h`."""
        check_hierarchy(ctx, member)
        duration = duration or timedelta(minutes=10)
        if duration > MAX_TIMEOUT:
            raise UserError("Discord allows timeouts of up to 28 days.")
        await member.timeout(duration, reason=audit(ctx, reason))
        expires = utcnow() + duration
        n = await self.log(ctx.guild, "timeout", member.id, ctx.author.id, reason, expires)
        await ctx.send(
            f"Timed out {who(member)} for {human_duration(duration)} · case #{n}",
            allowed_mentions=NONE,
        )

    @commands.hybrid_command(aliases=["unmute"])
    @mod_perms(moderate_members=True)
    async def untimeout(
        self, ctx: commands.Context, member: discord.Member, *, reason: str | None = None
    ):
        """End a member's timeout."""
        check_hierarchy(ctx, member)
        if not member.is_timed_out():
            raise UserError(f"{who(member)} isn't timed out.")
        await member.timeout(None, reason=audit(ctx, reason))
        await cases.deactivate(self.bot.pool, ctx.guild.id, member.id, "timeout")
        n = await self.log(ctx.guild, "untimeout", member.id, ctx.author.id, reason)
        await ctx.send(f"Removed the timeout on {who(member)} · case #{n}", allowed_mentions=NONE)

    # --- warnings -------------------------------------------------------

    @commands.hybrid_command()
    @mod_perms(moderate_members=True)
    async def warn(self, ctx: commands.Context, member: discord.Member, *, reason: str):
        """Warn a member."""
        check_hierarchy(ctx, member)
        n = await self.log(ctx.guild, "warn", member.id, ctx.author.id, reason)
        await dm(member, f"You were warned in **{ctx.guild}**: {reason}")
        active = await cases.for_target(
            self.bot.pool, ctx.guild.id, member.id, "warn", active_only=True, limit=100
        )
        await ctx.send(
            f"Warned {who(member)} ({len(active)} active) · case #{n}", allowed_mentions=NONE
        )

    @commands.hybrid_command()
    @mod_perms(moderate_members=True)
    async def warnings(self, ctx: commands.Context, user: discord.Member | discord.User):
        """List a member's active warnings."""
        rows = await cases.for_target(self.bot.pool, ctx.guild.id, user.id, "warn", True)
        if not rows:
            return await ctx.send(f"{who(user)} has no active warnings.", allowed_mentions=NONE)
        e = discord.Embed(
            title=f"Warnings for {user}", description="\n".join(map(cases.line, rows))
        )
        await ctx.send(embed=e)

    @commands.hybrid_command()
    @mod_perms(moderate_members=True)
    async def clearwarns(
        self,
        ctx: commands.Context,
        user: discord.Member | discord.User,
        *,
        reason: str | None = None,
    ):
        """Clear a member's active warnings."""
        if isinstance(user, discord.Member):
            check_hierarchy(ctx, user)
        cleared = await cases.deactivate(self.bot.pool, ctx.guild.id, user.id, "warn")
        if not cleared:
            raise UserError(f"{who(user)} has no active warnings.")
        n = await self.log(ctx.guild, "clearwarns", user.id, ctx.author.id, reason)
        await ctx.send(
            f"Cleared {cleared} warning(s) for {who(user)} · case #{n}", allowed_mentions=NONE
        )

    # --- cases ----------------------------------------------------------

    @commands.hybrid_command(name="case")
    @mod_perms(moderate_members=True)
    async def case_(self, ctx: commands.Context, number: int):
        """Show a case."""
        case = await cases.get(self.bot.pool, ctx.guild.id, number)
        if case is None:
            raise UserError(f"There's no case #{number}.")
        await ctx.send(embed=cases.embed(case))

    @commands.hybrid_command()
    @mod_perms(moderate_members=True)
    async def reason(self, ctx: commands.Context, number: int, *, reason: str):
        """Change a case's reason. Your own cases, or any with Manage Server."""
        case = await cases.get(self.bot.pool, ctx.guild.id, number)
        if case is None:
            raise UserError(f"There's no case #{number}.")
        if case["moderator_id"] != ctx.author.id and not ctx.author.guild_permissions.manage_guild:
            raise UserError("Only the case's moderator or someone with Manage Server can edit it.")
        old = case["reason"] or "none"
        await cases.set_reason(self.bot.pool, ctx.guild.id, number, f"{reason} (was: {old})"[:1000])
        await ctx.send(f"Updated the reason for case #{number}.")

    @commands.hybrid_command()
    @mod_perms(moderate_members=True)
    async def history(self, ctx: commands.Context, user: discord.Member | discord.User):
        """A user's last 15 cases."""
        rows = await cases.for_target(self.bot.pool, ctx.guild.id, user.id)
        if not rows:
            return await ctx.send(f"{who(user)} has no cases.", allowed_mentions=NONE)
        e = discord.Embed(title=f"History for {user}", description="\n".join(map(cases.line, rows)))
        await ctx.send(embed=e)

    @commands.hybrid_group(fallback="show")
    @mod_perms(manage_guild=True)
    async def modlog(self, ctx: commands.Context):
        """Show the mod log channel."""
        channel_id = await self.bot.settings.get(ctx.guild.id, "modlog_channel_id")
        await ctx.send(f"Mod log: <#{channel_id}>" if channel_id else "The mod log is off.")

    @modlog.command(name="set")
    @commands.has_permissions(manage_guild=True)
    async def modlog_set(self, ctx: commands.Context, channel: discord.TextChannel):
        """Post every case to this channel."""
        if not channel.permissions_for(ctx.guild.me).send_messages:
            raise UserError(f"I can't send messages in {channel.mention}.")
        await self.bot.settings.set(ctx.guild.id, "modlog_channel_id", channel.id)
        await ctx.send(f"Cases will be posted to {channel.mention}.")

    @modlog.command(name="off")
    @commands.has_permissions(manage_guild=True)
    async def modlog_off(self, ctx: commands.Context):
        """Stop posting cases."""
        await self.bot.settings.set(ctx.guild.id, "modlog_channel_id", None)
        await ctx.send("The mod log is off.")

    @commands.hybrid_group(name="appeals", fallback="show")
    @mod_perms(manage_guild=True)
    async def appeals_(self, ctx: commands.Context):
        """Show where ban appeals go."""
        channel_id = await self.bot.settings.get(ctx.guild.id, "appeal_channel_id")
        await ctx.send(
            f"Ban appeals go to <#{channel_id}>." if channel_id else "Ban appeals are off."
        )

    @appeals_.command(name="set")
    @commands.has_permissions(manage_guild=True)
    async def appeals_set(self, ctx: commands.Context, channel: discord.TextChannel):
        """Banned members get an Appeal button; appeals arrive here."""
        if not channel.permissions_for(ctx.guild.me).send_messages:
            raise UserError(f"I can't send messages in {channel.mention}.")
        await self.bot.settings.set(ctx.guild.id, "appeal_channel_id", channel.id)
        await ctx.send(
            f"Ban appeals will go to {channel.mention}. Members with Ban Members decide."
        )

    @appeals_.command(name="off")
    @commands.has_permissions(manage_guild=True)
    async def appeals_off(self, ctx: commands.Context):
        """Stop taking appeals."""
        await self.bot.settings.set(ctx.guild.id, "appeal_channel_id", None)
        await ctx.send("Ban appeals are off.")

    # --- purge ----------------------------------------------------------

    @commands.hybrid_command(aliases=["clear"])
    @mod_perms(manage_messages=True, read_message_history=True)
    @app_commands.describe(
        amount="How many matching messages to delete",
        user="Only this member's messages",
        kind="Only this kind of message",
        contains="Only messages containing this text",
    )
    async def purge(
        self,
        ctx: commands.Context,
        amount: commands.Range[int, 1, 500],
        user: discord.Member | None = None,
        kind: Literal["bots", "humans", "links", "attachments"] | None = None,
        *,
        contains: str | None = None,
    ):
        """Delete recent messages: `purge 50`, `purge 20 @user`, `purge 30 links`."""
        await ctx.defer(ephemeral=True)

        def match(m: discord.Message) -> bool:
            return not m.pinned and all(
                (
                    user is None or m.author.id == user.id,
                    kind != "bots" or m.author.bot,
                    kind != "humans" or not m.author.bot,
                    kind != "links" or "http://" in m.content or "https://" in m.content,
                    kind != "attachments" or bool(m.attachments),
                    contains is None or contains.lower() in m.content.lower(),
                )
            )

        before = None
        if ctx.interaction is None:
            before = ctx.message
            with suppress(discord.HTTPException):
                await ctx.message.delete()
        # Bulk delete only works on messages under 14 days old.
        cutoff = utcnow() - timedelta(days=14) + timedelta(minutes=1)
        found = []
        async for m in ctx.channel.history(
            limit=1000, before=before, after=cutoff, oldest_first=False
        ):
            if match(m):
                found.append(m)
                if len(found) >= amount:
                    break
        if not found:
            raise UserError("No matching messages from the last 14 days.")
        for i in range(0, len(found), 100):
            await ctx.channel.delete_messages(found[i : i + 100])

        filters = ", ".join(
            x for x in (user and f"from {user}", kind, contains and f"containing {contains!r}") if x
        )
        note = f"{len(found)} messages in #{ctx.channel}" + (f" ({filters})" if filters else "")
        n = await self.log(ctx.guild, "purge", ctx.channel.id, ctx.author.id, note)
        await ctx.send(f"Deleted {len(found)} messages · case #{n}", ephemeral=True, delete_after=5)

    # --- temporary bans -------------------------------------------------

    @tasks.loop(seconds=30)
    async def expire(self):
        # ponytail: one query every 30s scans active temp bans; fine until thousands of servers.
        for case in await cases.due(self.bot.pool, "ban"):
            try:
                await self._expire_ban(case)
            except Exception:
                log.exception("could not lift temp ban, case %s", case["case_id"])

    async def _expire_ban(self, case) -> None:
        guild = self.bot.get_guild(case["guild_id"])
        if guild is not None:
            reason = f"Temporary ban expired (case #{case['case_id']})"
            with suppress(discord.NotFound):  # already unbanned by hand
                await guild.unban(discord.Object(case["target_id"]), reason=reason)
            await self.log(guild, "unban", case["target_id"], self.bot.user.id, reason)
        await cases.deactivate(self.bot.pool, case["guild_id"], case["target_id"], "ban")

    @expire.before_loop
    async def _before_expire(self):
        await self.bot.wait_until_ready()


async def setup(bot: commands.Bot):
    await bot.add_cog(Moderation(bot))
