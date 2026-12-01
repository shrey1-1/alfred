# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

import io
from contextlib import suppress
from typing import TYPE_CHECKING, Optional

import discord
from discord import (
    ButtonStyle,
    Embed,
    HTTPException,
    Member,
    SelectOption,
    ui,
)
from discord.utils import format_dt
from discord.ext import commands
from discord.ext.commands import (
    BucketType,
    Cog,
    CommandError,
    command,
    cooldown,
    group,
)

from bot.slug.compat import log
from bot.slug.compat import Context
from bot.slug.compat import resolve_locale, tr
from bot.slug.compat import COLORS

from cogs.family import helpers as fh

if TYPE_CHECKING:
    from bot.slug.compat import Slug


_PROPOSAL_TIMEOUT = 120
_PROPOSE_LOCKS: set[tuple[int, int]] = set()


class _ProposalView(ui.View):
    def __init__(
        self,
        *,
        bot: "Slug",
        proposer_id: int,
        target_id: int,
        kind: str,
        accept_label: Optional[str] = None,
        decline_label: Optional[str] = None,
    ) -> None:
        super().__init__(timeout=_PROPOSAL_TIMEOUT)
        self.bot = bot
        self.proposer_id = proposer_id
        self.target_id = target_id
        self.kind = kind
        self.outcome: Optional[str] = None
        if accept_label:
            self.accept.label = accept_label
        if decline_label:
            self.decline.label = decline_label

    async def interaction_check(
        self,
        interaction: discord.Interaction,
    ) -> bool:
        if interaction.user.id == self.target_id:
            return True
        locale = await resolve_locale(
            self.bot,
            user_id=interaction.user.id,
            guild_id=interaction.guild.id if interaction.guild else None,
        )
        key = (
            "cogs.family.proposal_view.interaction_check_proposer"
            if interaction.user.id == self.proposer_id
            else "cogs.family.proposal_view.interaction_check_other"
        )
        message = await tr(key, locale=locale)
        try:
            if interaction.response.is_done():
                await interaction.followup.send(message, ephemeral=True)
            else:
                await interaction.response.send_message(message, ephemeral=True)
        except discord.HTTPException:
            pass
        return False

    @ui.button(label="Accept", style=ButtonStyle.success)
    async def accept(
        self,
        interaction: discord.Interaction,
        button: ui.Button,
    ) -> None:
        self.outcome = "accept"
        for child in self.children:
            child.disabled = True
        await interaction.response.edit_message(view=self)
        self.stop()

    @ui.button(label="Decline", style=ButtonStyle.danger)
    async def decline(
        self,
        interaction: discord.Interaction,
        button: ui.Button,
    ) -> None:
        self.outcome = "decline"
        for child in self.children:
            child.disabled = True
        await interaction.response.edit_message(view=self)
        self.stop()


class _PickView(ui.View):
    def __init__(
        self,
        *,
        bot: "Slug",
        invoker_id: int,
        options: list[tuple[int, str]],
        placeholder: str,
    ) -> None:
        super().__init__(timeout=60)
        self.bot = bot
        self.invoker_id = invoker_id
        self.choice: Optional[int] = None
        select = ui.Select(
            placeholder=placeholder,
            min_values=1,
            max_values=1,
            options=[SelectOption(label=name[:100], value=str(uid)) for uid, name in options[:25]],
        )
        select.callback = self._on_pick
        self._select = select
        self.add_item(select)

    async def interaction_check(
        self,
        interaction: discord.Interaction,
    ) -> bool:
        if interaction.user.id != self.invoker_id:
            locale = await resolve_locale(
                self.bot,
                user_id=interaction.user.id,
                guild_id=interaction.guild.id if interaction.guild else None,
            )
            message = await tr("cogs.family.pick_view.interaction_check", locale=locale)
            try:
                if interaction.response.is_done():
                    await interaction.followup.send(message, ephemeral=True)
                else:
                    await interaction.response.send_message(message, ephemeral=True)
            except discord.HTTPException:
                pass
            return False
        return True

    async def _on_pick(
        self,
        interaction: discord.Interaction,
    ) -> None:
        self.choice = int(self._select.values[0])
        self._select.disabled = True
        await interaction.response.edit_message(view=self)
        self.stop()


