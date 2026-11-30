# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Adapted to Alfred through .compat.
# ruff: noqa: F403, F405, E501, F401, UP007, UP035, UP045, B904, B006, B008, E731, E741, F841, B007, UP006, E722
from __future__ import annotations

from contextlib import suppress

from bot.slug.compat import *


class RoleMixin(MixinMeta):
    @group(
        aliases=["r"],
        invoke_without_command=True,
        brief="@wanderer @mod",
        description="Add or remove a role from a member.",
    )
    @FakePerms("manage_roles")
    async def role(
        self,
        ctx: Context,
        member: Annotated[
            Member,
            ActionableMember(
                allow_author=True,
            ),
        ],
        *,
        role: ValidRole(
            check_dangerous=False,
        ),
    ) -> Message:
        if await is_immune(self.bot, ctx, member):
            return

        if role in member.roles:
            return await ctx.invoke(self.role_remove, member=member, role=role)

        role = await ValidRole().convert(
            ctx,
            str(role.id),
        )
        return await ctx.invoke(self.role_add, member=member, role=role)

    @role.command(
        name="add",
        aliases=["grant"],
        brief="@wanderer @admin",
        description="Add a role to a member.",
    )
    @FakePerms("manage_roles")
    async def role_add(
        self,
        ctx: Context,
        member: Annotated[
            Member,
            ActionableMember(
                allow_author=True,
            ),
        ],
        *,
        role: ValidRole,
    ) -> Message:

        if role in member.roles:
            return await ctx.warn(
                await ctx.tr("cogs.mod.role.already_has", member=member.mention, role=role.mention)
            )

        if await is_immune(self.bot, ctx, member):
            return

        reason = f"Added role {role.name} ({role.id})"
        await log_case(self.bot, ctx.guild.id, ctx.author.id, member.id, "role_add", reason)

        reason = f"Added by {ctx.author.name} ({ctx.author.id})"

        await member.add_roles(role, reason=reason)
        return await ctx.approve(
            await ctx.tr("cogs.mod.role.added", role=role.mention, member=member.mention)
        )

    @role.command(
        name="remove",
        aliases=["rm"],
        brief="@wanderer @fam",
        description="Remove a role from a member.",
    )
    @FakePerms("manage_roles")
    async def role_remove(
        self,
        ctx: Context,
        member: Annotated[
            Member,
            ActionableMember(
                allow_author=True,
            ),
        ],
        *,
        role: ValidRole(
            check_dangerous=False,
        ),
    ) -> Message:

        if role not in member.roles:
            return await ctx.warn(
                await ctx.tr(
                    "cogs.mod.role.does_not_have", member=member.mention, role=role.mention
                )
            )

        if await is_immune(self.bot, ctx, member):
            return

        reason = f"Removed role {role.name} ({role.id})"
        await log_case(self.bot, ctx.guild.id, ctx.author.id, member.id, "role_remove", reason)

        reason = f"Removed by {ctx.author.name} ({ctx.author.id})"
        await member.remove_roles(role, reason=reason)
        await self.bot.db.execute(
            "DELETE FROM mod.temprole WHERE guild_id = $1 AND user_id = $2 AND role_id = $3",
            ctx.guild.id,
            member.id,
            role.id,
        )
        return await ctx.approve(
            await ctx.tr("cogs.mod.role.removed", role=role.mention, member=member.mention)
        )

    @role.command(
        name="restore",
        aliases=["re"],
        brief="@wanderer",
        description="Restore a member's previous roles.",
    )
    @FakePerms("manage_roles")
    async def role_restore(
        self,
        ctx: Context,
        member: Annotated[
            Member,
            ActionableMember,
        ],
    ) -> Message:
        # Alfred: saved in Postgres by members.py when they left; kept 24 hours.
        role_ids = await self.bot.db.fetchval(
            """DELETE FROM role_restore WHERE guild_id = $1 AND user_id = $2
               RETURNING CASE WHEN saved_at > now() - interval '24 hours' THEN roles END""",
            ctx.guild.id,
            member.id,
        )
        if not role_ids:
            return await ctx.warn(
                await ctx.tr("cogs.mod.role.restore.no_saved", member=member.mention)
            )

        async def assignable(role) -> bool:
            try:
                await SafeRole().check(ctx, role)  # raises for roles the author can't give
            except commands.BadArgument:
                return False
            return True

        roles = [
            role
            for role_id in role_ids
            if (role := ctx.guild.get_role(role_id)) is not None
            and role.is_assignable()
            and role not in member.roles
            and await assignable(role)
        ]
        if not roles:
            return await ctx.warn(
                await ctx.tr("cogs.mod.role.restore.no_restorable", member=member.mention)
            )

        reason = f"Restored {len(roles)} roles"
        await log_case(self.bot, ctx.guild.id, ctx.author.id, member.id, "role_restore", reason)

        await member.add_roles(
            *roles,
            reason=f"Restoration of previous roles by {ctx.author.name} ({ctx.author.id})",
        )
        return await ctx.approve(
            await ctx.tr(
                "cogs.mod.role.restore.restored",
                roles=human_join([role.mention for role in roles], final="and"),
                member=member.mention,
            )
        )

    @role.command(
        name="transfer",
        aliases=["move"],
        brief="@from @to",
        description="Transfer all of a member's roles to another member.",
    )
    @FakePerms("manage_roles")
    async def role_transfer(
        self,
        ctx: Context,
        source: Annotated[
            Member,
            ActionableMember,
        ],
        target: Annotated[
            Member,
            ActionableMember(
                allow_author=True,
            ),
        ],
    ) -> Message:
        if source == target:
            return await ctx.warn(await ctx.tr("cogs.mod.role.transfer.same_member"))

        if await is_immune(self.bot, ctx, source):
            return

        if await is_immune(self.bot, ctx, target):
            return

        roles = [
            role
            for role in source.roles
            if not role.is_default() and role.is_assignable() and await SafeRole().check(ctx, role)
        ]
        if not roles:
            return await ctx.warn(
                await ctx.tr("cogs.mod.role.transfer.no_roles", member=source.mention)
            )

        reason = f"Transferred {len(roles)} roles from {source} ({source.id})"
        await log_case(self.bot, ctx.guild.id, ctx.author.id, target.id, "role_transfer", reason)

        reason = (
            f"Role transfer from {source.name} ({source.id}) by {ctx.author.name} ({ctx.author.id})"
        )
        to_add = [role for role in roles if role not in target.roles]
        if to_add:
            with suppress(discord.HTTPException):
                await target.add_roles(*to_add, reason=reason)
        await source.remove_roles(*roles, reason=reason)

        return await ctx.approve(
            await ctx.tr(
                "cogs.mod.role.transfer.transferred",
                count=f"{plural(len(roles), md='`'):role}",
                source=source.mention,
                target=target.mention,
            )
        )

    @role.command(
        name="create", aliases=["make"], brief="#FFFFFF true admin", description="Create a role."
    )
    @FakePerms("manage_roles")
    async def role_create(
        self,
        ctx: Context,
        color: Optional[Color] = None,
        hoist: Optional[bool] = None,
        *,
        name: Range[str, 1, 100],
    ) -> Message:

        if len(ctx.guild.roles) >= 250:
            return await ctx.warn(await ctx.tr("cogs.mod.role.create.limit_reached"))

        reason = f"Created by {ctx.author.name} ({ctx.author.id})"
        role = await ctx.guild.create_role(
            name=name,
            color=color or COLORS.NEUTRAL,
            hoist=hoist or False,
            reason=reason,
        )
        return await ctx.approve(await ctx.tr("cogs.mod.role.create.created", role=role.mention))

    @role.command(name="delete", aliases=["del"], brief="@staff", description="Delete a role.")
    @FakePerms("manage_roles")
    async def role_delete(
        self,
        ctx: Context,
        *,
        role: Annotated[
            Role,
            SafeRole,
        ],
    ) -> Optional[Message]:

        if role.members:
            if not await ctx.prompt(
                title=None,
                description=await ctx.tr(
                    "cogs.mod.role.delete.confirm",
                    role=role.mention,
                    member_count=f"{plural(len(role.members), md='`'):member}",
                ),
                user=ctx.author,
            ):
                return

        await role.delete()
        return await ctx.approve(await ctx.tr("cogs.mod.role.delete.success"))

    @role.command(
        name="color", aliases=["colour"], brief="@fam #FFFFFF", description="Change a role's color."
    )
    @FakePerms("manage_roles")
    async def role_color(
        self,
        ctx: Context,
        role: Annotated[
            Role,
            SafeRole(
                check_integrated=False,
            ),
        ],
        *,
        color: Color,
    ) -> Message:
        reason = f"Changed by {ctx.author.name} ({ctx.author.id})"
        await role.edit(color=color, reason=reason)
        return await ctx.approve(
            await ctx.tr("cogs.mod.role.color.updated", role=role.mention, color=f"`{color}`")
        )

    @role.command(
        name="hoist", brief="@staff", description="Toggle if a role should appear in the sidebar."
    )
    @FakePerms("manage_roles")
    async def role_hoist(
        self,
        ctx: Context,
        *,
        role: Annotated[
            Role,
            SafeRole(
                check_integrated=False,
            ),
        ],
    ) -> Message:
        reason = f"Changed by {ctx.author.name} ({ctx.author.id})"
        await role.edit(hoist=not role.hoist, reason=reason)
        return await ctx.approve(
            await ctx.tr(
                "cogs.mod.role.hoist.updated",
                role=role.mention,
                visibility=("now" if role.hoist else "no longer"),
            )
        )

    @role.command(
        name="mentionable", brief="@own", description="Toggle if a role should be mentionable."
    )
    @FakePerms("manage_roles")
    async def role_mentionable(
        self,
        ctx: Context,
        *,
        role: Annotated[
            Role,
            SafeRole(
                check_integrated=False,
            ),
        ],
    ) -> Message:
        reason = f"Changed by {ctx.author.name} ({ctx.author.id})"
        await role.edit(mentionable=not role.mentionable, reason=reason)
        return await ctx.approve(
            await ctx.tr(
                "cogs.mod.role.mentionable.updated",
                role=role.mention,
                mentionable_status=("now" if role.mentionable else "no longer"),
            )
        )

    @role.command(
        name="icon",
        brief="@wanderer https://example.com/icon.png",
        description="Change a role's icon.",
    )
    @FakePerms("manage_roles")
    async def role_icon(
        self,
        ctx: Context,
        role: Annotated[
            Role,
            SafeRole(
                check_integrated=False,
                check_administrator=False,
            ),
        ],
        icon: PartialEmoji | PartialAttachment | str = parameter(
            default=PartialAttachment.fallback,
        ),
    ) -> Message:

        if ctx.guild.premium_tier < 2:
            return await ctx.warn(await ctx.tr("cogs.mod.role.icon.boost_required"))

        reason = f"Changed by {ctx.author} ({ctx.author.id})"

        if isinstance(icon, str) and icon.lower() in (
            "none",
            "remove",
            "delete",
        ):
            if not role.display_icon:
                return await ctx.warn(await ctx.tr("cogs.mod.role.icon.no_icon", role=role.mention))

            await role.edit(
                display_icon=None,
                reason=reason,
            )

            return await ctx.approve(await ctx.tr("cogs.mod.role.icon.removed", role=role.mention))

        buffer: bytes | str | None = None
        processing: Optional[Message] = None

        try:
            if isinstance(icon, str):
                if icon.startswith("http://") or icon.startswith("https://"):
                    async with self.bot.session.get(icon) as resp:
                        if resp.status != 200:
                            return await ctx.warn(
                                await ctx.tr("cogs.mod.role.icon.download_failed")
                            )

                        buffer = await resp.read()

                    processing = await ctx.neutral(await ctx.tr("cogs.mod.role.icon.converting"))

                    buffer = await convert_image(
                        buffer,
                        "png",
                    )

                    if processing:
                        await processing.delete(delay=0.5)

                    await role.edit(
                        display_icon=buffer,
                        reason=reason,
                    )

                    return await ctx.approve(
                        await ctx.tr(
                            "cogs.mod.role.icon.changed_image", role=role.mention, icon=icon
                        )
                    )

                await role.edit(
                    display_icon=icon,
                    reason=reason,
                )

                return await ctx.approve(
                    await ctx.tr("cogs.mod.role.icon.changed", role=role.mention, value=icon)
                )

            elif isinstance(icon, PartialEmoji):
                buffer = await icon.read()

                processing = await ctx.neutral(await ctx.tr("cogs.mod.role.icon.converting_emoji"))

                buffer = await convert_image(
                    buffer,
                    "png",
                )

            elif isinstance(icon, PartialAttachment):
                if icon.is_gif():
                    processing = await ctx.neutral(
                        await ctx.tr("cogs.mod.role.icon.converting_gif")
                    )

                    buffer = await convert_image(
                        icon.buffer,
                        "png",
                    )

                elif not icon.is_image():
                    return await ctx.warn(await ctx.tr("cogs.mod.role.icon.not_image"))

                else:
                    buffer = await convert_image(
                        icon.buffer,
                        "png",
                    )

            else:
                return await ctx.warn(await ctx.tr("cogs.mod.role.icon.invalid"))

            if processing:
                await processing.delete(delay=0.5)

            await role.edit(
                display_icon=buffer,
                reason=reason,
            )

            if isinstance(icon, PartialAttachment):
                value = f"[**image**]({icon.url})"

            elif isinstance(icon, PartialEmoji):
                value = icon._as_reaction()

            else:
                value = icon

            return await ctx.approve(
                await ctx.tr("cogs.mod.role.icon.changed", role=role.mention, value=value)
            )

        except Exception as error:
            return await ctx.warn(await ctx.tr("cogs.mod.role.icon.failed", error=f"`{error}`"))

    @role.group(
        name="humans",
        invoke_without_command=True,
        max_concurrency=MASS_ROLE_CONCURRENCY,
        brief="@users",
        description="Add a role to all humans.",
    )
    @FakePerms("manage_roles")
    async def role_humans(
        self,
        ctx: Context,
        *,
        role: Annotated[
            Role,
            SafeRole,
        ],
    ) -> Message:
        return await do_mass_role(
            ctx,
            role,
            lambda member: not member.bot,
        )

    @role_humans.command(
        name="remove",
        aliases=["rm"],
        max_concurrency=MASS_ROLE_CONCURRENCY,
        brief="@fam",
        description="Remove a role from all humans.",
    )
    @FakePerms("manage_roles")
    async def role_humans_remove(
        self,
        ctx: Context,
        *,
        role: Annotated[
            Role,
            SafeRole,
        ],
    ) -> Message:
        return await do_mass_role(
            ctx,
            role,
            lambda member: not member.bot,
            action="remove",
        )

    @role.group(
        name="bots",
        invoke_without_command=True,
        max_concurrency=MASS_ROLE_CONCURRENCY,
        brief="@bots",
        description="Add a role to all bots.",
    )
    @FakePerms("manage_roles")
    async def role_bots(
        self,
        ctx: Context,
        *,
        role: Annotated[
            Role,
            SafeRole,
        ],
    ) -> Message:
        return await do_mass_role(
            ctx,
            role,
            lambda member: member.bot,
        )

    @role_bots.command(
        name="remove",
        aliases=["rm"],
        max_concurrency=MASS_ROLE_CONCURRENCY,
        brief="@member",
        description="Remove a role from all bots.",
    )
    @FakePerms("manage_roles")
    async def role_bots_remove(
        self,
        ctx: Context,
        *,
        role: Annotated[
            Role,
            SafeRole,
        ],
    ) -> Message:
        return await do_mass_role(
            ctx,
            role,
            lambda member: member.bot,
            action="remove",
        )

    @role.group(
        name="has",
        aliases=["with", "in"],
        invoke_without_command=True,
        max_concurrency=MASS_ROLE_CONCURRENCY,
        brief="@muted @wanderer",
        description="Add a role to everyone with a role.",
    )
    @FakePerms("manage_roles")
    async def role_has(
        self,
        ctx: Context,
        role: Annotated[
            Role,
            SafeRole(
                check_integrated=False,
            ),
        ],
        *,
        assign_role: Annotated[
            Role,
            SafeRole,
        ],
    ) -> Message:
        return await do_mass_role(
            ctx,
            assign_role,
            lambda member: role in member.roles,
        )

    @role_has.command(
        name="remove",
        aliases=["rm"],
        max_concurrency=MASS_ROLE_CONCURRENCY,
        brief="@muted @user",
        description="Remove a role from everyone with a role.",
    )
    @FakePerms("manage_roles")
    async def role_has_remove(
        self,
        ctx: Context,
        role: Annotated[
            Role,
            SafeRole(
                check_integrated=False,
            ),
        ],
        *,
        remove_role: Annotated[
            Role,
            SafeRole,
        ],
    ) -> Message:
        return await do_mass_role(
            ctx,
            remove_role,
            lambda member: role in member.roles,
            action="remove",
        )

    @role.group(
        name="all",
        invoke_without_command=True,
        max_concurrency=MASS_ROLE_CONCURRENCY,
        brief="@member",
        description="Add a role to all members.",
    )
    @FakePerms("manage_roles")
    async def role_all(
        self,
        ctx: Context,
        *,
        role: Annotated[Role, SafeRole],
    ) -> Message:
        return await do_mass_role(ctx, role, lambda _: True)

    @role_all.command(
        name="remove",
        aliases=["rm"],
        max_concurrency=MASS_ROLE_CONCURRENCY,
        brief="@member",
        description="Remove a role from all members.",
    )
    @FakePerms("manage_roles")
    async def role_all_remove(
        self,
        ctx: Context,
        *,
        role: Annotated[Role, SafeRole],
    ) -> Message:
        return await do_mass_role(ctx, role, lambda _: True, action="remove")

    @role.group(
        name="copy",
        invoke_without_command=True,
        brief="@source @target",
        description="Copy all attributes from one role to another.",
    )
    @FakePerms("manage_roles")
    async def role_copy(
        self,
        ctx: Context,
        source: Annotated[Role, SafeRole(check_integrated=False)],
        target: Annotated[Role, SafeRole(check_integrated=False)],
    ) -> Message:
        await ctx.invoke(self.role_copy_all, source=source, target=target)

    @role_copy.command(
        name="all",
        brief="@source @target",
        description="Copy all attributes (color, name, permissions) from one role to another.",
    )
    @FakePerms("manage_roles")
    async def role_copy_all(
        self,
        ctx: Context,
        source: Annotated[Role, SafeRole(check_integrated=False)],
        target: Annotated[Role, SafeRole(check_integrated=False)],
    ) -> Message:
        reason = f"Role copy by {ctx.author.name} ({ctx.author.id})"
        await target.edit(
            name=source.name,
            color=source.color,
            permissions=granted_permissions(ctx, source),
            hoist=source.hoist,
            mentionable=source.mentionable,
            reason=reason,
        )
        return await ctx.approve(
            await ctx.tr("cogs.mod.role.copy.all", source=source.mention, target=target.mention)
        )

    @role_copy.command(
        name="color",
        aliases=["colour"],
        brief="@source @target",
        description="Copy just the color from one role to another.",
    )
    @FakePerms("manage_roles")
    async def role_copy_color(
        self,
        ctx: Context,
        source: Annotated[Role, SafeRole(check_integrated=False)],
        target: Annotated[Role, SafeRole(check_integrated=False)],
    ) -> Message:
        reason = f"Role copy color by {ctx.author.name} ({ctx.author.id})"
        await target.edit(color=source.color, reason=reason)
        return await ctx.approve(
            await ctx.tr("cogs.mod.role.copy.color", source=source.mention, target=target.mention)
        )

    @role_copy.command(
        name="name",
        brief="@source @target",
        description="Copy just the name from one role to another.",
    )
    @FakePerms("manage_roles")
    async def role_copy_name(
        self,
        ctx: Context,
        source: Annotated[Role, SafeRole(check_integrated=False)],
        target: Annotated[Role, SafeRole(check_integrated=False)],
    ) -> Message:
        reason = f"Role copy name by {ctx.author.name} ({ctx.author.id})"
        await target.edit(name=source.name, reason=reason)
        return await ctx.approve(
            await ctx.tr("cogs.mod.role.copy.name", source=source.mention, target=target.mention)
        )

    @role_copy.command(
        name="permissions",
        aliases=["perms"],
        brief="@source @target",
        description="Copy just the permissions from one role to another.",
    )
    @FakePerms("manage_roles")
    async def role_copy_permissions(
        self,
        ctx: Context,
        source: Annotated[Role, SafeRole(check_integrated=False)],
        target: Annotated[Role, SafeRole(check_integrated=False)],
    ) -> Message:
        reason = f"Role copy permissions by {ctx.author.name} ({ctx.author.id})"
        await target.edit(permissions=granted_permissions(ctx, source), reason=reason)
        return await ctx.approve(
            await ctx.tr(
                "cogs.mod.role.copy.permissions", source=source.mention, target=target.mention
            )
        )

    @role.group(
        name="edit",
        invoke_without_command=True,
        brief="@staff",
        description="Edit a role's attributes.",
    )
    @FakePerms("manage_roles")
    async def role_edit(
        self,
        ctx: Context,
    ) -> Message:
        return await ctx.send_help(ctx.command)

    @role_edit.command(
        name="color",
        aliases=["colour"],
        brief="@staff #FF0000",
        description="Edit a role's color.",
    )
    @FakePerms("manage_roles")
    async def role_edit_color(
        self,
        ctx: Context,
        role: Annotated[Role, SafeRole(check_integrated=False)],
        *,
        color: Color,
    ) -> Message:
        reason = f"Role edit by {ctx.author.name} ({ctx.author.id})"
        await role.edit(color=color, reason=reason)
        return await ctx.approve(
            await ctx.tr("cogs.mod.role.edit.color", role=role.mention, color=f"`{color}`")
        )

    @role_edit.command(
        name="hoist",
        brief="@staff",
        description="Toggle whether a role is displayed separately in the sidebar.",
    )
    @FakePerms("manage_roles")
    async def role_edit_hoist(
        self,
        ctx: Context,
        *,
        role: Annotated[Role, SafeRole(check_integrated=False)],
    ) -> Message:
        reason = f"Role edit by {ctx.author.name} ({ctx.author.id})"
        await role.edit(hoist=not role.hoist, reason=reason)
        return await ctx.approve(
            await ctx.tr(
                "cogs.mod.role.edit.hoist",
                role=role.mention,
                visibility=("now" if role.hoist else "no longer"),
            )
        )
