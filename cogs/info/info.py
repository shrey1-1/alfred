# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug: extensions/cogs/misc/miscellaneous.py (list group, roleinfo,
# membercount, avatar, banner, serveravatar, memberbanner, servericon, serverbanner).
# Changes: list bans has no temp-ban expiry (Alfred has no mod.tempban),
# list boosters has no "lost" subcommand (no lost-booster tracker), and list members is
# Alfred's own. slug's namehistory is not ported (it tracks people's old names).
"""Server info: list roles, members, bots, bans, invites, emojis..., roleinfo, membercount,
avatars and banners."""

from __future__ import annotations

import asyncio
from contextlib import suppress
from typing import Optional

import discord
from discord import Embed, Message, Role, app_commands, ui
from discord.ext.commands import BucketType, Cog, command, cooldown, group
from discord.utils import format_dt, utcnow

from bot.slug.compat import COLORS, Context, FakePerms
from bot.slug.paginator import Paginator


# from slug misc: every member, fetched from the gateway when the cache is incomplete
async def _guild_members(guild: discord.Guild, *, timeout: float = 10.0) -> list[discord.Member]:
    if guild.chunked:
        return list(guild.members)
    try:
        fetched = await asyncio.wait_for(guild.chunk(cache=False), timeout=timeout)
    except Exception:  # noqa: BLE001 - fall back to whoever is cached
        return list(guild.members)
    return fetched or list(guild.members)


def order_members(members: list[discord.Member], order: str) -> list[discord.Member]:
    """`new` (default): newest joins first; `old`: oldest first; `az`: by name."""
    order = order.lower()
    if order in ("az", "a-z", "name"):
        return sorted(members, key=lambda m: m.display_name.lower())
    joined = lambda m: m.joined_at or utcnow()  # noqa: E731
    return sorted(members, key=joined, reverse=order not in ("old", "oldest"))


