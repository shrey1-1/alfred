# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

from cogs.security.guardian import invalidate_guild
from cogs.security.modules._base import BaseSecurityMixin
from cogs.security.modules._base.main import (
    MissingAntiNukePermission,
    antinuke_admin,
    antinuke_owner,
)
from cogs.security.modules._header import *  # noqa: F401,F403
from cogs.security.modules.antinuke.views import PanicModeView

_DEFAULT_MODULE_THRESHOLDS: dict[str, int] = {
    "ban": 2,
    "kick": 2,
    "botadd": 1,
    "channelcreate": 1,
    "channeldelete": 2,
    "rolecreate": 1,
    "roledelete": 2,
    "editrole": 1,
    "giverole": 1,
    "mute": 2,
    "webhook": 1,
    "vanity": 1,
    "emoji_add": 1,
    "emoji_remove": 2,
    "emoji_update": 2,
}

_MODULE_LABELS: dict[str, str] = {
    "ban": "Mass Ban",
    "kick": "Mass Kick",
    "botadd": "Bot Add",
    "channelcreate": "Channel Create",
    "channeldelete": "Channel Delete",
    "rolecreate": "Role Create",
    "roledelete": "Role Delete",
    "editrole": "Edit Role",
    "giverole": "Give Role",
    "mute": "Mass Mute",
    "webhook": "Webhook Create",
    "vanity": "Vanity",
    "emoji_add": "Emoji Add",
    "emoji_remove": "Emoji Remove",
    "emoji_update": "Emoji Update",
}