class Family(
    Cog,
    name="Family",
):
    """Marriage and family relationships."""

    def __init__(
        self,
        bot: "Slug",
    ) -> None:
        self.bot = bot

    async def _name_lookup(
        self,
        user_id: int,
    ) -> str:
        user = self.bot.get_user(user_id)
        if user is None:
            with suppress(HTTPException):
                user = await self.bot.fetch_user(user_id)
        if user is None:
            return f"user {user_id}"
        return user.display_name or user.name

    async def _scope(
        self,
        ctx: Context,
    ) -> int:
        return await fh.scope_id(self.bot, ctx.guild.id if ctx.guild else None)

    async def _validate_target(
        self,
        ctx: Context,
        target: Member,
    ) -> Optional[str]:
        if target.id == ctx.author.id:
            return await ctx.tr("cogs.family.propose.validate_self")
        if target.bot:
            return await ctx.tr("cogs.family.propose.validate_bot")
        return None

    async def _run_proposal(
        self,
        ctx: Context,
        target: Member,
        kind: str,
        prompt: str,
    ) -> Optional[bool]:
        lock_key = (
            min(ctx.author.id, target.id),
            max(ctx.author.id, target.id),
        )
        if lock_key in _PROPOSE_LOCKS:
            await ctx.warn(await ctx.tr("cogs.family.propose.pending_proposal"))
            return None
        _PROPOSE_LOCKS.add(lock_key)
        try:
            view = _ProposalView(
                bot=self.bot,
                proposer_id=ctx.author.id,
                target_id=target.id,
                kind=kind,
                accept_label=await ctx.tr("cogs.family.proposal_view.accept_label"),
                decline_label=await ctx.tr("cogs.family.proposal_view.decline_label"),
            )
            embed = Embed(
                description=prompt,
                color=COLORS.NEUTRAL,
            )
            embed.set_footer(
                text=await ctx.tr(
                    "cogs.family.proposal.footer",
                    seconds=_PROPOSAL_TIMEOUT,
                    target=str(target),
                )
            )
            await ctx.send(
                content=target.mention,
                embed=embed,
                view=view,
            )
            await view.wait()
            if view.outcome == "accept":
                return True
            if view.outcome == "decline":
                await ctx.send(
                    embed=Embed(
                        description=await ctx.tr(
                            "cogs.family.proposal.declined",
                            target=target.mention,
                        ),
                        color=COLORS.WARN,
                    )
                )
                return False
            await ctx.send(
                embed=Embed(
                    description=await ctx.tr("cogs.family.proposal.expired"),
                    color=COLORS.WARN,
                )
            )
            return False
        finally:
            _PROPOSE_LOCKS.discard(lock_key)

    @command(
        name="propose",
        aliases=["marry"],
        description="Propose marriage to another user.",
        brief="@wanderer",
    )
    @cooldown(1, 10, BucketType.user)
    async def propose(
        self,
        ctx: Context,
        target: Member,
    ) -> None:
        err = await self._validate_target(ctx, target)
        if err:
            return await ctx.warn(err)

        scope = await self._scope(ctx)
        cfg = await fh.get_config(self.bot, ctx.guild.id if ctx.guild else 0)

        existing = await fh.get_partners(self.bot, ctx.author.id, scope)
        if target.id in existing:
            return await ctx.warn(
                await ctx.tr(
                    "cogs.family.propose.already_married",
                    target=target.mention,
                )
            )
        if len(existing) >= int(cfg["max_partners"]):
            return await ctx.warn(
                await ctx.tr(
                    "cogs.family.propose.partner_cap",
                    max_partners=cfg["max_partners"],
                )
            )

        target_partners = await fh.get_partners(self.bot, target.id, scope)
        if len(target_partners) >= int(cfg["max_partners"]):
            return await ctx.warn(
                await ctx.tr(
                    "cogs.family.propose.target_partner_cap",
                    target=target.mention,
                )
            )

        accepted = await self._run_proposal(
            ctx,
            target,
            kind="marry",
            prompt=await ctx.tr(
                "cogs.family.propose.prompt",
                target=target.mention,
                author=str(ctx.author),
            ),
        )
        if not accepted:
            return

        if not await fh.add_partnership(
            self.bot, ctx.author.id, target.id, scope, max_partners=int(cfg["max_partners"])
        ):
            return await ctx.warn(
                "That's no longer possible: something changed while the proposal was open."
            )
        await ctx.send(
            embed=Embed(
                description=await ctx.tr(
                    "cogs.family.propose.success",
                    author=ctx.author.mention,
                    target=target.mention,
                ),
                color=COLORS.APPROVE,
            )
        )

    @command(
        name="divorce",
        description="Divorce one of your partners.",
        brief="@wanderer",
    )
    @cooldown(1, 10, BucketType.user)
    async def divorce(
        self,
        ctx: Context,
        target: Optional[Member] = None,
    ) -> None:
        scope = await self._scope(ctx)
        partners = await fh.get_partners(self.bot, ctx.author.id, scope)
        if not partners:
            return await ctx.warn(await ctx.tr("cogs.family.divorce.no_partners"))

        if target is not None:
            if target.id not in partners:
                return await ctx.warn(
                    await ctx.tr(
                        "cogs.family.divorce.not_married_to",
                        target=target.mention,
                    )
                )
            if not await ctx.prompt(
                await ctx.tr("cogs.family.divorce.confirm", target=target.mention), user=ctx.author
            ):
                return
            await fh.remove_partnership(self.bot, ctx.author.id, target.id, scope)
            return await ctx.approve(
                await ctx.tr(
                    "cogs.family.divorce.single_success",
                    target=target.mention,
                )
            )

        if len(partners) == 1:
            other = partners[0]
            if not await ctx.prompt(
                await ctx.tr("cogs.family.divorce.confirm", target=f"<@{other}>"), user=ctx.author
            ):
                return
            await fh.remove_partnership(self.bot, ctx.author.id, other, scope)
            return await ctx.approve(
                await ctx.tr(
                    "cogs.family.divorce.single_success",
                    target=f"<@{other}>",
                )
            )

        names = [(uid, await self._name_lookup(uid)) for uid in partners]
        view = _PickView(
            bot=self.bot,
            invoker_id=ctx.author.id,
            options=names,
            placeholder=await ctx.tr("cogs.family.divorce.pick_placeholder"),
        )
        await ctx.send(
            embed=Embed(
                description=await ctx.tr("cogs.family.divorce.pick_description"),
                color=COLORS.NEUTRAL,
            ),
            view=view,
        )
        await view.wait()
        if view.choice is None:
            return
        if not await ctx.prompt(
            await ctx.tr("cogs.family.divorce.confirm", target=f"<@{view.choice}>"), user=ctx.author
        ):
            return
        await fh.remove_partnership(self.bot, ctx.author.id, view.choice, scope)
        await ctx.send(
            embed=Embed(
                description=await ctx.tr(
                    "cogs.family.divorce.multiple_success",
                    choice=f"<@{view.choice}>",
                ),
                color=COLORS.APPROVE,
            )
        )

    @command(
        name="adopt",
        description="Adopt another user as your child.",
        brief="@wanderer",
    )
    @cooldown(1, 10, BucketType.user)
    async def adopt(
        self,
        ctx: Context,
        target: Member,
    ) -> None:
        err = await self._validate_target(ctx, target)
        if err:
            return await ctx.warn(err)

        if target.id == 1232564006317981696:
            return await ctx.warn(
                "Bro thinks supremacy is up for adoption, You can't claim what already stands above you- Know your place"
            )
        if target.id == 1117553916075331656:
            return await ctx.warn("No, you can't adopt him.")

        scope = await self._scope(ctx)
        cfg = await fh.get_config(self.bot, ctx.guild.id if ctx.guild else 0)
        existing_parent = await fh.get_parent(self.bot, target.id, scope)
        if existing_parent is not None:
            return await ctx.warn(
                await ctx.tr(
                    "cogs.family.adopt.target_has_parent",
                    target=target.mention,
                )
            )

        if await fh.is_ancestor_of(self.bot, target.id, ctx.author.id, scope):
            return await ctx.warn(await ctx.tr("cogs.family.family_cycle_error"))

        children = await fh.get_children(self.bot, ctx.author.id, scope)
        if len(children) >= int(cfg["max_children"]):
            return await ctx.warn(
                await ctx.tr(
                    "cogs.family.children_cap",
                    max_children=cfg["max_children"],
                )
            )

        accepted = await self._run_proposal(
            ctx,
            target,
            kind="adopt",
            prompt=await ctx.tr(
                "cogs.family.adopt.prompt",
                target=target.mention,
                author=str(ctx.author),
            ),
        )
        if not accepted:
            return

        if not await fh.add_parentage(
            self.bot, ctx.author.id, target.id, scope, max_children=int(cfg["max_children"])
        ):
            return await ctx.warn(
                "That's no longer possible: something changed while the proposal was open."
            )
        await ctx.send(
            embed=Embed(
                description=await ctx.tr(
                    "cogs.family.adopt.success",
                    author=ctx.author.mention,
                    target=target.mention,
                ),
                color=COLORS.APPROVE,
            )
        )

    @command(
        name="makeparent",
        description="Ask another user to be your parent.",
        brief="@wanderer",
    )
    @cooldown(1, 10, BucketType.user)
    async def makeparent(
        self,
        ctx: Context,
        target: Member,
    ) -> None:
        err = await self._validate_target(ctx, target)
        if err:
            return await ctx.warn(err)

        scope = await self._scope(ctx)
        cfg = await fh.get_config(self.bot, ctx.guild.id if ctx.guild else 0)

        existing_parent = await fh.get_parent(self.bot, ctx.author.id, scope)
        if existing_parent is not None:
            return await ctx.warn(await ctx.tr("cogs.family.makeparent.already_has_parent"))

        if await fh.is_ancestor_of(self.bot, ctx.author.id, target.id, scope):
            return await ctx.warn(await ctx.tr("cogs.family.makeparent.cycle_error"))

        target_children = await fh.get_children(self.bot, target.id, scope)
        if len(target_children) >= int(cfg["max_children"]):
            return await ctx.warn(
                await ctx.tr(
                    "cogs.family.makeparent.target_children_cap",
                    target=target.mention,
                )
            )

        accepted = await self._run_proposal(
            ctx,
            target,
            kind="makeparent",
            prompt=await ctx.tr(
                "cogs.family.makeparent.prompt",
                target=target.mention,
                author=str(ctx.author),
            ),
        )
        if not accepted:
            return

        if not await fh.add_parentage(
            self.bot, target.id, ctx.author.id, scope, max_children=int(cfg["max_children"])
        ):
            return await ctx.warn(
                "That's no longer possible: something changed while the proposal was open."
            )
        await ctx.send(
            embed=Embed(
                description=await ctx.tr(
                    "cogs.family.makeparent.success",
                    target=target.mention,
                    author=ctx.author.mention,
                ),
                color=COLORS.APPROVE,
            )
        )

    @command(
        name="disown",
        description="Disown one of your children.",
        brief="@wanderer",
    )
    @cooldown(1, 10, BucketType.user)
    async def disown(
        self,
        ctx: Context,
        target: Optional[Member] = None,
    ) -> None:
        scope = await self._scope(ctx)
        children = await fh.get_children(self.bot, ctx.author.id, scope)
        if not children:
            return await ctx.warn(await ctx.tr("cogs.family.disown.no_children"))

        if target is not None:
            if target.id not in children:
                return await ctx.warn(
                    await ctx.tr(
                        "cogs.family.disown.not_child",
                        target=target.mention,
                    )
                )
            await fh.remove_parentage(self.bot, ctx.author.id, target.id, scope)
            return await ctx.approve(
                await ctx.tr(
                    "cogs.family.disown.single_success",
                    target=target.mention,
                )
            )

        if len(children) == 1:
            child = children[0]
            await fh.remove_parentage(self.bot, ctx.author.id, child, scope)
            return await ctx.approve(
                await ctx.tr(
                    "cogs.family.disown.single_success",
                    target=f"<@{child}>",
                )
            )

        names = [(uid, await self._name_lookup(uid)) for uid in children]
        view = _PickView(
            bot=self.bot,
            invoker_id=ctx.author.id,
            options=names,
            placeholder=await ctx.tr("cogs.family.disown.pick_placeholder"),
        )
        await ctx.send(
            embed=Embed(
                description=await ctx.tr("cogs.family.disown.pick_description"),
                color=COLORS.NEUTRAL,
            ),
            view=view,
        )
        await view.wait()
        if view.choice is None:
            return
        await fh.remove_parentage(self.bot, ctx.author.id, view.choice, scope)
        await ctx.send(
            embed=Embed(
                description=await ctx.tr(
                    "cogs.family.disown.multiple_success",
                    choice=f"<@{view.choice}>",
                ),
                color=COLORS.APPROVE,
            )
        )

    @command(
        name="emancipate",
        aliases=["runaway"],
        description="Remove your parent.",
    )
    @cooldown(1, 10, BucketType.user)
    async def emancipate(
        self,
        ctx: Context,
    ) -> None:
        scope = await self._scope(ctx)
        removed = await fh.remove_parent_of(self.bot, ctx.author.id, scope)
        if removed is None:
            return await ctx.warn(await ctx.tr("cogs.family.emancipate.no_parent"))
        await ctx.approve(
            await ctx.tr(
                "cogs.family.emancipate.success",
                removed=f"<@{removed}>",
            )
        )

    @command(
        name="partner",
        aliases=["partners", "spouse"],
        description="Show a user's partner(s).",
        brief="@wanderer",
    )
    @cooldown(1, 5, BucketType.user)
    async def partner(
        self,
        ctx: Context,
        target: Optional[Member] = None,
    ) -> None:
        target = target or ctx.author
        scope = await self._scope(ctx)
        partners = await fh.get_partners_since(self.bot, target.id, scope)
        if not partners:
            if target != ctx.author:
                return await ctx.neutral(
                    await ctx.tr(
                        "cogs.family.partner.no_partners_other",
                        target=target.mention,
                    )
                )
            return await ctx.neutral(await ctx.tr("cogs.family.partner.no_partners_self"))
        entries = []
        for uid, since in partners:
            if since is None:
                entries.append(f"<@{uid}>")
                continue
            entries.append(
                await ctx.tr(
                    "cogs.family.partner.entry",
                    mention=f"<@{uid}>",
                    since=format_dt(since, "D"),
                    duration=format_dt(since, "R"),
                )
            )
        await ctx.send(
            embed=Embed(
                description=await ctx.tr(
                    "cogs.family.partner.list",
                    target=target.mention,
                    mentions="\n".join(entries),
                ),
                color=COLORS.NEUTRAL,
            )
        )

    @command(
        name="parent",
        description="Show a user's parent.",
        brief="@wanderer",
    )
    @cooldown(1, 5, BucketType.user)
    async def parent_cmd(
        self,
        ctx: Context,
        target: Optional[Member] = None,
    ) -> None:
        target = target or ctx.author
        scope = await self._scope(ctx)
        parent_id = await fh.get_parent(self.bot, target.id, scope)
        if parent_id is None:
            if target != ctx.author:
                return await ctx.neutral(
                    await ctx.tr(
                        "cogs.family.parent.no_parent_other",
                        target=target.mention,
                    )
                )
            return await ctx.neutral(await ctx.tr("cogs.family.parent.no_parent_self"))
        await ctx.send(
            embed=Embed(
                description=await ctx.tr(
                    "cogs.family.parent.show",
                    target=target.mention,
                    parent=f"<@{parent_id}>",
                ),
                color=COLORS.NEUTRAL,
            )
        )

    @command(
        name="children",
        aliases=["kids"],
        description="Show a user's children.",
        brief="@wanderer",
    )
    @cooldown(1, 5, BucketType.user)
    async def children_cmd(
        self,
        ctx: Context,
        target: Optional[Member] = None,
    ) -> None:
        target = target or ctx.author
        scope = await self._scope(ctx)
        children = await fh.get_children(self.bot, target.id, scope)
        if not children:
            if target != ctx.author:
                return await ctx.neutral(
                    await ctx.tr(
                        "cogs.family.children.no_children_other",
                        target=target.mention,
                    )
                )
            return await ctx.neutral(await ctx.tr("cogs.family.children.no_children_self"))
        mentions = ", ".join(f"<@{uid}>" for uid in children)
        await ctx.send(
            embed=Embed(
                description=await ctx.tr(
                    "cogs.family.children.list",
                    target=target.mention,
                    mentions=mentions,
                ),
                color=COLORS.NEUTRAL,
            )
        )

    @command(
        name="relationship",
        aliases=["relation"],
        description="Show how two users are related.",
        brief="@wanderer [@wand]",
    )
    @cooldown(1, 5, BucketType.user)
    async def relationship(
        self,
        ctx: Context,
        first: Member,
        second: Optional[Member] = None,
    ) -> None:
        if second is None:
            a, b = ctx.author, first
        else:
            a, b = first, second
        if a.id == b.id:
            return await ctx.warn(await ctx.tr("cogs.family.relationship.same_user"))
        scope = await self._scope(ctx)
        label = await fh.relationship_label(self.bot, a.id, b.id, scope)
        if label is None:
            return await ctx.neutral(
                await ctx.tr(
                    "cogs.family.relationship.unrelated",
                    a=a.mention,
                    b=b.mention,
                )
            )
        await ctx.send(
            embed=Embed(
                description=await ctx.tr(
                    "cogs.family.relationship.show",
                    b=b.mention,
                    a=a.mention,
                    label=label,
                ),
                color=COLORS.NEUTRAL,
            )
        )

    @command(
        name="gender",
        description="Set your gender so family relationships show as mother/father, son/daughter, etc. Optional.",
        brief="male",
    )
    @cooldown(1, 5, BucketType.user)
    async def gender(
        self,
        ctx: Context,
        gender: Optional[str] = None,
    ) -> None:
        if gender is None:
            current = await fh.get_gender(self.bot, ctx.author.id)
            if not current:
                return await ctx.neutral(await ctx.tr("cogs.family.gender.unset"))
            return await ctx.neutral(await ctx.tr("cogs.family.gender.current", gender=current))

        g = gender.lower()
        if g in ("none", "unset", "clear", "remove"):
            await fh.set_gender(self.bot, ctx.author.id, None)
            return await ctx.approve(await ctx.tr("cogs.family.gender.cleared"))
        aliases = {
            "male": "male",
            "m": "male",
            "man": "male",
            "boy": "male",
            "female": "female",
            "f": "female",
            "woman": "female",
            "girl": "female",
        }
        resolved = aliases.get(g)
        if resolved is None:
            return await ctx.warn(await ctx.tr("cogs.family.gender.invalid"))
        await fh.set_gender(self.bot, ctx.author.id, resolved)
        return await ctx.approve(await ctx.tr("cogs.family.gender.set", gender=resolved))

    @command(
        name="familysize",
        aliases=["famsize"],
        description="How many people are in a user's family tree.",
        brief="@wanderer",
    )
    @cooldown(1, 5, BucketType.user)
    async def familysize(
        self,
        ctx: Context,
        target: Optional[Member] = None,
    ) -> None:
        target = target or ctx.author
        scope = await self._scope(ctx)
        size = await fh.family_size(self.bot, target.id, scope)
        await ctx.send(
            embed=Embed(
                description=await ctx.tr(
                    "cogs.family.familysize.count",
                    target=target.mention,
                    size=size,
                ),
                color=COLORS.NEUTRAL,
            )
        )

    async def _send_tree(
        self,
        ctx: Context,
        target: Member,
        *,
        blood_only: bool,
    ) -> None:
        scope = await self._scope(ctx)
        size = await fh.family_size(
            self.bot,
            target.id,
            scope,
            blood_only=blood_only,
        )
        if size <= 1:
            return await ctx.neutral(
                await ctx.tr(
                    "cogs.family.tree.no_tree",
                    target=target.mention,
                )
            )

        png = await fh.render_tree_image(
            self.bot,
            target.id,
            scope,
            self._name_lookup,
            blood_only=blood_only,
        )
        if png:
            buf = io.BytesIO(png)
            return await ctx.send(
                file=discord.File(buf, filename="tree.png"),
            )

        text = await fh.text_tree(
            self.bot,
            target.id,
            scope,
            self._name_lookup,
            blood_only=blood_only,
        )
        if not text.strip():
            return await ctx.neutral(
                await ctx.tr(
                    "cogs.family.tree.no_tree",
                    target=target.mention,
                )
            )
        await ctx.send(f"```\n{text}\n```")

    @command(
        name="tree",
        description="Show a user's blood-relative family tree.",
        brief="@wanderer",
    )
    @cooldown(1, 30, BucketType.user)
    async def tree(
        self,
        ctx: Context,
        target: Optional[Member] = None,
    ) -> None:
        await self._send_tree(ctx, target or ctx.author, blood_only=True)

    @command(
        name="stupidtree",
        aliases=["fulltree"],
        description="Show a user's full family tree (blood + non-blood).",
        brief="@wanderer",
    )
    @cooldown(1, 30, BucketType.user)
    async def stupidtree(
        self,
        ctx: Context,
        target: Optional[Member] = None,
    ) -> None:
        await self._send_tree(ctx, target or ctx.author, blood_only=False)

    @command(
        name="treefile",
        description="Export a family tree",
        brief="@wanderer",
    )
    @cooldown(1, 60, BucketType.user)
    async def treefile(
        self,
        ctx: Context,
        target: Optional[Member] = None,
    ) -> None:
        target = target or ctx.author
        scope = await self._scope(ctx)
        text = await fh.gedcom_for(
            self.bot,
            target.id,
            scope,
            self._name_lookup,
        )
        buf = io.BytesIO(text.encode("utf-8"))
        await ctx.send(
            file=discord.File(buf, filename=f"{target.id}_family.ged"),
        )