class Info(Cog):
    """Look up the server: roles, members, bots, bans, invites, emojis."""

    def __init__(self, bot):
        self.bot = bot

    async def cog_check(self, ctx: Context) -> bool:
        return ctx.guild is not None  # every command here describes a server

    @group(name="list", aliases=["l"], invoke_without_command=True)
    async def list(self, ctx: Context):
        await ctx.send_help(ctx.command)

    @list.command(
        name="members",
        aliases=["everyone"],
        brief="az",
        description="View every member: newest first, or `old` (oldest first) or `az` (A-Z).",
    )
    async def list_members(self, ctx: Context, order: str = "new"):
        # Alfred's own; slug had no full member list.
        members = order_members(await _guild_members(ctx.guild), order)
        entries = [
            f"`{i}.` {m.mention} (`{m.id}`){' 🤖' if m.bot else ''} · joined "
            + (format_dt(m.joined_at, "R") if m.joined_at else "unknown")
            for i, m in enumerate(members, 1)
        ]
        pages = [
            Embed(
                title=f"Members in {ctx.guild} [{len(members)}]",
                description="\n".join(entries[i : i + 10]),
                color=COLORS.NEUTRAL,
            )
            for i in range(0, len(entries), 10)
        ]
        return await Paginator(ctx, entries=pages, per_page=1, counter=False).start()

    @list.command(name="roles", description="View the server roles.")
    async def list_role(self, ctx: Context):
        roles = reversed(ctx.guild.roles[1:])
        if not roles:
            return await ctx.warn(
                await ctx.tr("cogs.misc.listroles.no_roles", guild=f"**{ctx.guild}**")
            )

        entries = [f"`{i}.` {role.mention} (`{role.id}`)" for i, role in enumerate(roles, 1)]
        pages = []
        for i in range(0, len(entries), 10):
            embed = Embed(
                title=await ctx.tr("cogs.misc.listroles.title", guild=ctx.guild),
                description="\n".join(entries[i : i + 10]),
                color=COLORS.NEUTRAL,
            )
            pages.append(embed)

        paginator = Paginator(ctx, entries=pages, per_page=1, counter=False)
        return await paginator.start()

    @list.command(name="inrole", brief="@role", description="View members which have a role.")
    async def inrole(self, ctx: Context, *, role: discord.Role):
        members = list(role.members)
        exact = None
        with suppress(Exception):
            counts = await ctx.guild.role_member_counts()
            exact = next(
                (total for key, total in counts.items() if getattr(key, "id", None) == role.id),
                None,
            )
        if ctx.bot.intents.members and (exact is None or len(members) < exact):
            members = [member for member in await _guild_members(ctx.guild) if role in member.roles]
        if not members:
            return await ctx.warn(await ctx.tr("cogs.misc.inrole.no_members", role=role.mention))
        title = await ctx.tr("cogs.misc.inrole.title", role=role)
        if exact is not None:
            title = f"{title} ({len(members):,}/{exact:,})"
        entries = [
            f"`{i}.` {member.mention} (`{member.id}`)" for i, member in enumerate(members, 1)
        ]
        pages = []
        for i in range(0, len(entries), 10):
            embed = Embed(
                title=title, description="\n".join(entries[i : i + 10]), color=COLORS.NEUTRAL
            )
            pages.append(embed)

        paginator = Paginator(ctx, entries=pages, per_page=10, counter=False)
        return await paginator.start()

    @list.group(
        name="boosters",
        brief="boosters",
        invoke_without_command=True,
        description="View server boosters.",
    )
    async def list_boosters(
        self,
        ctx: Context,
    ):
        members = [
            member for member in await _guild_members(ctx.guild) if member.premium_since is not None
        ]
        if not members:
            return await ctx.warn(await ctx.tr("cogs.misc.listboosters.none"))
        entries = [
            f"`{i}.` {member.mention} - boosted {format_dt(member.premium_since or utcnow(), 'R')}"
            for i, member in enumerate(
                sorted(
                    members,
                    key=lambda member: member.premium_since or utcnow(),
                    reverse=True,
                ),
                start=1,
            )
        ]
        pages = []
        for i in range(0, len(entries), 10):
            embed = Embed(
                title=f"Boosters", description="\n".join(entries[i : i + 10]), color=COLORS.NEUTRAL
            )
            pages.append(embed)

        paginator = Paginator(ctx, entries=pages, per_page=10, counter=False)
        return await paginator.start()

    @list.command(description="View all bots in the server.")
    async def bots(self, ctx: Context):
        members = [member for member in await _guild_members(ctx.guild) if member.bot]
        if not members:
            return await ctx.warn(f"**{ctx.guild}** doesn't have any bots!")

        entries = [
            f"`{i}.` {member.mention} (`{member.id}`)"
            for i, member in enumerate(
                sorted(
                    members,
                    key=lambda member: member.joined_at or utcnow(),
                    reverse=True,
                ),
                start=1,
            )
        ]
        pages = []

        for i in range(0, len(entries), 10):
            embed = Embed(
                title=f"Bots in {ctx.guild}",
                description="\n".join(entries[i : i + 10]),
                color=COLORS.NEUTRAL,
            )
            pages.append(embed)
        paginator = Paginator(ctx, entries=pages, per_page=10, counter=False)
        return await paginator.start()

    @command(name="bots", aliases=["bot"], description="View all bots in the server.")
    async def bots_shortcut(self, ctx: Context):
        return await ctx.invoke(self.bots)

    @list.command(aliases=["bans"], description="View all banned members.")
    @FakePerms("ban_members")
    async def banlist(self, ctx: Context):
        bans = []
        async for ban in ctx.guild.bans():
            bans.append(ban)

        if not bans:
            return await ctx.warn("No members are currently banned!")

        entries = []
        for i, ban in enumerate(bans, 1):
            entries.append(
                f"`{i}.` [{ban.user.display_name}](https://discord.com/users/{ban.user.id}) (`{ban.user.id}`) - {ban.reason or 'No reason'}"
            )
        pages = []

        for i in range(0, len(entries), 10):
            embed = Embed(
                title=f"Banned Members [{len(bans)}]",
                description="\n".join(entries[i : i + 10]),
                color=COLORS.NEUTRAL,
            )
            pages.append(embed)

        paginator = Paginator(ctx, entries=pages, per_page=10, counter=False)
        return await paginator.start()

    @list.command(aliases=["gi"], description="View all server invites")
    @FakePerms("manage_guild")  # invite codes can be private (staff invites)
    async def guildinvites(self, ctx: Context):
        invites = await ctx.guild.invites()
        if not invites:
            return await ctx.warn("No invites are currently present!")
        entries = [
            f"`{i}.` [{invite.code}]({invite.url}) by {invite.inviter.mention if invite.inviter else '**Unknown**'} expires {format_dt(invite.expires_at, 'R') if invite.expires_at else '**Never**'}"
            for i, invite in enumerate(
                sorted(
                    invites,
                    key=lambda invite: invite.created_at or utcnow(),
                    reverse=True,
                ),
                start=1,
            )
        ]
        pages = []

        for i in range(0, len(entries), 10):
            embed = Embed(
                title=f"Invites in {ctx.guild}",
                description="\n".join(entries[i : i + 10]),
                color=COLORS.NEUTRAL,
            )
            pages.append(embed)

        paginator = Paginator(ctx, entries=pages, per_page=10, counter=False)
        return await paginator.start()

    @list.command(name="emojis", aliases=["emotes"], description="View all server emojis.")
    async def emojis(self, ctx: Context):
        emojis = ctx.guild.emojis
        if not emojis:
            return await ctx.warn(f"**{ctx.guild}** doesn't have any emojis!")
        entries = [
            f"`{i}.` {emoji} ([`{emoji.id}`]({emoji.url}))" for i, emoji in enumerate(emojis, 1)
        ]
        pages = []

        for i in range(0, len(entries), 10):
            embed = Embed(
                title=f"Emojis in {ctx.guild}",
                description="\n".join(entries[i : i + 10]),
                color=COLORS.NEUTRAL,
            )
            pages.append(embed)

        paginator = Paginator(ctx, entries=pages, per_page=10, counter=False)
        return await paginator.start()

    @list.command(name="stickers", description="View all server stickers.")
    async def stickers(self, ctx: Context):
        stickers = ctx.guild.stickers
        if not stickers:
            return await ctx.warn(f"**{ctx.guild}** doesn't have any stickers!")
        entries = [
            f"`{i}.` [{sticker.name}]({sticker.url}) (`{sticker.id}`"
            for i, sticker in enumerate(stickers, 1)
        ]
        pages = []

        for i in range(0, len(entries), 10):
            embed = Embed(
                title=f"Stickers in {ctx.guild}",
                description="\n".join(entries[i : i + 10]),
                color=COLORS.NEUTRAL,
            )
            pages.append(embed)

        paginator = Paginator(ctx, entries=pages, per_page=10, counter=False)
        return await paginator.start()

    @list.command(
        name="noroles",
        description="View members with no roles.",
    )
    async def list_noroles(
        self,
        ctx: Context,
    ) -> Message:
        members = [m for m in await _guild_members(ctx.guild) if len(m.roles) == 1]
        if not members:
            return await ctx.warn("All members have at least one role")
        entries = [f"`{i}.` {m.mention} (`{m.id}`)" for i, m in enumerate(members, 1)]
        pages = []
        for i in range(0, len(entries), 10):
            embed = Embed(
                title=f"Members with no roles [{len(members)}]",
                description="\n".join(entries[i : i + 10]),
                color=ctx.color,
            )
            pages.append(embed)
        paginator = Paginator(ctx, entries=pages, per_page=1, counter=False)
        return await paginator.start()

    @list.command(
        name="admins",
        description="View members with administrator permission.",
    )
    async def list_admins(
        self,
        ctx: Context,
    ) -> Message:
        members = [
            m
            for m in await _guild_members(ctx.guild)
            if not m.bot and m.guild_permissions.administrator
        ]
        if not members:
            return await ctx.warn("No members with administrator permission")
        entries = [f"`{i}.` {m.mention} (`{m.id}`)" for i, m in enumerate(members, 1)]
        pages = []
        for i in range(0, len(entries), 10):
            embed = Embed(
                title=f"Admins [{len(members)}]",
                description="\n".join(entries[i : i + 10]),
                color=ctx.color,
            )
            pages.append(embed)
        paginator = Paginator(ctx, entries=pages, per_page=1, counter=False)
        return await paginator.start()

    @list.command(
        name="invc",
        description="View invite counts per user.",
    )
    @FakePerms("manage_guild")
    async def list_invc(
        self,
        ctx: Context,
    ) -> Message:
        invites = await ctx.guild.invites()
        if not invites:
            return await ctx.warn("No invites in this server")
        counts: dict[int, int] = {}
        for inv in invites:
            if inv.inviter:
                counts[inv.inviter.id] = counts.get(inv.inviter.id, 0) + (inv.uses or 0)
        if not counts:
            return await ctx.warn("No invite usage data found")
        sorted_counts = sorted(counts.items(), key=lambda x: x[1], reverse=True)
        entries = [
            f"`{i}.` <@{uid}> — `{uses}` uses" for i, (uid, uses) in enumerate(sorted_counts, 1)
        ]
        pages = []
        for i in range(0, len(entries), 10):
            embed = Embed(
                title="Invite Counts",
                description="\n".join(entries[i : i + 10]),
                color=ctx.color,
            )
            pages.append(embed)
        paginator = Paginator(ctx, entries=pages, per_page=1, counter=False)
        return await paginator.start()

    @command(
        name="roleinfo",
        brief="@mods",
        aliases=["rinfo"],
        description="View information about a role.",
    )
    async def roleinfo(self, ctx: Context, role: Optional[Role] = None):

        if role is None:
            role = ctx.author.top_role

        embed = Embed(title=f"{role.name}", color=COLORS.NEUTRAL)

        embed.set_author(
            name=f"{ctx.author.display_name}",
            icon_url=f"{ctx.author.display_avatar.url}",
        )

        embed.description = f"> **Role ID :** ``{role.id}``\n> **Color :** ``{role.color}``\n"

        specific_permissions = [
            "administrator",
            "ban_members",
            "kick_members",
            "manage_guild",
            "manage_channels",
            "manage_roles",
            "manage_messages",
            "view_audit_log",
            "manage_webhooks",
            "manage_expressions",
            "mute_members",
            "deafen_members",
            "move_members",
            "manage_nicknames",
            "mention_everyone",
            "view_guild_insights",
            "moderate_members",
        ]

        granted_permissions = [
            perm for perm in specific_permissions if getattr(role.permissions, perm)
        ]

        if granted_permissions:
            embed.description += f"> **Permissions :** {', '.join(granted_permissions)}\n"
        else:
            embed.description += f"> **Permissions :** `No dangerous permissions granted.`\n"

        members_with_role = [
            member for member in await _guild_members(ctx.guild) if role in member.roles
        ]
        member_names = [member.name for member in members_with_role][:5]

        if member_names:
            embed.description += (
                f"> **{len(members_with_role)} Member(s) :** {', '.join(member_names)}\n"
            )
        else:
            embed.description += f"> **Members :** `No members in this role.`\n"

        embed.description += (
            f"> **Created On :** {format_dt(role.created_at)} ({format_dt(role.created_at, 'R')})"
        )

        if role.icon:
            embed.set_thumbnail(url=role.icon.url)

        if granted_permissions:
            embed.set_footer(text="Dangerous Permissions!")

        await ctx.send(embed=embed)

    @command(
        name="membercount", aliases=["mc"], help="Shows you the exact member count of the server."
    )
    @cooldown(rate=1, per=2, type=BucketType.user)
    async def mc(self, ctx: Context):
        guild = ctx.guild
        total = guild.member_count
        split = ""
        if ctx.bot.intents.members:
            all_members = None
            if guild.chunked:
                all_members = list(guild.members)
            else:
                with suppress(Exception):
                    all_members = await guild.chunk(cache=False)
            if all_members and (total is None or len(all_members) == total):
                humans = sum(1 for member in all_members if not member.bot)
                bots = sum(1 for member in all_members if member.bot)
                total = len(all_members)
                split = f"\nHumans: **{humans}**\nBots: **{bots}**"
        if total is None:
            total = len(guild.members)
        if not split:
            split = "\n-# Human/bot split needs the Server Members Intent"
        l = ui.LayoutView(timeout=None)
        text = f"### {guild.name} Members\nTotal Members: **{total}**{split}"
        s = ui.Section(
            text,
            accessory=ui.Thumbnail(
                media=discord.UnfurledMediaItem(
                    url=guild.icon.url if guild.icon else ctx.bot.user.avatar.url
                )
            ),
        )

        c = ui.Container(s, accent_color=COLORS.NEUTRAL)
        l.add_item(c)

        await ctx.send(view=l)

    @app_commands.command(
        name="membercount", description="Shows you the exact member count of the server"
    )
    async def membercount_slash(self, interaction: discord.Interaction):
        ctx = await Context.from_interaction(interaction)
        ctx._ephemeral = True
        await self.mc(ctx)

    # from slug misc: avatar, banner, serveravatar, memberbanner, servericon, serverbanner.
    # Alfred: avatar also shows the server avatar when there is one; banner skips slug's
    # asset cache and asks Discord directly.
    @command(name="avatar", aliases=["av", "pfp"], brief="@user", help="Get a user's avatar.")
    @cooldown(1, 3, BucketType.user)
    async def avatar(self, ctx: Context, member: Optional[discord.User] = None):
        user = member or ctx.author
        urls = [user.display_avatar.url]
        in_guild = ctx.guild.get_member(user.id)
        if in_guild and in_guild.guild_avatar:
            urls.append(in_guild.guild_avatar.url)
        await ctx.reply(view=_image_view(f"{user.name}'s avatar", *urls))

    @app_commands.command(name="avatar", description="Get a user's avatar")
    @app_commands.describe(member="The user to get the avatar for")
    async def avatar_slash(self, interaction: discord.Interaction, member: discord.User = None):
        ctx = await Context.from_interaction(interaction)
        ctx._ephemeral = True
        await self.avatar(ctx, member=member)

    @command(name="banner", brief="@user", help="Get a user's banner.")
    @cooldown(1, 3, BucketType.user)
    async def banner(self, ctx: Context, member: Optional[discord.User] = None):
        user = await ctx.bot.fetch_user((member or ctx.author).id)  # banners aren't cached
        if user.banner is None:
            return await ctx.warn(f"**{user.name}** has no banner.")
        await ctx.reply(view=_image_view(f"{user.name}'s banner", user.banner.url))

    @app_commands.command(name="banner", description="Get a user's banner")
    @app_commands.describe(member="The user to get the banner for")
    async def banner_slash(self, interaction: discord.Interaction, member: discord.User = None):
        ctx = await Context.from_interaction(interaction)
        ctx._ephemeral = True
        await self.banner(ctx, member=member)

    @command(
        name="serveravatar",
        aliases=["savatar", "spfp", "savi", "sav"],
        brief="@member",
        help="Get a member's server avatar.",
    )
    @cooldown(1, 3, BucketType.user)
    async def serveravatar(self, ctx: Context, member: Optional[discord.Member] = None):
        member = member or ctx.author
        if not member.guild_avatar:
            return await ctx.warn(f"**{member.name}** has no server avatar.")
        await ctx.reply(view=_image_view(f"{member.name}'s server avatar", member.guild_avatar.url))

    @app_commands.command(name="serveravatar", description="Get a member's server avatar")
    @app_commands.describe(member="The member to get the server avatar for")
    async def serveravatar_slash(
        self, interaction: discord.Interaction, member: discord.Member = None
    ):
        ctx = await Context.from_interaction(interaction)
        ctx._ephemeral = True
        await self.serveravatar(ctx, member=member)

    @command(
        name="memberbanner",
        aliases=["mb", "sbanner"],
        brief="@member",
        help="Get a member's server banner.",
    )
    @cooldown(1, 3, BucketType.user)
    async def memberbanner(self, ctx: Context, member: Optional[discord.Member] = None):
        member = member or ctx.author
        if not member.guild_banner:
            return await ctx.warn(f"**{member.name}** has no server banner.")
        await ctx.reply(view=_image_view(f"{member.name}'s server banner", member.guild_banner.url))

    @command(name="servericon", aliases=["sicon"], help="Get the server's icon.")
    @cooldown(1, 3, BucketType.user)
    async def servericon(self, ctx: Context):
        if not ctx.guild.icon:
            return await ctx.warn("This server has no icon.")
        await ctx.reply(view=_image_view(f"{ctx.guild.name}'s icon", ctx.guild.icon.url))

    @command(name="serverbanner", help="Get the server's banner.")
    @cooldown(1, 3, BucketType.user)
    async def serverbanner(self, ctx: Context):
        if not ctx.guild.banner:
            return await ctx.warn("This server has no banner.")
        await ctx.reply(view=_image_view(f"{ctx.guild.name}'s banner", ctx.guild.banner.url))


def _image_view(title: str, *urls: str) -> ui.LayoutView:
    """One container: a bold title over a gallery of images, each with a download link."""
    links = " · ".join(f"[Download]({url})" for url in urls)
    view = ui.LayoutView(timeout=None)
    view.add_item(
        ui.Container(
            ui.TextDisplay(f"**{title}**\n-# {links}"),
            ui.MediaGallery(*(discord.MediaGalleryItem(url) for url in urls)),
            accent_color=COLORS.NEUTRAL,
        )
    )
    return view