class AntinukeMixin(BaseSecurityMixin):
    @group(
        name="antinuke",
        aliases=[
            "an",
        ],
        description="View the antinuke configuration for this server.",
        brief="",
        invoke_without_command=True,
    )
    async def antinuke(
        self,
        ctx: Context,
    ) -> None:
        cfg = await self.bot.db.fetchrow(
            "SELECT * FROM antinuke.config WHERE guild_id = $1",
            ctx.guild.id,
        )
        if not cfg:
            return await ctx.neutral(await ctx.tr("cogs.security.antinuke.not_configured"))

        rows = await self.bot.db.fetch(
            "SELECT module, enabled, threshold, punishment FROM antinuke.modules "
            "WHERE guild_id = $1 ORDER BY module",
            ctx.guild.id,
        )
        mod_map = {r["module"]: r for r in rows}

        admin_count = (
            await self.bot.db.fetchval(
                "SELECT COUNT(*) FROM antinuke.admins WHERE guild_id = $1",
                ctx.guild.id,
            )
            or 0
        )
        wl_count = (
            await self.bot.db.fetchval(
                "SELECT COUNT(*) FROM antinuke.whitelist WHERE guild_id = $1",
                ctx.guild.id,
            )
            or 0
        )
        staff_count = (
            await self.bot.db.fetchval(
                "SELECT COUNT(*) FROM antinuke.staff_roles WHERE guild_id = $1",
                ctx.guild.id,
            )
            or 0
        )
        enabled_mods = sum(1 for r in rows if r["enabled"])

        mod_lines = []
        for key, label in _MODULE_LABELS.items():
            r = mod_map.get(key)
            tick = f"{EMOJIS.CONTEXT.APPROVE}" if r and r["enabled"] else f"{EMOJIS.CONTEXT.DENY}"
            mod_lines.append(f"**{label}:** {tick}")

        log_ch = f"<#{cfg['log_channel']}>" if cfg["log_channel"] else "not set"
        gen_lines = [
            f"**Admins:** {admin_count}",
            f"**Whitelisted:** {wl_count}",
            f"**Staff Roles:** {staff_count}",
            f"**Modules on:** {enabled_mods}/{len(_MODULE_LABELS)}",
            f"**Duration:** {cfg['duration']}m",
            f"**Punishment:** {cfg['punishment']}",
            f"**Logs:** {log_ch}",
        ]

        status = "**enabled**" if cfg["enabled"] else "**disabled**"
        embed = Embed(
            description=await ctx.tr("cogs.security.antinuke.status_description", status=status),
            color=COLORS.NEUTRAL,
        )
        embed.set_author(
            name=ctx.guild.name,
            icon_url=ctx.guild.icon.url if ctx.guild.icon else None,
        )
        embed.add_field(
            name=await ctx.tr("cogs.security.antinuke.modules_field"),
            value="\n".join(mod_lines),
            inline=True,
        )
        embed.add_field(
            name=await ctx.tr("cogs.security.antinuke.general_field"),
            value="\n".join(gen_lines),
            inline=True,
        )
        await ctx.send(embed=embed)

    @antinuke.command(
        name="list",
        description="View all modules and whitelisted entries.",
        brief="",
    )
    @antinuke_admin()
    async def antinuke_list(
        self,
        ctx: Context,
    ) -> None:
        rows = await self.bot.db.fetch(
            "SELECT module, enabled, threshold, punishment FROM antinuke.modules "
            "WHERE guild_id = $1 ORDER BY module",
            ctx.guild.id,
        )
        wl_rows = await self.bot.db.fetch(
            "SELECT target_id, type FROM antinuke.whitelist WHERE guild_id = $1",
            ctx.guild.id,
        )

        lines: list[str] = []
        for r in rows:
            label = _MODULE_LABELS.get(r["module"], r["module"])
            do = r["punishment"] or "global"
            thr = str(r["threshold"]) if r["threshold"] else "N/A"
            state = "on" if r["enabled"] else "off"
            lines.append(f"**{label}** (do: {do}, threshold: {thr}, cmd: {state})")

        for r in wl_rows:
            mention = f"<@&{r['target_id']}>" if r["type"] == "role" else f"<@{r['target_id']}>"
            tag = "[ROLE]" if r["type"] == "role" else "[MEMBER]"
            lines.append(f"{mention} whitelisted ({r['target_id']}) {tag}")

        if not lines:
            return await ctx.neutral(await ctx.tr("cogs.security.antinuke.no_entries"))

        pages = []
        chunk = 10
        total = len(lines)
        list_title = await ctx.tr("cogs.security.antinuke.list_title")
        for i in range(0, total, chunk):
            desc = "\n".join(f"`{i + j + 1}` {line}" for j, line in enumerate(lines[i : i + chunk]))
            embed = Embed(
                title=list_title,
                description=desc,
                color=COLORS.NEUTRAL,
            )
            embed.set_author(
                name=ctx.author.display_name,
                icon_url=ctx.author.display_avatar.url,
            )
            embed.set_footer(text=f"Page {i // chunk + 1}/{-(-total // chunk)} ({total} entries)")
            pages.append(embed)

        paginator = Paginator(ctx, entries=pages, per_page=1, counter=False)
        await paginator.start()

    @antinuke.command(
        name="setup",
        description="Enable the antinuke system on your server.",
        brief="",
    )
    @antinuke_owner()
    async def antinuke_setup(
        self,
        ctx: Context,
    ) -> None:
        await self.bot.db.execute(
            """
            INSERT INTO antinuke.config (guild_id, enabled, owner_id)
            VALUES ($1, TRUE, $2)
            ON CONFLICT (guild_id) DO UPDATE
                SET enabled  = TRUE,
                    owner_id = COALESCE(antinuke.config.owner_id, $2)
            """,
            ctx.guild.id,
            ctx.author.id,
        )
        invalidate_guild(ctx.guild.id)
        await self.guardian.an_cache.invalidate(ctx.guild.id)
        await ctx.approve(await ctx.tr("cogs.security.antinuke.enabled"))

    @antinuke.command(
        name="wizard",
        aliases=["quickstart"],
        description="Enable all antinuke protections with default settings.",
        brief="",
    )
    @antinuke_owner()
    async def antinuke_wizard(
        self,
        ctx: Context,
    ) -> None:
        """Enable every antinuke module with sensible defaults."""
        await self.bot.db.execute(
            """
            INSERT INTO antinuke.config (guild_id, enabled, owner_id, punishment, duration)
            VALUES ($1, TRUE, $2, 'ban', 5)
            ON CONFLICT (guild_id) DO UPDATE
                SET enabled  = TRUE,
                    owner_id = COALESCE(antinuke.config.owner_id, $2),
                    punishment = COALESCE(antinuke.config.punishment, 'ban'),
                    duration   = COALESCE(antinuke.config.duration, 5)
            """,
            ctx.guild.id,
            ctx.author.id,
        )

        for module, threshold in _DEFAULT_MODULE_THRESHOLDS.items():
            await self._upsert_module(ctx.guild.id, module, enabled=True, threshold=threshold)

        invalidate_guild(ctx.guild.id)
        await self.guardian.an_cache.invalidate(ctx.guild.id)
        await ctx.approve(await ctx.tr("cogs.security.antinuke.wizard_complete"))

    @antinuke.group(
        name="owner",
        description="Manage the extra owner of the server who can bypass all security and dashboard checks.",
        brief="",
        invoke_without_command=True,
    )
    async def antinuke_owner_group(
        self,
        ctx: Context,
    ) -> None:
        await ctx.send_help(ctx.command)

    @antinuke_owner_group.command(
        name="set",
        aliases=["add"],
        description="Set the extra owner of the server.",
        brief="@wanderer",
    )
    async def antinuke_owner_set(
        self,
        ctx: Context,
        member: Member,
    ) -> None:
        if ctx.author.id != ctx.guild.owner_id:
            return await ctx.warn(await ctx.tr("cogs.security.antinuke.owner_only"))

        await self.bot.db.execute(
            """
            INSERT INTO antinuke.config (guild_id, enabled, owner_id)
            VALUES ($1, FALSE, $2)
            ON CONFLICT (guild_id) DO UPDATE
                SET owner_id = $2
            """,
            ctx.guild.id,
            member.id,
        )
        invalidate_guild(ctx.guild.id)
        await self.guardian.an_cache.invalidate(ctx.guild.id)
        await ctx.approve(
            await ctx.tr("cogs.security.antinuke.extra_owner_set", member=member.mention)
        )

    @antinuke_owner_group.command(
        name="remove",
        aliases=["clear", "delete"],
        description="Remove/clear the extra owner of the server.",
        brief="@wanderer",
    )
    async def antinuke_owner_remove(
        self,
        ctx: Context,
        member: Member,
    ) -> None:
        if ctx.author.id != ctx.guild.owner_id:
            return await ctx.warn(await ctx.tr("cogs.security.antinuke.owner_only"))

        extra_owner_id = await self.bot.db.fetchval(
            "SELECT owner_id FROM antinuke.config WHERE guild_id = $1",
            ctx.guild.id,
        )

        if not extra_owner_id or extra_owner_id != member.id:
            return await ctx.warn(
                await ctx.tr("cogs.security.antinuke.not_extra_owner", member=member.mention)
            )

        await self.bot.db.execute(
            "UPDATE antinuke.config SET owner_id = NULL WHERE guild_id = $1",
            ctx.guild.id,
        )
        invalidate_guild(ctx.guild.id)
        await self.guardian.an_cache.invalidate(ctx.guild.id)
        await ctx.approve(
            await ctx.tr("cogs.security.antinuke.extra_owner_removed", member=member.mention)
        )

    @antinuke_owner_group.command(
        name="reset",
        description="Reset the antinuke owner config (clears the extra owner).",
        brief="",
    )
    async def antinuke_owner_reset(
        self,
        ctx: Context,
    ) -> None:
        if ctx.author.id != ctx.guild.owner_id:
            return await ctx.warn(await ctx.tr("cogs.security.antinuke.owner_only"))

        await self.bot.db.execute(
            "UPDATE antinuke.config SET owner_id = NULL WHERE guild_id = $1",
            ctx.guild.id,
        )
        invalidate_guild(ctx.guild.id)
        await self.guardian.an_cache.invalidate(ctx.guild.id)
        await ctx.approve(await ctx.tr("cogs.security.antinuke.owner_reset"))

    @antinuke_owner_group.command(
        name="list",
        aliases=["show"],
        description="List the server owner and extra owner details.",
        brief="",
    )
    async def antinuke_owner_list(
        self,
        ctx: Context,
    ) -> None:
        extra_owner_id = await self.bot.db.fetchval(
            "SELECT owner_id FROM antinuke.config WHERE guild_id = $1",
            ctx.guild.id,
        )

        lines = [
            f"**Server Owner:** <@{ctx.guild.owner_id}> (`{ctx.guild.owner_id}`)",
            f"**Extra Owner:** "
            + (
                f"<@{extra_owner_id}> (`{extra_owner_id}`)"
                if extra_owner_id
                else "*none configured*"
            ),
        ]

        embed = Embed(
            title=await ctx.tr("cogs.security.antinuke.owner_config_title"),
            description="\n".join(lines),
            color=COLORS.NEUTRAL,
        )
        embed.set_author(
            name=ctx.author.display_name,
            icon_url=ctx.author.display_avatar.url,
        )

        paginator = Paginator(ctx, entries=[embed], per_page=1, counter=False)
        await paginator.start()

    @antinuke.command(
        name="enable",
        description="Enable the antinuke system.",
        brief="",
    )
    @antinuke_admin()
    async def antinuke_enable(
        self,
        ctx: Context,
    ) -> None:
        await self.bot.db.execute(
            """
            INSERT INTO antinuke.config (guild_id, enabled, owner_id, punishment, duration)
            VALUES ($1, TRUE, $2, 'ban', 5)
            ON CONFLICT (guild_id) DO UPDATE
                SET enabled  = TRUE,
                    owner_id = COALESCE(antinuke.config.owner_id, $2),
                    punishment = COALESCE(antinuke.config.punishment, 'ban'),
                    duration   = COALESCE(antinuke.config.duration, 5)
            """,
            ctx.guild.id,
            ctx.author.id,
        )

        for module, threshold in _DEFAULT_MODULE_THRESHOLDS.items():
            await self._upsert_module(ctx.guild.id, module, enabled=True, threshold=threshold)

        invalidate_guild(ctx.guild.id)
        await self.guardian.an_cache.invalidate(ctx.guild.id)
        await ctx.approve(await ctx.tr("cogs.security.antinuke.enable_message"))

    @antinuke.command(
        name="disable",
        description="Disable the antinuke system.",
        brief="",
    )
    @antinuke_admin()
    async def antinuke_disable(
        self,
        ctx: Context,
    ) -> None:
        if not await self._ensure_config(ctx):
            return
        await self.bot.db.execute(
            "UPDATE antinuke.config SET enabled = FALSE WHERE guild_id = $1",
            ctx.guild.id,
        )
        invalidate_guild(ctx.guild.id)
        await ctx.approve(await ctx.tr("cogs.security.antinuke.disable_message"))

    @antinuke.command(
        name="reset",
        description="Completely remove antinuke from this server.",
        brief="",
    )
    @antinuke_owner()
    async def antinuke_reset(
        self,
        ctx: Context,
    ) -> None:
        await self.bot.db.execute(
            "DELETE FROM antinuke.config WHERE guild_id = $1",
            ctx.guild.id,
        )
        invalidate_guild(ctx.guild.id)
        await self.guardian.an_cache.invalidate(ctx.guild.id)
        await ctx.approve(await ctx.tr("cogs.security.antinuke.removed"))

    @antinuke.command(
        name="config",
        description="View the antinuke configuration.",
        brief="",
    )
    @antinuke_admin()
    async def antinuke_config(
        self,
        ctx: Context,
    ) -> None:
        await ctx.invoke(self.antinuke)

    @antinuke.command(
        name="duration",
        description="Set the threshold window in minutes.",
        brief="5",
    )
    @antinuke_admin()
    async def antinuke_duration(
        self,
        ctx: Context,
        minutes: Range[int, 1, 10],
    ) -> None:
        if not await self._ensure_config(ctx):
            return
        await self.bot.db.execute(
            "UPDATE antinuke.config SET duration = $1 WHERE guild_id = $2",
            minutes,
            ctx.guild.id,
        )
        invalidate_guild(ctx.guild.id)
        await ctx.approve(await ctx.tr("cogs.security.antinuke.duration_set", minutes=minutes))

    @antinuke.command(
        name="logs",
        description="Set the antinuke log channel.",
        brief="#logs",
    )
    @antinuke_admin()
    async def antinuke_logs(
        self,
        ctx: Context,
        channel: Optional[TextChannel] = None,
    ) -> None:
        if not await self._ensure_config(ctx):
            return
        channel = channel or ctx.channel
        await self.bot.db.execute(
            "UPDATE antinuke.config SET log_channel = $1 WHERE guild_id = $2",
            channel.id,
            ctx.guild.id,
        )
        invalidate_guild(ctx.guild.id)
        await ctx.approve(
            await ctx.tr("cogs.security.antinuke.log_channel_set", channel=channel.mention)
        )

    @antinuke.group(
        name="punishment",
        aliases=[
            "punish",
        ],
        description="View the global antinuke punishment.",
        brief="",
        invoke_without_command=True,
    )
    @antinuke_admin()
    async def antinuke_punishment(
        self,
        ctx: Context,
    ) -> None:
        if not await self._ensure_config(ctx):
            return
        p = await self.bot.db.fetchval(
            "SELECT punishment FROM antinuke.config WHERE guild_id = $1",
            ctx.guild.id,
        )
        await ctx.neutral(
            await ctx.tr("cogs.security.antinuke.punishment_view", punishment=p or "ban")
        )

    @antinuke_punishment.command(
        name="set",
        description="Set the global antinuke punishment.",
        brief="ban",
    )
    @antinuke_admin()
    async def antinuke_punishment_set(
        self,
        ctx: Context,
        punishment: Literal["ban", "kick", "strip", "softban"],
    ) -> None:
        if not await self._ensure_config(ctx):
            return
        await self.bot.db.execute(
            "UPDATE antinuke.config SET punishment = $1 WHERE guild_id = $2",
            punishment,
            ctx.guild.id,
        )
        invalidate_guild(ctx.guild.id)
        await ctx.approve(
            await ctx.tr("cogs.security.antinuke.punishment_set", punishment=punishment)
        )

    @antinuke.command(
        name="restore",
        description="Restore roles to a previously punished member.",
        brief="@wanderer",
    )
    @antinuke_admin()
    async def antinuke_restore(
        self,
        ctx: Context,
        member: Member,
    ) -> None:
        roles = await self.guardian.an_cache.get_punished_roles(ctx.guild.id, member.id)
        if not roles:
            db_row = await self.bot.db.fetchrow(
                "SELECT roles FROM antinuke.punished WHERE guild_id = $1 AND user_id = $2",
                ctx.guild.id,
                member.id,
            )
            if db_row:
                roles = list(db_row["roles"])

        if not roles:
            return await ctx.warn(
                await ctx.tr("cogs.security.antinuke.no_snapshot", member=member.mention)
            )

        to_restore = [
            r
            for rid in roles
            if (r := ctx.guild.get_role(rid))
            and r < ctx.guild.me.top_role
            and not r.permissions.administrator
        ]
        if to_restore:
            with suppress(HTTPException):
                await member.add_roles(*to_restore, reason=f"antinuke restore by {ctx.author}")

        await self.guardian.an_cache.clear_punished(ctx.guild.id, member.id)
        await self.bot.db.execute(
            "DELETE FROM antinuke.punished WHERE guild_id = $1 AND user_id = $2",
            ctx.guild.id,
            member.id,
        )
        await ctx.approve(
            await ctx.tr(
                "cogs.security.antinuke.restore_success",
                count=len(to_restore),
                member=member.mention,
            )
        )

    @antinuke.group(
        name="admin",
        description="Manage members that can edit antinuke settings.",
        brief="",
        invoke_without_command=True,
    )
    @antinuke_owner()
    async def antinuke_admin_group(
        self,
        ctx: Context,
    ) -> None:
        await ctx.invoke(self.antinuke_admin_list)

    @antinuke_admin_group.command(
        name="add",
        description="Give a user antinuke admin permissions.",
        brief="@wanderer",
    )
    @antinuke_owner()
    async def antinuke_admin_add(
        self,
        ctx: Context,
        member: Member,
    ) -> None:
        if not await self._ensure_config(ctx):
            return
        try:
            await self.bot.db.execute(
                "INSERT INTO antinuke.admins (guild_id, user_id) VALUES ($1, $2)",
                ctx.guild.id,
                member.id,
            )
        except UniqueViolationError:
            return await ctx.warn(
                await ctx.tr("cogs.security.antinuke.already_admin", member=member.mention)
            )
        await self.guardian.an_cache.add_admin(ctx.guild.id, member.id)
        await ctx.approve(await ctx.tr("cogs.security.antinuke.admin_added", member=member.mention))

    @antinuke_admin_group.command(
        name="remove",
        description="Remove antinuke admin permissions from a user.",
        brief="@wanderer",
    )
    @antinuke_owner()
    async def antinuke_admin_remove(
        self,
        ctx: Context,
        member: Member,
    ) -> None:
        deleted = await self.bot.db.execute(
            "DELETE FROM antinuke.admins WHERE guild_id = $1 AND user_id = $2",
            ctx.guild.id,
            member.id,
        )
        if deleted.endswith(" 0"):
            return await ctx.warn(
                await ctx.tr("cogs.security.antinuke.not_admin", member=member.mention)
            )
        await self.guardian.an_cache.remove_admin(ctx.guild.id, member.id)
        await ctx.approve(
            await ctx.tr("cogs.security.antinuke.admin_removed", member=member.mention)
        )

    @antinuke_admin_group.command(
        name="list",
        description="View all antinuke admins.",
        brief="",
    )
    @antinuke_admin()
    async def antinuke_admin_list(
        self,
        ctx: Context,
    ) -> None:
        rows = await self.bot.db.fetch(
            "SELECT user_id FROM antinuke.admins WHERE guild_id = $1",
            ctx.guild.id,
        )
        if not rows:
            return await ctx.neutral(await ctx.tr("cogs.security.antinuke.no_admins"))
        lines = [f"`{i + 1}` <@{r['user_id']}>" for i, r in enumerate(rows)]
        pages = []
        admins_title = await ctx.tr("cogs.security.antinuke.admins_title")
        for i in range(0, len(lines), 10):
            embed = Embed(
                title=admins_title,
                description="\n".join(lines[i : i + 10]),
                color=COLORS.NEUTRAL,
            )
            pages.append(embed)
        paginator = Paginator(ctx, entries=pages, per_page=1, counter=False)
        await paginator.start()

    @antinuke.group(
        name="staff",
        description="Manage roles that bypass antinuke checks.",
        brief="",
        invoke_without_command=True,
    )
    @antinuke_owner()
    async def antinuke_staff(
        self,
        ctx: Context,
    ) -> None:
        await ctx.invoke(self.antinuke_staff_list)

    @antinuke_staff.command(
        name="add",
        description="Mark a role as trusted staff.",
        brief="@Staff",
    )
    @antinuke_owner()
    async def antinuke_staff_add(
        self,
        ctx: Context,
        role: Role,
    ) -> None:
        if not await self._ensure_config(ctx):
            return
        try:
            await self.bot.db.execute(
                "INSERT INTO antinuke.staff_roles (guild_id, role_id) VALUES ($1, $2)",
                ctx.guild.id,
                role.id,
            )
        except UniqueViolationError:
            return await ctx.warn(
                await ctx.tr("cogs.security.antinuke.already_staff", role=role.mention)
            )
        await self.guardian.an_cache.add_staff(ctx.guild.id, role.id)
        await ctx.approve(await ctx.tr("cogs.security.antinuke.staff_added", role=role.mention))

    @antinuke_staff.command(
        name="remove",
        description="Remove a role from trusted staff.",
        brief="@Staff",
    )
    @antinuke_owner()
    async def antinuke_staff_remove(
        self,
        ctx: Context,
        role: Role,
    ) -> None:
        deleted = await self.bot.db.execute(
            "DELETE FROM antinuke.staff_roles WHERE guild_id = $1 AND role_id = $2",
            ctx.guild.id,
            role.id,
        )
        if deleted.endswith(" 0"):
            return await ctx.warn(
                await ctx.tr("cogs.security.antinuke.not_staff", role=role.mention)
            )
        await self.guardian.an_cache.remove_staff(ctx.guild.id, role.id)
        await ctx.approve(await ctx.tr("cogs.security.antinuke.staff_removed", role=role.mention))

    @antinuke_staff.command(
        name="list",
        description="View all staff roles.",
        brief="",
    )
    @antinuke_admin()
    async def antinuke_staff_list(
        self,
        ctx: Context,
    ) -> None:
        rows = await self.bot.db.fetch(
            "SELECT role_id FROM antinuke.staff_roles WHERE guild_id = $1",
            ctx.guild.id,
        )
        if not rows:
            return await ctx.neutral(await ctx.tr("cogs.security.antinuke.no_staff"))
        lines = [f"`{i + 1}` <@&{r['role_id']}>" for i, r in enumerate(rows)]
        pages = []
        staff_title = await ctx.tr("cogs.security.antinuke.staff_title")
        for i in range(0, len(lines), 10):
            embed = Embed(
                title=staff_title,
                description="\n".join(lines[i : i + 10]),
                color=COLORS.NEUTRAL,
            )
            pages.append(embed)
        paginator = Paginator(ctx, entries=pages, per_page=1, counter=False)
        await paginator.start()

    @antinuke.group(
        name="whitelist",
        description="Whitelist a user or role from antinuke.",
        brief="@wanderer",
        invoke_without_command=True,
    )
    @antinuke_admin()
    async def antinuke_whitelist(
        self,
        ctx: Context,
        target: Optional[Union[Member, Role]] = None,
    ) -> None:
        if target:
            await ctx.invoke(self.antinuke_whitelist_add, target=target)
        else:
            await ctx.invoke(self.antinuke_whitelisted)

    @antinuke_whitelist.command(
        name="add",
        description="Whitelist a user/role globally or for specific modules.",
        brief="@wanderer ban channelcreate",
    )
    @antinuke_admin()
    async def antinuke_whitelist_add(
        self,
        ctx: Context,
        target: Union[Member, Role],
        *modules: str,
    ) -> None:
        if not await self._ensure_config(ctx):
            return

        from .whitelist_ui import WhitelistView

        if not modules:
            view = WhitelistView(target, "add", self, ctx)
            embed = discord.Embed(
                description="Select which modules you want to whitelist this target for:",
                color=COLORS.NEUTRAL,
            )
            return await ctx.send(embed=embed, view=view)

        kind = "role" if isinstance(target, Role) else "user"

        _VALID_MODULES = {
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
        }

        if not modules:
            try:
                await self.bot.db.execute(
                    "INSERT INTO antinuke.whitelist (guild_id, target_id, type) VALUES ($1, $2, $3)",
                    ctx.guild.id,
                    target.id,
                    kind,
                )
            except UniqueViolationError:
                return await ctx.warn(
                    await ctx.tr(
                        "cogs.security.antinuke.already_whitelisted_global",
                        target=target.mention,
                    )
                )
            await self.guardian.an_cache.add_whitelist(ctx.guild.id, target.id)
            return await ctx.approve(
                await ctx.tr("cogs.security.antinuke.whitelisted_global", target=target.mention)
            )

        bad = [m for m in modules if m.lower() not in _VALID_MODULES]
        if bad:
            return await ctx.error(
                await ctx.tr(
                    "cogs.security.antinuke.invalid_modules",
                    modules=", ".join(bad),
                    valid_modules=", ".join(sorted(_VALID_MODULES)),
                )
            )

        inserted = []
        for mod in modules:
            mod = mod.lower()
            try:
                await self.bot.db.execute(
                    "INSERT INTO antinuke.module_whitelist (guild_id, target_id, module, type) VALUES ($1, $2, $3, $4)",
                    ctx.guild.id,
                    target.id,
                    mod,
                    kind,
                )
                await self.guardian.an_cache.add_module_whitelist(ctx.guild.id, target.id, mod)
                inserted.append(mod)
            except UniqueViolationError:
                pass

        if not inserted:
            return await ctx.warn(
                await ctx.tr(
                    "cogs.security.antinuke.already_whitelisted_module",
                    target=target.mention,
                )
            )
        mods_str = ", ".join(f"`{m}`" for m in inserted)
        await ctx.approve(
            await ctx.tr(
                "cogs.security.antinuke.whitelisted_module",
                target=target.mention,
                modules=mods_str,
            )
        )

    @antinuke_whitelist.command(
        name="show",
        description="Show all whitelisted users and roles.",
        brief="",
    )
    @antinuke_admin()
    async def antinuke_whitelist_show(
        self,
        ctx: Context,
    ) -> None:
        await ctx.invoke(self.antinuke_whitelisted)

    @antinuke.command(
        name="whitelisted",
        description="View all antinuke whitelisted members and roles.",
        brief="",
    )
    @antinuke_admin()
    async def antinuke_whitelisted(
        self,
        ctx: Context,
    ) -> None:
        global_rows = await self.bot.db.fetch(
            "SELECT target_id, type FROM antinuke.whitelist WHERE guild_id = $1",
            ctx.guild.id,
        )
        module_rows = await self.bot.db.fetch(
            "SELECT target_id, type, module FROM antinuke.module_whitelist WHERE guild_id = $1 ORDER BY target_id, module",
            ctx.guild.id,
        )

        if not global_rows and not module_rows:
            return await ctx.neutral(await ctx.tr("cogs.security.antinuke.no_whitelisted"))

        lines = []
        for r in global_rows:
            mention = f"<@&{r['target_id']}>" if r["type"] == "role" else f"<@{r['target_id']}>"
            lines.append(f"{mention} `{r['target_id']}` — **global**")

        mod_by_target: dict[int, list[str]] = {}
        mod_type: dict[int, str] = {}
        for r in module_rows:
            mod_by_target.setdefault(r["target_id"], []).append(r["module"])
            mod_type[r["target_id"]] = r["type"]
        for tid, mods in mod_by_target.items():
            mention = f"<@&{tid}>" if mod_type[tid] == "role" else f"<@{tid}>"
            lines.append(f"{mention} `{tid}` — {', '.join(f'`{m}`' for m in sorted(mods))}")

        pages = []
        total = len(lines)
        whitelist_title = await ctx.tr("cogs.security.antinuke.whitelist_title")
        for i in range(0, total, 10):
            embed = Embed(
                title=whitelist_title,
                description="\n".join(
                    f"`{i + j + 1}` {l}" for j, l in enumerate(lines[i : i + 10])
                ),
                color=COLORS.NEUTRAL,
            )
            embed.set_footer(text=f"Page {i // 10 + 1}/{-(-total // 10)} ({total} entries)")
            pages.append(embed)
        paginator = Paginator(ctx, entries=pages, per_page=1, counter=False)
        await paginator.start()

    @antinuke_whitelist.command(
        name="remove",
        description="Remove a user/role from the global or per-module whitelist.",
        brief="@wanderer ban channelcreate",
    )
    @antinuke_admin()
    async def antinuke_whitelist_remove(
        self,
        ctx: Context,
        target: Union[Member, Role],
        *modules: str,
    ) -> None:
        from .whitelist_ui import WhitelistView

        if not modules:
            view = WhitelistView(target, "remove", self, ctx)
            embed = discord.Embed(
                description="Select which modules you want to unwhitelist this target from:",
                color=COLORS.NEUTRAL,
            )
            return await ctx.send(embed=embed, view=view)

        removed = []
        for mod in modules:
            mod = mod.lower()
            d = await self.bot.db.execute(
                "DELETE FROM antinuke.module_whitelist WHERE guild_id = $1 AND target_id = $2 AND module = $3",
                ctx.guild.id,
                target.id,
                mod,
            )
            if not d.endswith(" 0"):
                await self.guardian.an_cache.remove_module_whitelist(ctx.guild.id, target.id, mod)
                removed.append(mod)

        if not removed:
            return await ctx.warn(
                await ctx.tr(
                    "cogs.security.antinuke.not_whitelisted_module",
                    target=target.mention,
                )
            )
        mods_str = ", ".join(f"`{m}`" for m in removed)
        await ctx.approve(
            await ctx.tr(
                "cogs.security.antinuke.removed_whitelist_module",
                target=target.mention,
                modules=mods_str,
            )
        )

    @antinuke.group(
        name="rolelock",
        description="Manage role locks on your server.",
        brief="",
        invoke_without_command=True,
    )
    @antinuke_admin()
    async def antinuke_rolelock(
        self,
        ctx: Context,
    ) -> None:
        await ctx.invoke(self.antinuke_rolelock_list)

    @antinuke_rolelock.command(
        name="add",
        description="Add a role to the lock list.",
        brief="@Moderator",
    )
    @antinuke_admin()
    async def antinuke_rolelock_add(
        self,
        ctx: Context,
        role: Role,
    ) -> None:
        if not await self._ensure_config(ctx):
            return
        try:
            await self.bot.db.execute(
                "INSERT INTO antinuke.role_locks (guild_id, role_id) VALUES ($1, $2)",
                ctx.guild.id,
                role.id,
            )
        except UniqueViolationError:
            return await ctx.warn(
                await ctx.tr("cogs.security.antinuke.already_locked", role=role.mention)
            )
        await ctx.approve(await ctx.tr("cogs.security.antinuke.locked", role=role.mention))

    @antinuke_rolelock.command(
        name="remove",
        description="Remove a role from the lock list.",
        brief="@Moderator",
    )
    @antinuke_admin()
    async def antinuke_rolelock_remove(
        self,
        ctx: Context,
        role: Role,
    ) -> None:
        deleted = await self.bot.db.execute(
            "DELETE FROM antinuke.role_locks WHERE guild_id = $1 AND role_id = $2",
            ctx.guild.id,
            role.id,
        )
        if deleted.endswith(" 0"):
            return await ctx.warn(
                await ctx.tr("cogs.security.antinuke.not_locked", role=role.mention)
            )
        await ctx.approve(await ctx.tr("cogs.security.antinuke.lock_removed", role=role.mention))

    @antinuke_rolelock.command(
        name="enable",
        description="Enable all role locks on the server.",
        brief="",
    )
    @antinuke_admin()
    async def antinuke_rolelock_enable(
        self,
        ctx: Context,
    ) -> None:
        await self.bot.db.execute(
            "UPDATE antinuke.config SET rolelock_enabled = TRUE WHERE guild_id = $1",
            ctx.guild.id,
        )
        invalidate_guild(ctx.guild.id)
        await ctx.approve(await ctx.tr("cogs.security.antinuke.rolelock_enabled"))

    @antinuke_rolelock.command(
        name="disable",
        description="Disable all role locks on the server.",
        brief="",
    )
    @antinuke_admin()
    async def antinuke_rolelock_disable(
        self,
        ctx: Context,
    ) -> None:
        await self.bot.db.execute(
            "UPDATE antinuke.config SET rolelock_enabled = FALSE WHERE guild_id = $1",
            ctx.guild.id,
        )
        invalidate_guild(ctx.guild.id)
        await ctx.approve(await ctx.tr("cogs.security.antinuke.rolelock_disabled"))

    @antinuke_rolelock.command(
        name="list",
        description="List all locked roles.",
        brief="",
    )
    @antinuke_admin()
    async def antinuke_rolelock_list(
        self,
        ctx: Context,
    ) -> None:
        rows = await self.bot.db.fetch(
            "SELECT role_id FROM antinuke.role_locks WHERE guild_id = $1",
            ctx.guild.id,
        )
        if not rows:
            return await ctx.neutral(await ctx.tr("cogs.security.antinuke.no_locked_roles"))
        lines = [f"`{i + 1}` <@&{r['role_id']}>" for i, r in enumerate(rows)]
        pages = []
        locked_title = await ctx.tr("cogs.security.antinuke.locked_roles_title")
        for i in range(0, len(lines), 10):
            embed = Embed(
                title=locked_title,
                description="\n".join(lines[i : i + 10]),
                color=COLORS.NEUTRAL,
            )
            pages.append(embed)
        paginator = Paginator(ctx, entries=pages, per_page=1, counter=False)
        await paginator.start()

    async def _module_status(
        self,
        ctx: Context,
        module: str,
        label: str,
    ) -> None:
        row = await self.bot.db.fetchrow(
            "SELECT enabled, threshold, punishment FROM antinuke.modules "
            "WHERE guild_id = $1 AND module = $2",
            ctx.guild.id,
            module,
        )
        state = "enabled" if row and row["enabled"] else "disabled"
        threshold = row["threshold"] if row else 3
        punishment = (row["punishment"] if row else None) or "global"
        await ctx.neutral(
            await ctx.tr(
                "cogs.security.antinuke.module_status",
                label=label,
                state=state,
                threshold=threshold,
                punishment=punishment,
            )
        )

    async def _module_enable(
        self,
        ctx: Context,
        module: str,
        label: str,
        threshold: Optional[int],
        punishment: Optional[str],
    ) -> None:
        if not await self._ensure_config(ctx):
            return
        await self._upsert_module(
            ctx.guild.id,
            module,
            enabled=True,
            threshold=threshold,
            punishment=punishment,
        )
        parts = [f"**{label}** protection **enabled**"]
        if threshold:
            parts.append(f"threshold `{threshold}`")
        if punishment:
            parts.append(f"punishment `{punishment}`")
        await ctx.approve(", ".join(parts) + ".")

    async def _module_disable(
        self,
        ctx: Context,
        module: str,
        label: str,
    ) -> None:
        await self._upsert_module(ctx.guild.id, module, enabled=False)
        await ctx.approve(f"**{label}** protection **disabled**.")

    async def _module_threshold(
        self,
        ctx: Context,
        module: str,
        label: str,
        threshold: int,
    ) -> None:
        if threshold < 1 or threshold > 20:
            return await ctx.warn(await ctx.tr("cogs.security.antinuke.threshold_range"))
        if not await self._ensure_config(ctx):
            return
        await self._upsert_module(ctx.guild.id, module, enabled=True, threshold=threshold)
        await ctx.approve(
            await ctx.tr("cogs.security.antinuke.threshold_set", label=label, threshold=threshold)
        )

    @antinuke.group(
        name="ban",
        description="Prevent mass banning of members.",
        brief="",
        invoke_without_command=True,
    )
    @antinuke_admin()
    async def an_ban(self, ctx: Context) -> None:
        await self._module_status(ctx, "ban", "Ban Protection")

    @an_ban.command(
        name="enable",
        description="Enable ban protection.",
        brief="3 ban",
    )
    @antinuke_admin()
    async def an_ban_enable(
        self,
        ctx: Context,
        threshold: Optional[Range[int, 1, 20]] = None,
        punishment: Optional[Literal["ban", "kick", "strip", "softban"]] = None,
    ) -> None:
        await self._module_enable(ctx, "ban", "Ban", threshold, punishment)

    @an_ban.command(
        name="disable",
        description="Disable ban protection.",
        brief="",
    )
    @antinuke_admin()
    async def an_ban_disable(self, ctx: Context) -> None:
        await self._module_disable(ctx, "ban", "Ban")

    @an_ban.command(
        name="threshold",
        description="Set the ban-protection threshold.",
        brief="3",
    )
    @antinuke_admin()
    async def an_ban_threshold(self, ctx: Context, threshold: int) -> None:
        await self._module_threshold(ctx, "ban", "Ban", threshold)

    @antinuke.group(
        name="kick",
        description="Prevent mass kicking of members.",
        brief="",
        invoke_without_command=True,
    )
    @antinuke_admin()
    async def an_kick(self, ctx: Context) -> None:
        await self._module_status(ctx, "kick", "Kick Protection")

    @an_kick.command(
        name="enable",
        description="Enable kick protection.",
        brief="3 ban",
    )
    @antinuke_admin()
    async def an_kick_enable(
        self,
        ctx: Context,
        threshold: Optional[Range[int, 1, 20]] = None,
        punishment: Optional[Literal["ban", "kick", "strip", "softban"]] = None,
    ) -> None:
        await self._module_enable(ctx, "kick", "Kick", threshold, punishment)

    @an_kick.command(
        name="disable",
        description="Disable kick protection.",
        brief="",
    )
    @antinuke_admin()
    async def an_kick_disable(self, ctx: Context) -> None:
        await self._module_disable(ctx, "kick", "Kick")

    @an_kick.command(
        name="threshold",
        description="Set the kick protection threshold.",
        brief="3",
    )
    @antinuke_admin()
    async def an_kick_threshold(self, ctx: Context, threshold: int) -> None:
        await self._module_threshold(ctx, "kick", "Kick", threshold)

    @antinuke.group(
        name="botadd",
        description="Protect against unauthorized bot additions.",
        brief="",
        invoke_without_command=True,
    )
    @antinuke_admin()
    async def an_botadd(self, ctx: Context) -> None:
        await self._module_status(ctx, "botadd", "Bot Add Protection")

    @an_botadd.command(
        name="enable",
        description="Enable bot add protection.",
        brief="ban",
    )
    @antinuke_admin()
    async def an_botadd_enable(
        self,
        ctx: Context,
        punishment: Optional[Literal["ban", "kick", "strip", "softban"]] = None,
    ) -> None:
        await self._module_enable(ctx, "botadd", "Bot Add", None, punishment)

    @an_botadd.command(
        name="disable",
        description="Disable bot add protection.",
        brief="",
    )
    @antinuke_admin()
    async def an_botadd_disable(self, ctx: Context) -> None:
        await self._module_disable(ctx, "botadd", "Bot Add")

    @antinuke.group(
        name="channelcreate",
        description="Prevent mass channel creation.",
        brief="",
        invoke_without_command=True,
    )
    @antinuke_admin()
    async def an_channelcreate(self, ctx: Context) -> None:
        await self._module_status(ctx, "channelcreate", "Channel Create Protection")

    @an_channelcreate.command(
        name="enable",
        description="Enable channel create protection.",
        brief="3 ban",
    )
    @antinuke_admin()
    async def an_channelcreate_enable(
        self,
        ctx: Context,
        threshold: Optional[Range[int, 1, 20]] = None,
        punishment: Optional[Literal["ban", "kick", "strip", "softban"]] = None,
    ) -> None:
        await self._module_enable(ctx, "channelcreate", "Channel Create", threshold, punishment)

    @an_channelcreate.command(
        name="disable",
        description="Disable channel create protection.",
        brief="",
    )
    @antinuke_admin()
    async def an_channelcreate_disable(self, ctx: Context) -> None:
        await self._module_disable(ctx, "channelcreate", "Channel Create")

    @an_channelcreate.command(
        name="threshold",
        description="Set the channel create protection threshold.",
        brief="3",
    )
    @antinuke_admin()
    async def an_channelcreate_threshold(self, ctx: Context, threshold: int) -> None:
        await self._module_threshold(ctx, "channelcreate", "Channel Create", threshold)

    @antinuke.group(
        name="channeldelete",
        description="Prevent mass channel deletion.",
        brief="",
        invoke_without_command=True,
    )
    @antinuke_admin()
    async def an_channeldelete(self, ctx: Context) -> None:
        await self._module_status(ctx, "channeldelete", "Channel Delete Protection")

    @an_channeldelete.command(
        name="enable",
        description="Enable channel delete protection.",
        brief="3 ban",
    )
    @antinuke_admin()
    async def an_channeldelete_enable(
        self,
        ctx: Context,
        threshold: Optional[Range[int, 1, 20]] = None,
        punishment: Optional[Literal["ban", "kick", "strip", "softban"]] = None,
    ) -> None:
        await self._module_enable(ctx, "channeldelete", "Channel Delete", threshold, punishment)

    @an_channeldelete.command(
        name="disable",
        description="Disable channel delete protection.",
        brief="",
    )
    @antinuke_admin()
    async def an_channeldelete_disable(self, ctx: Context) -> None:
        await self._module_disable(ctx, "channeldelete", "Channel Delete")

    @an_channeldelete.command(
        name="threshold",
        description="Set the channel delete protection threshold.",
        brief="3",
    )
    @antinuke_admin()
    async def an_channeldelete_threshold(self, ctx: Context, threshold: int) -> None:
        await self._module_threshold(ctx, "channeldelete", "Channel Delete", threshold)

    @antinuke.group(
        name="rolecreate",
        description="Prevent mass role creation.",
        brief="",
        invoke_without_command=True,
    )
    @antinuke_admin()
    async def an_rolecreate(self, ctx: Context) -> None:
        await self._module_status(ctx, "rolecreate", "Role Create Protection")

    @an_rolecreate.command(
        name="enable",
        description="Enable role create protection.",
        brief="3 ban",
    )
    @antinuke_admin()
    async def an_rolecreate_enable(
        self,
        ctx: Context,
        threshold: Optional[Range[int, 1, 20]] = None,
        punishment: Optional[Literal["ban", "kick", "strip", "softban"]] = None,
    ) -> None:
        await self._module_enable(ctx, "rolecreate", "Role Create", threshold, punishment)

    @an_rolecreate.command(
        name="disable",
        description="Disable role create protection.",
        brief="",
    )
    @antinuke_admin()
    async def an_rolecreate_disable(self, ctx: Context) -> None:
        await self._module_disable(ctx, "rolecreate", "Role Create")

    @an_rolecreate.command(
        name="threshold",
        description="Set the role create protection threshold.",
        brief="3",
    )
    @antinuke_admin()
    async def an_rolecreate_threshold(self, ctx: Context, threshold: int) -> None:
        await self._module_threshold(ctx, "rolecreate", "Role Create", threshold)

    @antinuke.group(
        name="roledelete",
        description="Prevent mass role deletion.",
        brief="",
        invoke_without_command=True,
    )
    @antinuke_admin()
    async def an_roledelete(self, ctx: Context) -> None:
        await self._module_status(ctx, "roledelete", "Role Delete Protection")

    @an_roledelete.command(
        name="enable",
        description="Enable role delete protection.",
        brief="3 ban",
    )
    @antinuke_admin()
    async def an_roledelete_enable(
        self,
        ctx: Context,
        threshold: Optional[Range[int, 1, 20]] = None,
        punishment: Optional[Literal["ban", "kick", "strip", "softban"]] = None,
    ) -> None:
        await self._module_enable(ctx, "roledelete", "Role Delete", threshold, punishment)

    @an_roledelete.command(
        name="disable",
        description="Disable role delete protection.",
        brief="",
    )
    @antinuke_admin()
    async def an_roledelete_disable(self, ctx: Context) -> None:
        await self._module_disable(ctx, "roledelete", "Role Delete")

    @an_roledelete.command(
        name="threshold",
        description="Set the role delete protection threshold.",
        brief="3",
    )
    @antinuke_admin()
    async def an_roledelete_threshold(self, ctx: Context, threshold: int) -> None:
        await self._module_threshold(ctx, "roledelete", "Role Delete", threshold)

    @antinuke.group(
        name="editrole",
        description="Prevent editing dangerous role permissions.",
        brief="",
        invoke_without_command=True,
    )
    @antinuke_admin()
    async def an_editrole(self, ctx: Context) -> None:
        await self._module_status(ctx, "editrole", "Edit Role Protection")

    @an_editrole.command(
        name="enable",
        description="Enable edit role protection.",
        brief="ban",
    )
    @antinuke_admin()
    async def an_editrole_enable(
        self,
        ctx: Context,
        punishment: Optional[Literal["ban", "kick", "strip", "softban"]] = None,
    ) -> None:
        await self._module_enable(ctx, "editrole", "Edit Role", None, punishment)

    @an_editrole.command(
        name="disable",
        description="Disable edit role protection.",
        brief="",
    )
    @antinuke_admin()
    async def an_editrole_disable(self, ctx: Context) -> None:
        await self._module_disable(ctx, "editrole", "Edit Role")

    @an_editrole.command(
        name="threshold",
        description="Set the edit role protection threshold.",
        brief="3",
    )
    @antinuke_admin()
    async def an_editrole_threshold(self, ctx: Context, threshold: int) -> None:
        await self._module_threshold(ctx, "editrole", "Edit Role", threshold)

    @antinuke.group(
        name="giverole",
        description="Prevent giving dangerous roles to members.",
        brief="",
        invoke_without_command=True,
    )
    @antinuke_admin()
    async def an_giverole(self, ctx: Context) -> None:
        await self._module_status(ctx, "giverole", "Give Role Protection")

    @an_giverole.command(
        name="enable",
        description="Enable give role protection.",
        brief="ban",
    )
    @antinuke_admin()
    async def an_giverole_enable(
        self,
        ctx: Context,
        punishment: Optional[Literal["ban", "kick", "strip", "softban"]] = None,
    ) -> None:
        await self._module_enable(ctx, "giverole", "Give Role", None, punishment)

    @an_giverole.command(
        name="disable",
        description="Disable give role protection.",
        brief="",
    )
    @antinuke_admin()
    async def an_giverole_disable(self, ctx: Context) -> None:
        await self._module_disable(ctx, "giverole", "Give Role")

    @an_giverole.command(
        name="threshold",
        description="Set the give role protection threshold.",
        brief="3",
    )
    @antinuke_admin()
    async def an_giverole_threshold(self, ctx: Context, threshold: int) -> None:
        await self._module_threshold(ctx, "giverole", "Give Role", threshold)

    @antinuke.group(
        name="mute",
        description="Protect against mass mute/timeout abuse.",
        brief="",
        invoke_without_command=True,
    )
    @antinuke_admin()
    async def an_mute(self, ctx: Context) -> None:
        await self._module_status(ctx, "mute", "Mute Protection")

    @an_mute.command(
        name="enable",
        description="Enable mute protection.",
        brief="3 ban",
    )
    @antinuke_admin()
    async def an_mute_enable(
        self,
        ctx: Context,
        threshold: Optional[Range[int, 1, 20]] = None,
        punishment: Optional[Literal["ban", "kick", "strip", "softban"]] = None,
    ) -> None:
        await self._module_enable(ctx, "mute", "Mute", threshold, punishment)

    @an_mute.command(
        name="disable",
        description="Disable mute protection.",
        brief="",
    )
    @antinuke_admin()
    async def an_mute_disable(self, ctx: Context) -> None:
        await self._module_disable(ctx, "mute", "Mute")

    @an_mute.command(
        name="threshold",
        description="Set the mute protection threshold.",
        brief="3",
    )
    @antinuke_admin()
    async def an_mute_threshold(self, ctx: Context, threshold: int) -> None:
        await self._module_threshold(ctx, "mute", "Mute", threshold)

    @antinuke.group(
        name="webhook",
        description="Protect against abusive webhook creation.",
        brief="",
        invoke_without_command=True,
    )
    @antinuke_admin()
    async def an_webhook(self, ctx: Context) -> None:
        await self._module_status(ctx, "webhook", "Webhook Protection")

    @an_webhook.command(
        name="enable",
        description="Enable webhook protection.",
        brief="3 ban",
    )
    @antinuke_admin()
    async def an_webhook_enable(
        self,
        ctx: Context,
        threshold: Optional[Range[int, 1, 20]] = None,
        punishment: Optional[Literal["ban", "kick", "strip", "softban"]] = None,
    ) -> None:
        await self._module_enable(ctx, "webhook", "Webhook", threshold, punishment)

    @an_webhook.command(
        name="disable",
        description="Disable webhook protection.",
        brief="",
    )
    @antinuke_admin()
    async def an_webhook_disable(self, ctx: Context) -> None:
        await self._module_disable(ctx, "webhook", "Webhook")

    @an_webhook.command(
        name="threshold",
        description="Set the webhook protection threshold.",
        brief="3",
    )
    @antinuke_admin()
    async def an_webhook_threshold(self, ctx: Context, threshold: int) -> None:
        await self._module_threshold(ctx, "webhook", "Webhook", threshold)

    @antinuke.group(
        name="vanity",
        description="Protect your server vanity URL from changes.",
        brief="",
        invoke_without_command=True,
    )
    @antinuke_admin()
    async def an_vanity(self, ctx: Context) -> None:
        await self._module_status(ctx, "vanity", "Vanity Protection")

    @an_vanity.command(
        name="enable",
        description="Enable vanity protection.",
        brief="ban",
    )
    @antinuke_admin()
    async def an_vanity_enable(
        self,
        ctx: Context,
        punishment: Optional[Literal["ban", "kick", "strip", "softban"]] = None,
    ) -> None:
        await self._module_enable(ctx, "vanity", "Vanity", None, punishment)

    @an_vanity.command(
        name="disable",
        description="Disable vanity protection.",
        brief="",
    )
    @antinuke_admin()
    async def an_vanity_disable(self, ctx: Context) -> None:
        await self._module_disable(ctx, "vanity", "Vanity")

    @an_vanity.command(
        name="threshold",
        description="Set the vanity protection threshold.",
        brief="3",
    )
    @antinuke_admin()
    async def an_vanity_threshold(self, ctx: Context, threshold: int) -> None:
        await self._module_threshold(ctx, "vanity", "Vanity", threshold)

    @antinuke.group(
        name="emoji",
        description="Configure emoji antinuke protections.",
        brief="",
        invoke_without_command=True,
    )
    @antinuke_admin()
    async def an_emoji(self, ctx: Context) -> None:
        lines = []
        for module in ("emoji_add", "emoji_remove", "emoji_update"):
            row = await self.bot.db.fetchrow(
                "SELECT enabled, threshold, punishment FROM antinuke.modules "
                "WHERE guild_id = $1 AND module = $2",
                ctx.guild.id,
                module,
            )
            state = "enabled" if row and row["enabled"] else "disabled"
            threshold = row["threshold"] if row else 3
            punishment = (row["punishment"] if row else None) or "global"
            lines.append(
                f"**{_MODULE_LABELS[module]}**: {state} (threshold `{threshold}`, punishment `{punishment}`)"
            )
        await ctx.neutral("\n".join(lines))

    @an_emoji.command(
        name="enable",
        description="Enable all emoji protections (add, remove, update).",
        brief="3 ban",
    )
    @antinuke_admin()
    async def an_emoji_enable(
        self,
        ctx: Context,
        threshold: Optional[Range[int, 1, 20]] = None,
        punishment: Optional[Literal["ban", "kick", "strip", "softban"]] = None,
    ) -> None:
        if not await self._ensure_config(ctx):
            return
        for module in ("emoji_add", "emoji_remove", "emoji_update"):
            await self._upsert_module(
                ctx.guild.id,
                module,
                enabled=True,
                threshold=threshold,
                punishment=punishment,
            )
        parts = ["**Emoji** protection **enabled**"]
        if threshold:
            parts.append(f"threshold `{threshold}`")
        if punishment:
            parts.append(f"punishment `{punishment}`")
        await ctx.approve(", ".join(parts) + ".")

    @an_emoji.command(
        name="disable",
        description="Disable all emoji protections (add, remove, update).",
        brief="",
    )
    @antinuke_admin()
    async def an_emoji_disable(self, ctx: Context) -> None:
        for module in ("emoji_add", "emoji_remove", "emoji_update"):
            await self._upsert_module(ctx.guild.id, module, enabled=False)
        await ctx.approve("**Emoji** protection **disabled**.")

    @an_emoji.command(
        name="add",
        description="Enable protection against mass emoji additions.",
        brief="3 ban",
    )
    @antinuke_admin()
    async def an_emoji_add(
        self,
        ctx: Context,
        threshold: Optional[Range[int, 1, 20]] = None,
        punishment: Optional[Literal["ban", "kick", "strip", "softban"]] = None,
    ) -> None:
        await self._module_enable(ctx, "emoji_add", "Emoji Add", threshold, punishment)

    @an_emoji.command(
        name="remove",
        description="Enable protection against mass emoji deletions.",
        brief="3 ban",
    )
    @antinuke_admin()
    async def an_emoji_remove(
        self,
        ctx: Context,
        threshold: Optional[Range[int, 1, 20]] = None,
        punishment: Optional[Literal["ban", "kick", "strip", "softban"]] = None,
    ) -> None:
        await self._module_enable(ctx, "emoji_remove", "Emoji Remove", threshold, punishment)

    @an_emoji.command(
        name="update",
        description="Enable protection against mass emoji edits.",
        brief="3 ban",
    )
    @antinuke_admin()
    async def an_emoji_update(
        self,
        ctx: Context,
        threshold: Optional[Range[int, 1, 20]] = None,
        punishment: Optional[Literal["ban", "kick", "strip", "softban"]] = None,
    ) -> None:
        await self._module_enable(ctx, "emoji_update", "Emoji Update", threshold, punishment)

    @antinuke.group(
        name="panicmode",
        aliases=["panic"],
        description="Auto-lockdown when a mass attack is detected.",
        invoke_without_command=True,
    )
    @antinuke_owner()
    async def antinuke_panicmode(self, ctx: Context) -> None:
        cfg = await self.bot.db.fetchrow(
            "SELECT * FROM antinuke.panic_config WHERE guild_id = $1", ctx.guild.id
        )
        if not cfg:
            return await ctx.neutral(
                "Panic mode is not configured. Use `antinuke panicmode enable` to set it up."
            )
        channel_mention = (
            f"<#{cfg['announcement_channel_id']}>" if cfg["announcement_channel_id"] else "None"
        )
        status = "Enabled" if cfg["enabled"] else "Disabled"
        await ctx.neutral(
            f"**Panic Mode:** {status}\n**Announcement Channel:** {channel_mention}\n**Auto-trigger:** {cfg['auto_trigger']}"
        )

    @antinuke_panicmode.command(name="enable", description="Enable panic mode.")
    @antinuke_owner()
    async def antinuke_panicmode_enable(self, ctx: Context) -> None:
        await self.bot.db.execute(
            "INSERT INTO antinuke.panic_config (guild_id, enabled) VALUES ($1, TRUE) ON CONFLICT (guild_id) DO UPDATE SET enabled = TRUE",
            ctx.guild.id,
        )
        await ctx.approve(
            "Panic mode enabled. The server will auto-lockdown when a mass attack is detected."
        )

    @antinuke_panicmode.command(name="disable", description="Disable panic mode.")
    @antinuke_owner()
    async def antinuke_panicmode_disable(self, ctx: Context) -> None:
        await self.bot.db.execute(
            "INSERT INTO antinuke.panic_config (guild_id, enabled) VALUES ($1, FALSE) ON CONFLICT (guild_id) DO UPDATE SET enabled = FALSE",
            ctx.guild.id,
        )
        await ctx.approve("Panic mode disabled.")

    @antinuke_panicmode.command(
        name="channel",
        description="Set the announcement channel for panic mode alerts.",
    )
    @antinuke_owner()
    async def antinuke_panicmode_channel(self, ctx: Context, channel: TextChannel) -> None:
        await self.bot.db.execute(
            "INSERT INTO antinuke.panic_config (guild_id, announcement_channel_id) VALUES ($1, $2) ON CONFLICT (guild_id) DO UPDATE SET announcement_channel_id = $2",
            ctx.guild.id,
            channel.id,
        )
        await ctx.approve(f"Panic mode announcement channel set to {channel.mention}.")

    @antinuke_panicmode.command(
        name="autotrigger",
        description="Toggle whether antinuke events automatically trigger panic mode.",
    )
    @antinuke_owner()
    async def antinuke_panicmode_autotrigger(
        self, ctx: Context, toggle: Literal["on", "off"]
    ) -> None:
        enabled = toggle == "on"
        await self.bot.db.execute(
            "INSERT INTO antinuke.panic_config (guild_id, auto_trigger) VALUES ($1, $2) ON CONFLICT (guild_id) DO UPDATE SET auto_trigger = $2",
            ctx.guild.id,
            enabled,
        )
        status = "enabled" if enabled else "disabled"
        await ctx.approve(f"Auto-trigger {status}.")

    @command(
        name="panicmode",
        aliases=["panic"],
        description="Activate panic mode to protect your server from an ongoing attack.",
    )
    async def panicmode_cmd(
        self,
        ctx: Context,
    ) -> None:
        if ctx.author.id != ctx.guild.owner_id:
            extra_owner = await self.bot.db.fetchval(
                "SELECT user_id FROM public.extra_owners WHERE guild_id = $1",
                ctx.guild.id,
            )
            if not extra_owner or ctx.author.id != extra_owner:
                return await ctx.warn(
                    "Only the guild owner or the extra owner can use this command."
                )

        _e = EMOJIS.CONTEXT
        embed = discord.Embed(
            title="Panic Mode",
            color=COLORS.NEUTRAL,
            description=(
                "Select one or more actions below to protect your server from an ongoing attack or nuke attempt.\n\n"
                f"**{_e.NEUTRAL} Auto Safety Module**\n"
                "Combines channel lock, webhook clearing and @everyone ping deletion at once.\n\n"
                f"**{_e.NEUTRAL} Lock Channels**\n"
                "Denies sending in all channels — channels stay visible.\n\n"
                f"**{_e.NEUTRAL} Hide Channels**\n"
                "Hides all channels from @everyone.\n\n"
                f"**{_e.NEUTRAL} Delete Channels**\n"
                "Permanently deletes all channels — use only in extreme cases.\n\n"
                f"**{_e.NEUTRAL} Emergency Mode**\n"
                "Strips all dangerous permissions from every role.\n\n"
                f"**{_e.NEUTRAL} Clear Webhooks**\n"
                "Deletes all webhooks to stop webhook-based spam attacks.\n\n"
                f"**{_e.NEUTRAL} Clear @everyone Pings**\n"
                "Scans all channels and deletes recent @everyone / @here messages."
            ),
        )
        view = PanicModeView(ctx.author.id)
        view.response = await ctx.send(embed=embed, view=view)
