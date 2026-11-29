# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

from bot.net import public_session

import aiohttp
from discord.utils import as_chunks

from cogs.setup.modules._header import *
from cogs.setup.modules.boosterrole.helpers import BoosterRoleHelpers
from cogs.setup.modules.boosterrole.models import _MISSING


class BoosterRoleMixin(BoosterRoleHelpers, MixinMeta):
    @group(
        name="boosterrole",
        aliases=["br"],
        description="Boosterrole Commands",
        invoke_without_command=True,
    )
    async def boosterrole(
        self,
        ctx: Context,
    ):
        await ctx.send_help(ctx.command)

    @boosterrole.command(
        name="setup",
        description="Enable Boosterrole system in your server.",
    )
    @FakePerms("manage_guild")
    async def boosterrole_setup(
        self,
        ctx: Context,
    ):
        await self.bot.db.execute(
            """INSERT INTO boosterrole.config (guild_id, enabled)
               VALUES ($1, TRUE)
               ON CONFLICT (guild_id) DO UPDATE SET enabled = TRUE""",
            ctx.guild.id,
        )
        self.cfg_invalidate(ctx.guild.id)
        await ctx.approve(await ctx.tr("config.boosterrole.system_enabled"))

    @boosterrole.command(
        name="reset",
        description="Disable Boosterrole system in your server.",
    )
    @FakePerms("manage_guild")
    async def boosterrole_reset(
        self,
        ctx: Context,
    ):
        await self.bot.db.execute(
            "UPDATE boosterrole.config SET enabled = FALSE WHERE guild_id = $1",
            ctx.guild.id,
        )
        self.cfg_invalidate(ctx.guild.id)
        await ctx.approve(await ctx.tr("config.boosterrole.system_disabled"))

    @boosterrole.command(
        name="base",
        brief="@mods",
        description="Set the base role for where boost roles will be positioned under.",
    )
    @FakePerms("manage_guild")
    async def boosterrole_base(
        self,
        ctx: Context,
        role: discord.Role,
    ):
        await self.bot.db.execute(
            """INSERT INTO boosterrole.config (guild_id, base_role_id)
               VALUES ($1, $2)
               ON CONFLICT (guild_id) DO UPDATE SET base_role_id = EXCLUDED.base_role_id""",
            ctx.guild.id,
            role.id,
        )
        self.cfg_invalidate(ctx.guild.id)
        await ctx.approve(await ctx.tr("config.boosterrole.base_set", role=role.mention))

    @boosterrole.command(
        name="limit",
        brief="5",
        description="Set the max number of booster roles that can be created.",
    )
    @FakePerms("manage_guild")
    async def boosterrole_limit(
        self,
        ctx: Context,
        limit: int,
    ):
        if limit < 0:
            return await ctx.error(await ctx.tr("config.boosterrole.limit_negative"))
        await self.bot.db.execute(
            """INSERT INTO boosterrole.config (guild_id, role_limit)
               VALUES ($1, $2)
               ON CONFLICT (guild_id) DO UPDATE SET role_limit = EXCLUDED.role_limit""",
            ctx.guild.id,
            limit,
        )
        self.cfg_invalidate(ctx.guild.id)
        await ctx.approve(
            await ctx.tr("config.boosterrole.limit_set", limit=limit)
            if limit
            else await ctx.tr("config.boosterrole.limit_removed")
        )

    @boosterrole.command(
        name="create",
        brief="wand ff0000,00ff00",
        usage="(name) [color(s)]",
        description="Create your booster role. Optionally specify a hex color or multiple colors for a gradient (separated by commas) before or after the name.",
    )
    async def boosterrole_create(
        self,
        ctx: Context,
        *,
        name: str,
    ):
        config = await self._br_config(ctx.guild.id)
        if not config or not config["enabled"]:
            return await ctx.error(await ctx.tr("config.boosterrole.not_enabled"))

        if not await self._br_is_eligible(ctx):
            return await ctx.error(await ctx.tr("config.boosterrole.must_boost"))

        bl = await self.bot.db.fetchrow(
            "SELECT reason FROM boosterrole.blacklisted_users WHERE guild_id = $1 AND user_id = $2",
            ctx.guild.id,
            ctx.author.id,
        )
        if bl:
            no_reason = await ctx.tr("config.boosterrole.no_reason")
            return await ctx.error(
                await ctx.tr(
                    "config.boosterrole.user_blacklisted", reason=bl["reason"] or no_reason
                )
            )

        cached_id = self.role_get(ctx.guild.id, ctx.author.id)
        if cached_id is not _MISSING and cached_id is not None:
            return await ctx.error(await ctx.tr("config.boosterrole.already_has_role"))
        if cached_id is _MISSING:
            existing = await self.bot.db.fetchrow(
                "SELECT role_id FROM boosterrole.roles WHERE guild_id = $1 AND user_id = $2",
                ctx.guild.id,
                ctx.author.id,
            )
            if existing:
                self.role_put(ctx.guild.id, ctx.author.id, existing["role_id"])
                return await ctx.error(await ctx.tr("config.boosterrole.already_has_role"))

        if config["role_limit"]:
            count = await self.bot.db.fetchval(
                "SELECT COUNT(*) FROM boosterrole.roles WHERE guild_id = $1", ctx.guild.id
            )
            if count >= config["role_limit"]:
                return await ctx.error(
                    await ctx.tr("config.boosterrole.limit_reached", limit=config["role_limit"])
                )

        parts = name.strip().split(None, 1)
        rparts = name.strip().rsplit(None, 1)

        def try_parse_colors(word: str):
            c_parts = [p.strip() for p in word.split(",")]
            resolved = []
            for cp in c_parts:
                rc = get_color(cp)
                if rc is not None:
                    resolved.append(rc)
                else:
                    break
            if resolved and len(resolved) == len(c_parts):
                return resolved
            return None

        resolved_colors = None
        if parts:
            resolved_colors = try_parse_colors(parts[0])
            if resolved_colors:
                role_name = parts[1] if len(parts) > 1 else ctx.author.display_name
            elif len(rparts) > 1:
                resolved_colors = try_parse_colors(rparts[1])
                if resolved_colors:
                    role_name = rparts[0]

        if resolved_colors:
            if len(resolved_colors) > 3:
                return await ctx.error("You can specify at most 3 colors for a gradient.")
            color = resolved_colors[0]
        else:
            resolved_colors = []
            role_name = name
            color = discord.Color.default()

        hit = await self._br_check_words(ctx.guild.id, role_name)
        if hit:
            return await ctx.error(await ctx.tr("config.boosterrole.blacklisted_word", word=hit))

        position: Optional[int] = None
        if config["base_role_id"]:
            base = ctx.guild.get_role(config["base_role_id"])
            if base:
                ceiling = ctx.guild.me.top_role.position - 1
                position = max(1, min(base.position - 1, ceiling))

        try:
            kwargs = {
                "name": role_name,
                "color": color,
                "reason": f"Boosterrole created by {ctx.author}",
            }
            if len(resolved_colors) > 1:
                kwargs["secondary_color"] = resolved_colors[1]
            if len(resolved_colors) > 2:
                kwargs["tertiary_color"] = resolved_colors[2]

            new_role = await ctx.guild.create_role(**kwargs)
            if position is not None:
                try:
                    await ctx.guild.edit_role_positions(
                        {new_role: position},
                        reason=f"Boosterrole position by {ctx.author}",
                    )
                except (discord.HTTPException, ValueError, TypeError):
                    pass
                new_role = ctx.guild.get_role(new_role.id) or new_role
            await ctx.author.add_roles(new_role, reason="Boosterrole assigned")
        except discord.Forbidden:
            return await ctx.error(await ctx.tr("config.boosterrole.no_perm_create"))
        except discord.HTTPException as exc:
            return await ctx.error(await ctx.tr("config.boosterrole.create_failed", error=exc))

        await self.bot.db.execute(
            """INSERT INTO boosterrole.roles (guild_id, user_id, role_id)
               VALUES ($1, $2, $3)
               ON CONFLICT (guild_id, user_id) DO UPDATE SET role_id = EXCLUDED.role_id""",
            ctx.guild.id,
            ctx.author.id,
            new_role.id,
        )
        self.role_put(ctx.guild.id, ctx.author.id, new_role.id)
        if resolved_colors:
            hex_str = ", ".join(f"#{c.value:06X}" for c in resolved_colors)
        else:
            hex_str = f"#{color.value:06X}"
        await ctx.approve(await ctx.tr("config.boosterrole.created", hex=hex_str))

    @boosterrole.command(
        name="delete",
        description="Delete your booster role.",
    )
    async def boosterrole_delete(
        self,
        ctx: Context,
    ):
        row = await self.bot.db.fetchrow(
            "SELECT role_id FROM boosterrole.roles WHERE guild_id = $1 AND user_id = $2",
            ctx.guild.id,
            ctx.author.id,
        )
        if not row:
            return await ctx.error(await ctx.tr("config.boosterrole.no_role"))

        role = ctx.guild.get_role(row["role_id"])
        if role:
            try:
                await role.delete(reason=f"Boosterrole deleted by {ctx.author}")
            except discord.Forbidden:
                return await ctx.error(await ctx.tr("config.boosterrole.no_perm_delete"))

        await self.bot.db.execute(
            "DELETE FROM boosterrole.roles WHERE guild_id = $1 AND user_id = $2",
            ctx.guild.id,
            ctx.author.id,
        )
        await self.bot.db.execute(
            "DELETE FROM boosterrole.shared_members WHERE guild_id = $1 AND owner_id = $2",
            ctx.guild.id,
            ctx.author.id,
        )
        self.role_invalidate(ctx.guild.id, ctx.author.id)
        await ctx.approve(await ctx.tr("config.boosterrole.deleted"))

    @boosterrole.command(
        name="color",
        brief="ff0000,00ff00",
        usage="(color(s))",
        description="Change your booster role color. Specify a hex color or multiple colors for a gradient (separated by commas).",
    )
    async def boosterrole_color(
        self,
        ctx: Context,
        *,
        color: str,
    ):
        role = await self._br_get_role(ctx)
        if role is None:
            return await ctx.error(await ctx.tr("config.boosterrole.no_role"))

        parts = [p.strip() for p in color.split(",")]
        if len(parts) > 3:
            return await ctx.error("You can specify at most 3 colors for a gradient.")

        resolved = []
        for p in parts:
            c = get_color(p)
            if c is None:
                return await ctx.error(await ctx.tr("config.boosterrole.invalid_color", color=p))
            resolved.append(c)

        try:
            kwargs = {"color": resolved[0], "reason": f"Boosterrole color updated by {ctx.author}"}
            if len(resolved) > 1:
                kwargs["secondary_color"] = resolved[1]
            if len(resolved) > 2:
                kwargs["tertiary_color"] = resolved[2]
            await role.edit(**kwargs)
        except discord.Forbidden:
            return await ctx.error(await ctx.tr("config.boosterrole.no_perm_edit"))
        except discord.HTTPException as e:
            if e.code == 670008:
                return await ctx.error(await ctx.tr("config.boosterrole.invalid_role_color"))
            return await ctx.error(f"Failed to edit role color: {e.text or str(e)}")

        hex_str = ", ".join(f"#{c.value:06X}" for c in resolved)
        await ctx.approve(await ctx.tr("config.boosterrole.color_updated", hex=hex_str))

    @boosterrole.command(
        name="name",
        brief="wand",
        description="Rename your booster role.",
    )
    async def boosterrole_name(
        self,
        ctx: Context,
        *,
        name: str,
    ):
        role = await self._br_get_role(ctx)
        if role is None:
            return await ctx.error(await ctx.tr("config.boosterrole.no_role"))

        hit = await self._br_check_words(ctx.guild.id, name)
        if hit:
            return await ctx.error(await ctx.tr("config.boosterrole.blacklisted_word", word=hit))

        try:
            await role.edit(name=name, reason=f"Boosterrole name updated by {ctx.author}")
        except discord.Forbidden:
            return await ctx.error(await ctx.tr("config.boosterrole.no_perm_edit"))

        await ctx.approve(await ctx.tr("config.boosterrole.renamed"))

    @boosterrole.command(
        name="icon",
        brief="https://example.com/image.png",
        description="Set your booster role icon.",
    )
    async def boosterrole_icon(
        self,
        ctx: Context,
        icon: Optional[str] = None,
    ):
        role = await self._br_get_role(ctx)
        if role is None:
            return await ctx.error(await ctx.tr("config.boosterrole.no_role"))

        if "ROLE_ICONS" not in ctx.guild.features:
            return await ctx.error(await ctx.tr("config.boosterrole.icon_no_feature"))

        image_data: Optional[Union[bytes, str]] = None

        if ctx.message.attachments:
            image_data = await ctx.message.attachments[0].read()
        elif icon:
            icon = icon.strip()
            if icon.startswith(("http://", "https://")):
                try:
                    async with public_session() as session:  # Alfred: public URLs only
                        async with session.get(icon) as resp:
                            if resp.status != 200:
                                return await ctx.error(
                                    await ctx.tr("config.boosterrole.icon_fetch_failed")
                                )
                            image_data = await resp.read()
                except Exception:
                    return await ctx.error(await ctx.tr("config.boosterrole.icon_fetch_failed"))
            elif re.fullmatch(r"<a?:\w+:\d+>", icon):
                emoji_url = discord.PartialEmoji.from_str(icon).url
                try:
                    async with public_session() as session:  # Alfred: public URLs only
                        async with session.get(emoji_url) as resp:
                            if resp.status != 200:
                                return await ctx.error(
                                    await ctx.tr("config.boosterrole.icon_fetch_failed")
                                )
                            image_data = await resp.read()
                except Exception:
                    return await ctx.error(await ctx.tr("config.boosterrole.icon_fetch_failed"))
            else:
                image_data = icon
        else:
            return await ctx.error(await ctx.tr("config.boosterrole.icon_no_input"))

        try:
            await role.edit(
                display_icon=image_data, reason=f"Boosterrole icon updated by {ctx.author}"
            )
        except discord.Forbidden:
            return await ctx.error(await ctx.tr("config.boosterrole.no_perm_edit"))
        except discord.HTTPException as exc:
            return await ctx.error(await ctx.tr("config.boosterrole.icon_update_failed", error=exc))

        await ctx.approve(await ctx.tr("config.boosterrole.icon_updated"))

    @boosterrole.command(
        name="wipe",
        brief="@wanderer",
        description="Wipe a member's booster role.",
    )
    @FakePerms("manage_guild")
    async def boosterrole_wipe(
        self,
        ctx: Context,
        user: discord.Member,
    ):
        row = await self.bot.db.fetchrow(
            "SELECT role_id FROM boosterrole.roles WHERE guild_id = $1 AND user_id = $2",
            ctx.guild.id,
            user.id,
        )
        if not row:
            return await ctx.error(
                await ctx.tr("config.boosterrole.user_no_role", user=user.mention)
            )

        role = ctx.guild.get_role(row["role_id"])
        if role:
            try:
                await role.delete(reason=f"Boosterrole wiped by {ctx.author}")
            except discord.Forbidden:
                return await ctx.error(await ctx.tr("config.boosterrole.no_perm_delete"))

        await self.bot.db.execute(
            "DELETE FROM boosterrole.roles WHERE guild_id = $1 AND user_id = $2",
            ctx.guild.id,
            user.id,
        )
        await self.bot.db.execute(
            "DELETE FROM boosterrole.shared_members WHERE guild_id = $1 AND owner_id = $2",
            ctx.guild.id,
            user.id,
        )
        self.role_invalidate(ctx.guild.id, user.id)
        await ctx.approve(await ctx.tr("config.boosterrole.wiped", user=user.mention))

    @boosterrole.command(
        name="list",
        description="View all booster roles in this server.",
    )
    async def boosterrole_list(
        self,
        ctx: Context,
    ):
        rows = await self.bot.db.fetch(
            "SELECT user_id, role_id FROM boosterrole.roles WHERE guild_id = $1",
            ctx.guild.id,
        )
        if not rows:
            return await ctx.error(await ctx.tr("config.boosterrole.list_empty"))

        entries = [
            f"{m.mention} \u2192 {r.mention}"
            for row in rows
            if (m := ctx.guild.get_member(row["user_id"]))
            and (r := ctx.guild.get_role(row["role_id"]))
        ]
        if not entries:
            return await ctx.error(await ctx.tr("config.boosterrole.list_empty_active"))

        title = await ctx.tr("config.boosterrole.list_title", guild=ctx.guild.name)
        pages = [
            discord.Embed(title=title, description="\n".join(chunk), color=COLORS.NEUTRAL)
            for chunk in as_chunks(entries, 10)
        ]
        await Paginator(ctx, entries=pages).start()

    @boosterrole.group(
        name="allow",
        description="Allow non-boosters to create booster roles.",
        invoke_without_command=True,
    )
    @FakePerms("manage_guild")
    async def boosterrole_allow(
        self,
        ctx: Context,
    ):
        await ctx.send_help(ctx.command)

    @boosterrole_allow.command(
        name="add",
        brief="@wanderer",
        description="Allow a user without boosting.",
    )
    @FakePerms("manage_guild")
    async def boosterrole_allow_add(
        self,
        ctx: Context,
        user: discord.Member,
    ):
        await self.bot.db.execute(
            "INSERT INTO boosterrole.allowed_users (guild_id, user_id) VALUES ($1, $2) ON CONFLICT DO NOTHING",
            ctx.guild.id,
            user.id,
        )
        self.allowed_invalidate(ctx.guild.id)
        await ctx.approve(await ctx.tr("config.boosterrole.allow_added", user=user.mention))

    @boosterrole_allow.command(
        name="remove",
        brief="@wanderer",
        description="Remove a user from the allow list.",
    )
    @FakePerms("manage_guild")
    async def boosterrole_allow_remove(
        self,
        ctx: Context,
        user: discord.Member,
    ):
        result = await self.bot.db.execute(
            "DELETE FROM boosterrole.allowed_users WHERE guild_id = $1 AND user_id = $2",
            ctx.guild.id,
            user.id,
        )
        if result == "DELETE 0":
            return await ctx.error(
                await ctx.tr("config.boosterrole.allow_not_found", user=user.mention)
            )
        self.allowed_invalidate(ctx.guild.id)
        await ctx.approve(await ctx.tr("config.boosterrole.allow_removed", user=user.mention))

    @boosterrole_allow.command(
        name="list",
        description="List all users allowed to create booster roles.",
    )
    @FakePerms("manage_guild")
    async def boosterrole_allow_list(
        self,
        ctx: Context,
    ):
        rows = await self.bot.db.fetch(
            "SELECT user_id FROM boosterrole.allowed_users WHERE guild_id = $1", ctx.guild.id
        )
        if not rows:
            return await ctx.error(await ctx.tr("config.boosterrole.allow_list_empty"))

        entries = [
            m.mention if (m := ctx.guild.get_member(r["user_id"])) else f"<@{r['user_id']}>"
            for r in rows
        ]
        title = await ctx.tr("config.boosterrole.allow_list_title")
        pages = [
            discord.Embed(title=title, description="\n".join(chunk), color=COLORS.NEUTRAL)
            for chunk in as_chunks(entries, 10)
        ]
        await Paginator(ctx, entries=pages).start()

    @boosterrole.group(
        name="award",
        description="Give roles to members when they boost.",
        invoke_without_command=True,
    )
    async def boosterrole_award(
        self,
        ctx: Context,
    ):
        await ctx.send_help(ctx.command)

    @boosterrole_award.command(
        name="add",
        brief="@booster",
        description="Add a role to give on boost.",
    )
    @FakePerms("manage_guild")
    async def boosterrole_award_add(
        self,
        ctx: Context,
        role: discord.Role,
    ):
        if role >= ctx.guild.me.top_role:
            return await ctx.warn(await ctx.tr("config.boosterrole.role_too_high"))
        if role.managed:
            return await ctx.warn(await ctx.tr("config.boosterrole.role_managed"))
        if role.permissions.administrator:
            return await ctx.warn(
                f"{role.mention} has the **Administrator** permission, so it can't be an award role."
            )
        if ctx.author.id != ctx.guild.owner_id and role >= ctx.author.top_role:
            return await ctx.warn(
                f"{role.mention} is higher than or equal to your top role, so you can't set it."
            )
        await self.bot.db.execute(
            "INSERT INTO boosterrole.award_roles (guild_id, role_id) VALUES ($1, $2) ON CONFLICT DO NOTHING",
            ctx.guild.id,
            role.id,
        )
        await ctx.approve(await ctx.tr("config.boosterrole.award_added", role=role.mention))

    @boosterrole_award.command(
        name="remove",
        brief="@booster",
        description="Remove an award role.",
    )
    @FakePerms("manage_guild")
    async def boosterrole_award_remove(
        self,
        ctx: Context,
        role: discord.Role,
    ):
        result = await self.bot.db.execute(
            "DELETE FROM boosterrole.award_roles WHERE guild_id = $1 AND role_id = $2",
            ctx.guild.id,
            role.id,
        )
        if result == "DELETE 0":
            return await ctx.error(
                await ctx.tr("config.boosterrole.award_not_found", role=role.mention)
            )
        await ctx.approve(await ctx.tr("config.boosterrole.award_removed"))

    @boosterrole_award.command(
        name="list",
        description="List all award roles.",
    )
    async def boosterrole_award_list(
        self,
        ctx: Context,
    ):
        rows = await self.bot.db.fetch(
            "SELECT role_id FROM boosterrole.award_roles WHERE guild_id = $1", ctx.guild.id
        )
        if not rows:
            return await ctx.error(await ctx.tr("config.boosterrole.award_list_empty"))

        entries = [
            r.mention if (r := ctx.guild.get_role(row["role_id"])) else f"<@&{row['role_id']}>"
            for row in rows
        ]
        title = await ctx.tr("config.boosterrole.award_list_title")
        pages = [
            discord.Embed(title=title, description="\n".join(chunk), color=COLORS.NEUTRAL)
            for chunk in as_chunks(entries, 10)
        ]
        await Paginator(ctx, entries=pages).start()

    @boosterrole.group(
        name="blacklist",
        description="Blacklist users or words from boosterroles.",
        invoke_without_command=True,
    )
    @FakePerms("manage_guild")
    async def boosterrole_blacklist(
        self,
        ctx: Context,
    ):
        await ctx.send_help(ctx.command)

    @boosterrole_blacklist.command(
        name="user",
        brief="@wanderer spamming",
        description="Blacklist a member from using boosterroles.",
    )
    @FakePerms("manage_guild")
    async def boosterrole_blacklist_user(
        self,
        ctx: Context,
        user: discord.Member,
        *,
        reason: Optional[str] = None,
    ):
        await self.bot.db.execute(
            """INSERT INTO boosterrole.blacklisted_users (guild_id, user_id, reason)
               VALUES ($1, $2, $3)
               ON CONFLICT (guild_id, user_id) DO UPDATE SET reason = EXCLUDED.reason""",
            ctx.guild.id,
            user.id,
            reason,
        )
        await ctx.approve(
            await ctx.tr("config.boosterrole.blacklist_user_added", user=user.mention)
        )

    @boosterrole_blacklist.command(
        name="word",
        brief="slur",
        description="Blacklist a word from boosterrole names.",
    )
    @FakePerms("manage_guild")
    async def boosterrole_blacklist_word(
        self,
        ctx: Context,
        *words: str,
    ):
        if not words:
            return await ctx.error(await ctx.tr("config.boosterrole.blacklist_word_empty"))
        for word in words:
            await self.bot.db.execute(
                "INSERT INTO boosterrole.blacklisted_words (guild_id, word) VALUES ($1, $2) ON CONFLICT DO NOTHING",
                ctx.guild.id,
                word.lower(),
            )
        self.words_invalidate(ctx.guild.id)
        await ctx.approve(
            await ctx.tr(
                "config.boosterrole.blacklist_word_added",
                words=", ".join(f"**{w}**" for w in words),
            )
        )

    @boosterrole.group(
        name="blacklisted",
        description="View blacklisted users and words.",
        invoke_without_command=True,
    )
    @FakePerms("manage_guild")
    async def boosterrole_blacklisted(
        self,
        ctx: Context,
    ):
        await ctx.send_help(ctx.command)

    @boosterrole_blacklisted.command(
        name="user",
        description="List all blacklisted users.",
    )
    @FakePerms("manage_guild")
    async def boosterrole_blacklisted_user(
        self,
        ctx: Context,
    ):
        rows = await self.bot.db.fetch(
            "SELECT user_id, reason FROM boosterrole.blacklisted_users WHERE guild_id = $1",
            ctx.guild.id,
        )
        if not rows:
            return await ctx.error(await ctx.tr("config.boosterrole.blacklisted_users_empty"))

        entries = []
        for r in rows:
            m = ctx.guild.get_member(r["user_id"])
            mention = m.mention if m else f"<@{r['user_id']}>"
            suffix = f" \u2014 {r['reason']}" if r["reason"] else ""
            entries.append(f"{mention}{suffix}")

        title = await ctx.tr("config.boosterrole.blacklisted_users_title")
        pages = [
            discord.Embed(title=title, description="\n".join(chunk), color=COLORS.NEUTRAL)
            for chunk in as_chunks(entries, 10)
        ]
        await Paginator(ctx, entries=pages).start()

    @boosterrole_blacklisted.command(
        name="word",
        description="List all blacklisted words.",
    )
    @FakePerms("manage_guild")
    async def boosterrole_blacklisted_word(
        self,
        ctx: Context,
    ):
        rows = await self.bot.db.fetch(
            "SELECT word FROM boosterrole.blacklisted_words WHERE guild_id = $1", ctx.guild.id
        )
        if not rows:
            return await ctx.error(await ctx.tr("config.boosterrole.blacklisted_words_empty"))

        entries = [f"`{row['word']}`" for row in rows]
        title = await ctx.tr("config.boosterrole.blacklisted_words_title")
        pages = [
            discord.Embed(title=title, description="\n".join(chunk), color=COLORS.NEUTRAL)
            for chunk in as_chunks(entries, 20)
        ]
        await Paginator(ctx, entries=pages).start()

    @boosterrole.group(
        name="unblacklist",
        description="Remove users or words from the blacklist.",
        invoke_without_command=True,
    )
    @FakePerms("manage_guild")
    async def boosterrole_unblacklist(
        self,
        ctx: Context,
    ):
        await ctx.send_help(ctx.command)

    @boosterrole_unblacklist.command(
        name="user",
        brief="@wanderer",
        description="Unblacklist a member.",
    )
    @FakePerms("manage_guild")
    async def boosterrole_unblacklist_user(
        self,
        ctx: Context,
        user: discord.Member,
    ):
        result = await self.bot.db.execute(
            "DELETE FROM boosterrole.blacklisted_users WHERE guild_id = $1 AND user_id = $2",
            ctx.guild.id,
            user.id,
        )
        if result == "DELETE 0":
            return await ctx.error(
                await ctx.tr("config.boosterrole.unblacklist_user_not_found", user=user.mention)
            )
        await ctx.approve(await ctx.tr("config.boosterrole.unblacklist_user", user=user.mention))

    @boosterrole_unblacklist.command(
        name="word",
        brief="slur",
        description="Unblacklist a word.",
    )
    @FakePerms("manage_guild")
    async def boosterrole_unblacklist_word(
        self,
        ctx: Context,
        *words: str,
    ):
        if not words:
            return await ctx.error(await ctx.tr("config.boosterrole.unblacklist_word_empty"))
        for word in words:
            await self.bot.db.execute(
                "DELETE FROM boosterrole.blacklisted_words WHERE guild_id = $1 AND word = $2",
                ctx.guild.id,
                word.lower(),
            )
        self.words_invalidate(ctx.guild.id)
        await ctx.approve(
            await ctx.tr(
                "config.boosterrole.unblacklist_word", words=", ".join(f"**{w}**" for w in words)
            )
        )

    @boosterrole.group(
        name="share",
        description="Share your booster role with others.",
        invoke_without_command=True,
    )
    async def boosterrole_share(
        self,
        ctx: Context,
    ):
        await ctx.send_help(ctx.command)

    @boosterrole_share.command(
        name="enable",
        description="Enable sharing your booster role.",
    )
    @FakePerms("manage_guild")
    async def boosterrole_share_enable(
        self,
        ctx: Context,
    ):
        await self.bot.db.execute(
            """INSERT INTO boosterrole.config (guild_id, share_enabled)
               VALUES ($1, TRUE)
               ON CONFLICT (guild_id) DO UPDATE SET share_enabled = TRUE""",
            ctx.guild.id,
        )
        self.cfg_invalidate(ctx.guild.id)
        await ctx.approve(await ctx.tr("config.boosterrole.share_enabled"))

    @boosterrole_share.command(
        name="disable",
        description="Disable sharing your booster role.",
    )
    @FakePerms("manage_guild")
    async def boosterrole_share_disable(
        self,
        ctx: Context,
    ):
        await self.bot.db.execute(
            "UPDATE boosterrole.config SET share_enabled = FALSE WHERE guild_id = $1",
            ctx.guild.id,
        )
        self.cfg_invalidate(ctx.guild.id)
        await ctx.approve(await ctx.tr("config.boosterrole.share_disabled"))

    @boosterrole_share.command(
        name="limit",
        brief="5",
        description="Limit how many members you can share with.",
    )
    @FakePerms("manage_guild")
    async def boosterrole_share_limit(
        self,
        ctx: Context,
        limit: int,
    ):
        if limit < 0:
            return await ctx.error(await ctx.tr("config.boosterrole.limit_negative"))
        await self.bot.db.execute(
            """INSERT INTO boosterrole.config (guild_id, share_limit)
               VALUES ($1, $2)
               ON CONFLICT (guild_id) DO UPDATE SET share_limit = EXCLUDED.share_limit""",
            ctx.guild.id,
            limit,
        )
        self.cfg_invalidate(ctx.guild.id)
        await ctx.approve(
            await ctx.tr("config.boosterrole.share_limit_set", limit=limit)
            if limit
            else await ctx.tr("config.boosterrole.share_limit_removed")
        )

    @boosterrole_share.command(
        name="add",
        brief="@wanderer",
        description="Share your booster role with a member.",
    )
    async def boosterrole_share_add(
        self,
        ctx: Context,
        user: discord.Member,
    ):
        config = await self._br_config(ctx.guild.id)
        if not config or not config["share_enabled"]:
            return await ctx.error(await ctx.tr("config.boosterrole.share_not_enabled"))

        row = await self.bot.db.fetchrow(
            "SELECT role_id FROM boosterrole.roles WHERE guild_id = $1 AND user_id = $2",
            ctx.guild.id,
            ctx.author.id,
        )
        if not row:
            return await ctx.error(await ctx.tr("config.boosterrole.no_role"))

        if config["share_limit"]:
            count = await self.bot.db.fetchval(
                "SELECT COUNT(*) FROM boosterrole.shared_members WHERE guild_id = $1 AND owner_id = $2",
                ctx.guild.id,
                ctx.author.id,
            )
            if count >= config["share_limit"]:
                return await ctx.error(
                    await ctx.tr(
                        "config.boosterrole.share_limit_reached", limit=config["share_limit"]
                    )
                )

        await self.bot.db.execute(
            "INSERT INTO boosterrole.shared_members (guild_id, owner_id, user_id) VALUES ($1, $2, $3) ON CONFLICT DO NOTHING",
            ctx.guild.id,
            ctx.author.id,
            user.id,
        )

        role = ctx.guild.get_role(row["role_id"])
        if role and role.is_assignable() and not role.permissions.administrator:
            try:
                await user.add_roles(role, reason=f"Boosterrole shared by {ctx.author}")
            except discord.Forbidden:
                pass

        await ctx.approve(await ctx.tr("config.boosterrole.share_added", user=user.mention))

    @boosterrole_share.command(
        name="remove",
        brief="@wanderer",
        description="Stop sharing your booster role with a member.",
    )
    async def boosterrole_share_remove(
        self,
        ctx: Context,
        user: discord.Member,
    ):
        row = await self.bot.db.fetchrow(
            "SELECT role_id FROM boosterrole.roles WHERE guild_id = $1 AND user_id = $2",
            ctx.guild.id,
            ctx.author.id,
        )
        if not row:
            return await ctx.error(await ctx.tr("config.boosterrole.no_role"))

        result = await self.bot.db.execute(
            "DELETE FROM boosterrole.shared_members WHERE guild_id = $1 AND owner_id = $2 AND user_id = $3",
            ctx.guild.id,
            ctx.author.id,
            user.id,
        )
        if result == "DELETE 0":
            return await ctx.error(
                await ctx.tr("config.boosterrole.share_not_found", user=user.mention)
            )

        role = ctx.guild.get_role(row["role_id"])
        if role and role in user.roles:
            try:
                await user.remove_roles(role, reason=f"Boosterrole share removed by {ctx.author}")
            except discord.Forbidden:
                pass

        await ctx.approve(await ctx.tr("config.boosterrole.share_removed", user=user.mention))

    @boosterrole_share.command(
        name="list",
        description="List all members you're sharing your booster role with.",
    )
    async def boosterrole_share_list(
        self,
        ctx: Context,
    ):
        rows = await self.bot.db.fetch(
            "SELECT user_id FROM boosterrole.shared_members WHERE guild_id = $1 AND owner_id = $2",
            ctx.guild.id,
            ctx.author.id,
        )
        if not rows:
            return await ctx.error(await ctx.tr("config.boosterrole.share_list_empty"))

        entries = [
            m.mention if (m := ctx.guild.get_member(r["user_id"])) else f"<@{r['user_id']}>"
            for r in rows
        ]
        title = await ctx.tr("config.boosterrole.share_list_title")
        pages = [
            discord.Embed(title=title, description="\n".join(chunk), color=COLORS.NEUTRAL)
            for chunk in as_chunks(entries, 10)
        ]
        await Paginator(ctx, entries=pages).start()
