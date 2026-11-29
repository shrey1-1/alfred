# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

from cogs.setup.modules._header import *

_CUSTOM_EMOJI = re.compile(r"^<a?:\w{2,32}:\d{17,20}>$")


def _parse_reactions(text: str) -> list[str]:
    out: list[str] = []
    for part in text.replace(",", " ").split():
        part = part.strip()
        if not part:
            continue
        if _CUSTOM_EMOJI.match(part) or any(ord(c) > 0x7E for c in part):
            out.append(part)
            if len(out) == 5:
                break
    return out


class AutoreactMixin(MixinMeta):
    @group(
        name="autoreact",
        aliases=["arreact", "autor", "areact"],
        description="Manage automatic reactions for the server.",
        brief="",
        invoke_without_command=True,
    )
    async def autoreact(self, ctx: Context) -> None:
        await ctx.send_help(ctx.command)

    @autoreact.command(
        name="add",
        description="Add a reaction trigger to the guild.",
        brief="hello, 👍 ❤️",
    )
    @FakePerms("manage_guild")
    async def autoreact_add(self, ctx: Context, *, args: str) -> None:
        if "," not in args:
            return await ctx.warn(await ctx.tr("config.autoreact.trigger_args_invalid"))
        trigger, reactions_str = args.split(",", 1)
        trigger = trigger.strip()
        if not trigger:
            return await ctx.warn(await ctx.tr("config.autoreact.trigger_empty"))
        reactions = _parse_reactions(reactions_str.strip())
        if not reactions:
            return await ctx.warn(await ctx.tr("config.autoreact.no_valid_reactions"))
        if await self.bot.db.fetchval(
            "SELECT 1 FROM public.autoreact WHERE guild_id = $1 AND LOWER(trigger) = LOWER($2)",
            ctx.guild.id,
            trigger,
        ):
            return await ctx.warn(await ctx.tr("config.autoreact.trigger_exists", trigger=trigger))
        from bot.slug.compat import enforce_limit

        err = await enforce_limit(
            self.bot,
            ctx,
            "autoreact",
            "SELECT COUNT(*) FROM public.autoreact WHERE guild_id = $1",
            ctx.guild.id,
        )
        if err:
            return await ctx.error(err)
        await self.bot.db.execute(
            "INSERT INTO public.autoreact (guild_id, trigger, reactions) VALUES ($1, $2, $3)",
            ctx.guild.id,
            trigger,
            reactions,
        )
        await ctx.approve(
            await ctx.tr(
                "config.autoreact.trigger_added", trigger=trigger, reactions=" ".join(reactions)
            )
        )

    @autoreact.command(
        name="remove",
        description="Remove a reaction trigger from the guild.",
        brief="hello",
    )
    @FakePerms("manage_guild")
    async def autoreact_remove(self, ctx: Context, *, trigger: str) -> None:
        result = await self.bot.db.execute(
            "DELETE FROM public.autoreact WHERE guild_id = $1 AND LOWER(trigger) = LOWER($2)",
            ctx.guild.id,
            trigger,
        )
        if result == "DELETE 0":
            return await ctx.warn(
                await ctx.tr("config.autoreact.trigger_not_found", trigger=trigger)
            )
        await ctx.approve(await ctx.tr("config.autoreact.trigger_removed", trigger=trigger))

    @autoreact.command(
        name="reset",
        description="Remove all reaction triggers in the guild.",
        brief="",
    )
    @FakePerms("manage_guild")
    async def autoreact_reset(self, ctx: Context) -> None:
        count = (
            await self.bot.db.fetchval(
                "SELECT COUNT(*) FROM public.autoreact WHERE guild_id = $1", ctx.guild.id
            )
            or 0
        )
        if not count:
            return await ctx.warn(await ctx.tr("config.autoreact.trigger_reset_empty"))
        await self.bot.db.execute("DELETE FROM public.autoreact WHERE guild_id = $1", ctx.guild.id)
        await ctx.approve(await ctx.tr("config.autoreact.trigger_reset_success", count=count))

    @autoreact.command(
        name="list",
        description="View all reaction triggers in the guild.",
        brief="",
    )
    async def autoreact_list(self, ctx: Context) -> None:
        rows = await self.bot.db.fetch(
            "SELECT trigger, reactions FROM public.autoreact WHERE guild_id = $1 ORDER BY trigger",
            ctx.guild.id,
        )
        if not rows:
            return await ctx.neutral(await ctx.tr("config.autoreact.trigger_list_empty"))
        lines = [
            f"`{i + 1}` **{row['trigger']}** → {' '.join(row['reactions'])}"
            for i, row in enumerate(rows)
        ]
        title = await ctx.tr("config.autoreact.trigger_list_title")
        embeds = []
        for chunk in discord.utils.as_chunks(lines, 10):
            embeds.append(
                discord.Embed(
                    title=title,
                    description="\n".join(chunk),
                    color=COLORS.NEUTRAL,
                )
            )
        paginator = Paginator(ctx, entries=embeds)
        await paginator.start()

    @autoreact.group(
        name="channel",
        description="Manage channel-based autoreact.",
        brief="",
        invoke_without_command=True,
    )
    @FakePerms("manage_guild")
    async def autoreact_channel(self, ctx: Context) -> None:
        await ctx.send_help(ctx.command)

    @autoreact_channel.command(
        name="add",
        description="Add a channel to autoreact.",
        brief="#general, 👍 ❤️",
    )
    @FakePerms("manage_guild")
    async def autoreact_channel_add(self, ctx: Context, *, args: str) -> None:
        if "," not in args:
            return await ctx.warn(await ctx.tr("config.autoreact.channel_args_invalid"))
        ch_str, reactions_str = args.split(",", 1)
        try:
            channel = await commands.TextChannelConverter().convert(ctx, ch_str.strip())
        except commands.BadArgument:
            return await ctx.warn(
                await ctx.tr("config.autoreact.channel_not_found", channel=ch_str.strip())
            )
        reactions = _parse_reactions(reactions_str.strip())
        if not reactions:
            return await ctx.warn(await ctx.tr("config.autoreact.no_valid_reactions"))
        await self.bot.db.execute(
            "INSERT INTO public.autoreact_channels (guild_id, channel_id, reactions) VALUES ($1, $2, $3) "
            "ON CONFLICT (guild_id, channel_id) DO UPDATE SET reactions = EXCLUDED.reactions",
            ctx.guild.id,
            channel.id,
            reactions,
        )
        await ctx.approve(
            await ctx.tr(
                "config.autoreact.channel_added",
                channel=channel.mention,
                reactions=" ".join(reactions),
            )
        )

    @autoreact_channel.command(
        name="remove",
        description="Remove a channel from autoreact.",
        brief="#general",
    )
    @FakePerms("manage_guild")
    async def autoreact_channel_remove(self, ctx: Context, *, channel: discord.TextChannel) -> None:
        result = await self.bot.db.execute(
            "DELETE FROM public.autoreact_channels WHERE guild_id = $1 AND channel_id = $2",
            ctx.guild.id,
            channel.id,
        )
        if result == "DELETE 0":
            return await ctx.warn(
                await ctx.tr("config.autoreact.channel_not_in_list", channel=channel.mention)
            )
        await ctx.approve(await ctx.tr("config.autoreact.channel_removed", channel=channel.mention))

    @autoreact_channel.command(
        name="reset",
        description="Reset all autoreact channels in guild.",
        brief="",
    )
    @FakePerms("manage_guild")
    async def autoreact_channel_reset(self, ctx: Context) -> None:
        count = (
            await self.bot.db.fetchval(
                "SELECT COUNT(*) FROM public.autoreact_channels WHERE guild_id = $1", ctx.guild.id
            )
            or 0
        )
        if not count:
            return await ctx.warn(await ctx.tr("config.autoreact.channel_reset_empty"))
        await self.bot.db.execute(
            "DELETE FROM public.autoreact_channels WHERE guild_id = $1", ctx.guild.id
        )
        await ctx.approve(await ctx.tr("config.autoreact.channel_reset_success", count=count))

    @autoreact_channel.command(
        name="list",
        description="View all channels in autoreact.",
        brief="",
    )
    async def autoreact_channel_list(self, ctx: Context) -> None:
        rows = await self.bot.db.fetch(
            "SELECT channel_id, reactions FROM public.autoreact_channels WHERE guild_id = $1",
            ctx.guild.id,
        )
        if not rows:
            return await ctx.neutral(await ctx.tr("config.autoreact.channel_list_empty"))
        lines = [
            f"`{i + 1}` <#{row['channel_id']}> → {' '.join(row['reactions'])}"
            for i, row in enumerate(rows)
        ]
        title = await ctx.tr("config.autoreact.channel_list_title")
        embeds = []
        for chunk in discord.utils.as_chunks(lines, 10):
            embeds.append(
                discord.Embed(
                    title=title,
                    description="\n".join(chunk),
                    color=COLORS.NEUTRAL,
                )
            )
        paginator = Paginator(ctx, entries=embeds)
        await paginator.start()

    @autoreact.group(
        name="role",
        description="Manage role-based autoreact.",
        brief="",
        invoke_without_command=True,
    )
    @FakePerms("manage_guild")
    async def autoreact_role(self, ctx: Context) -> None:
        await ctx.send_help(ctx.command)

    @autoreact_role.command(
        name="add",
        description="Add a role to role-based autoreact.",
        brief="@Members, 👍 ❤️",
    )
    @FakePerms("manage_guild")
    async def autoreact_role_add(self, ctx: Context, *, args: str) -> None:
        if "," not in args:
            return await ctx.warn(await ctx.tr("config.autoreact.role_args_invalid"))
        role_str, reactions_str = args.split(",", 1)
        try:
            role = await commands.RoleConverter().convert(ctx, role_str.strip())
        except commands.BadArgument:
            return await ctx.warn(
                await ctx.tr("config.autoreact.role_not_found", role=role_str.strip())
            )
        if role.is_default():
            return await ctx.warn(await ctx.tr("config.autoreact.role_everyone"))
        reactions = _parse_reactions(reactions_str.strip())
        if not reactions:
            return await ctx.warn(await ctx.tr("config.autoreact.no_valid_reactions"))
        await self.bot.db.execute(
            "INSERT INTO public.autoreact_roles (guild_id, role_id, reactions) VALUES ($1, $2, $3) "
            "ON CONFLICT (guild_id, role_id) DO UPDATE SET reactions = EXCLUDED.reactions",
            ctx.guild.id,
            role.id,
            reactions,
        )
        await ctx.approve(
            await ctx.tr(
                "config.autoreact.role_added", role=role.mention, reactions=" ".join(reactions)
            )
        )

    @autoreact_role.command(
        name="remove",
        description="Remove a role from role-based autoreact.",
        brief="@Members",
    )
    @FakePerms("manage_guild")
    async def autoreact_role_remove(self, ctx: Context, *, role: discord.Role) -> None:
        result = await self.bot.db.execute(
            "DELETE FROM public.autoreact_roles WHERE guild_id = $1 AND role_id = $2",
            ctx.guild.id,
            role.id,
        )
        if result == "DELETE 0":
            return await ctx.warn(
                await ctx.tr("config.autoreact.role_not_in_list", role=role.mention)
            )
        await ctx.approve(await ctx.tr("config.autoreact.role_removed", role=role.mention))

    @autoreact_role.command(
        name="reset",
        description="Reset all role autoreacts in guild.",
        brief="",
    )
    @FakePerms("manage_guild")
    async def autoreact_role_reset(self, ctx: Context) -> None:
        count = (
            await self.bot.db.fetchval(
                "SELECT COUNT(*) FROM public.autoreact_roles WHERE guild_id = $1", ctx.guild.id
            )
            or 0
        )
        if not count:
            return await ctx.warn(await ctx.tr("config.autoreact.role_reset_empty"))
        await self.bot.db.execute(
            "DELETE FROM public.autoreact_roles WHERE guild_id = $1", ctx.guild.id
        )
        await ctx.approve(await ctx.tr("config.autoreact.role_reset_success", count=count))

    @autoreact_role.command(
        name="list",
        description="View all roles in role autoreact.",
        brief="",
    )
    async def autoreact_role_list(self, ctx: Context) -> None:
        rows = await self.bot.db.fetch(
            "SELECT role_id, reactions FROM public.autoreact_roles WHERE guild_id = $1",
            ctx.guild.id,
        )
        if not rows:
            return await ctx.neutral(await ctx.tr("config.autoreact.role_list_empty"))
        lines = [
            f"`{i + 1}` <@&{row['role_id']}> → {' '.join(row['reactions'])}"
            for i, row in enumerate(rows)
        ]
        title = await ctx.tr("config.autoreact.role_list_title")
        embeds = []
        for chunk in discord.utils.as_chunks(lines, 10):
            embeds.append(
                discord.Embed(
                    title=title,
                    description="\n".join(chunk),
                    color=COLORS.NEUTRAL,
                )
            )
        paginator = Paginator(ctx, entries=embeds)
        await paginator.start()

    @autoreact.group(
        name="user",
        description="Manage user-based autoreact.",
        brief="",
        invoke_without_command=True,
    )
    @FakePerms("manage_guild")
    async def autoreact_user(self, ctx: Context) -> None:
        await ctx.send_help(ctx.command)

    @autoreact_user.command(
        name="add",
        description="Add a user to user-based autoreact.",
        brief="@wanderer, 👍 ❤️",
    )
    @FakePerms("manage_guild")
    async def autoreact_user_add(self, ctx: Context, *, args: str) -> None:
        if "," not in args:
            return await ctx.warn(await ctx.tr("config.autoreact.user_args_invalid"))
        user_str, reactions_str = args.split(",", 1)
        try:
            member = await commands.MemberConverter().convert(ctx, user_str.strip())
        except commands.BadArgument:
            return await ctx.warn(
                await ctx.tr("config.autoreact.user_not_found", user=user_str.strip())
            )
        reactions = _parse_reactions(reactions_str.strip())
        if not reactions:
            return await ctx.warn(await ctx.tr("config.autoreact.no_valid_reactions"))
        await self.bot.db.execute(
            "INSERT INTO public.autoreact_users (guild_id, user_id, reactions) VALUES ($1, $2, $3) "
            "ON CONFLICT (guild_id, user_id) DO UPDATE SET reactions = EXCLUDED.reactions",
            ctx.guild.id,
            member.id,
            reactions,
        )
        await ctx.approve(
            await ctx.tr(
                "config.autoreact.user_added", user=member.mention, reactions=" ".join(reactions)
            )
        )

    @autoreact_user.command(
        name="remove",
        description="Remove a user from user-based autoreact.",
        brief="@wanderer",
    )
    @FakePerms("manage_guild")
    async def autoreact_user_remove(self, ctx: Context, *, member: discord.Member) -> None:
        result = await self.bot.db.execute(
            "DELETE FROM public.autoreact_users WHERE guild_id = $1 AND user_id = $2",
            ctx.guild.id,
            member.id,
        )
        if result == "DELETE 0":
            return await ctx.warn(
                await ctx.tr("config.autoreact.user_not_in_list", user=member.mention)
            )
        await ctx.approve(await ctx.tr("config.autoreact.user_removed", user=member.mention))

    @autoreact_user.command(
        name="reset",
        description="Reset all user autoreacts in guild.",
        brief="",
    )
    @FakePerms("manage_guild")
    async def autoreact_user_reset(self, ctx: Context) -> None:
        count = (
            await self.bot.db.fetchval(
                "SELECT COUNT(*) FROM public.autoreact_users WHERE guild_id = $1", ctx.guild.id
            )
            or 0
        )
        if not count:
            return await ctx.warn(await ctx.tr("config.autoreact.user_reset_empty"))
        await self.bot.db.execute(
            "DELETE FROM public.autoreact_users WHERE guild_id = $1", ctx.guild.id
        )
        await ctx.approve(await ctx.tr("config.autoreact.user_reset_success", count=count))

    @autoreact_user.command(
        name="list",
        description="View all users in user autoreact.",
        brief="",
    )
    async def autoreact_user_list(self, ctx: Context) -> None:
        rows = await self.bot.db.fetch(
            "SELECT user_id, reactions FROM public.autoreact_users WHERE guild_id = $1",
            ctx.guild.id,
        )
        if not rows:
            return await ctx.neutral(await ctx.tr("config.autoreact.user_list_empty"))
        lines = [
            f"`{i + 1}` <@{row['user_id']}> → {' '.join(row['reactions'])}"
            for i, row in enumerate(rows)
        ]
        title = await ctx.tr("config.autoreact.user_list_title")
        embeds = []
        for chunk in discord.utils.as_chunks(lines, 10):
            embeds.append(
                discord.Embed(
                    title=title,
                    description="\n".join(chunk),
                    color=COLORS.NEUTRAL,
                )
            )
        paginator = Paginator(ctx, entries=embeds)
        await paginator.start()
