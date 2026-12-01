# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

from cogs.economy.modules._header import *
from cogs.economy.modules._base import BaseEcoMixin, ConfirmSpendView
from cogs.economy.modules.companies.helpers import (
    COMPANY_CREATE_COST,
    COMPANY_RENAME_COST,
    COMPANY_NAME_MIN,
    COMPANY_NAME_MAX,
    COMPANY_VOTE_PERIOD_SECONDS,
    ROLE_CEO,
    ROLE_OFFICER,
    ROLE_MEMBER,
    role_label,
    is_officer_or_above,
    stage_info,
    next_stage_info,
    effective_cap,
    get_user_company_id,
    get_company_by_id,
    get_company_by_name,
    get_company_for_user,
    list_company_members,
    member_count,
    compute_networth,
    compute_rank,
    list_invites_for_user,
    create_company,
    disband_company,
    add_member,
    remove_member,
    set_role,
    get_member_role,
    deposit_to_vault,
    withdraw_from_vault,
    upgrade_stage,
    submit_vote,
    issue_invite,
    consume_invite,
    list_top_companies,
    build_info_embed,
    build_top_embed,
    CompanyJoinView,
)


class CompaniesMixin(BaseEcoMixin):
    @hybrid_group(
        name="company",
        aliases=["co", "corp"],
        description="Manage your company — create, invite, deposit, upgrade.",
        invoke_without_command=True,
    )
    async def company(
        self,
        ctx: Context,
    ):
        await self._render_info(ctx, name=None)

    @company.command(
        name="info",
        aliases=["view", "show"],
        description="Show a company's info card.",
        brief="WamBam Aura",
    )
    async def company_info(
        self,
        ctx: Context,
        *,
        name: Optional[str] = None,
    ):
        await self._render_info(ctx, name=name)

    async def _render_info(
        self,
        ctx: Context,
        name: Optional[str],
    ):
        db = self.bot.db
        if name:
            company = await get_company_by_name(db, name)
        else:
            company = await get_company_for_user(db, ctx.author.id)
            if company is None:
                em = Embed(color=COLORS.NEUTRAL)
                em.set_author(name=ctx.author.display_name, icon_url=ctx.author.display_avatar.url)
                em.description = await ctx.tr(
                    "cogs.eco.companies.no_company_msg",
                    emoji=EMOJIS.ECONOMY.BUSINESS or "🏢",
                    create_cost=f"{COMPANY_CREATE_COST:,}",
                    arrow_emoji="<:arrow:1473374085613486161>",
                    prefix=ctx.clean_prefix,
                )
                return await ctx.send(embed=em)
        if not company:
            return await ctx.warn(await ctx.tr("cogs.eco.companies.info_not_found", name=name))
        members = await list_company_members(db, company["id"])
        rank = await compute_rank(db, company["id"])
        networth = await compute_networth(db, company["id"])
        em = await build_info_embed(
            ctx,
            company=company,
            rank=rank,
            members=members,
            networth=networth,
            bot=self.bot,
        )
        view = CompanyJoinView(self, ctx, company)
        await ctx.send(embed=em, view=view)

    @company.command(
        name="create",
        description="Found a new company.",
        brief="WamBam Aura",
    )
    async def company_create(
        self,
        ctx: Context,
        *,
        name: str,
    ):
        name = name.strip()
        if len(name) < COMPANY_NAME_MIN or len(name) > COMPANY_NAME_MAX:
            return await ctx.warn(
                await ctx.tr(
                    "cogs.eco.companies.create_invalid_length",
                    min_len=COMPANY_NAME_MIN,
                    max_len=COMPANY_NAME_MAX,
                )
            )
        db = self.bot.db
        if await get_user_company_id(db, ctx.author.id):
            return await ctx.warn(
                await ctx.tr(
                    "cogs.eco.companies.create_already_member",
                    prefix=ctx.clean_prefix,
                )
            )
        if await get_company_by_name(db, name):
            return await ctx.warn(await ctx.tr("cogs.eco.companies.create_name_taken", name=name))

        ok = await self._confirm_spend(
            ctx,
            cost=COMPANY_CREATE_COST,
            title=await ctx.tr("cogs.eco.companies.create_confirm_title", name=name),
            details=await ctx.tr("cogs.eco.companies.create_confirm_details"),
        )
        if not ok:
            return

        if not await remove_currency(db, ctx.author.id, COMPANY_CREATE_COST):
            return await ctx.warn(
                await ctx.tr(
                    "cogs.eco.companies.create_insufficient_funds",
                    cost=fmt_money(COMPANY_CREATE_COST),
                )
            )
        company = await create_company(db, name=name, ceo_id=ctx.author.id)
        if not company:
            await add_currency(db, ctx.author.id, COMPANY_CREATE_COST)
            return await ctx.warn(await ctx.tr("cogs.eco.companies.create_failed"))
        await unlock_achievement(db, ctx.author.id, "first_claim")
        await ctx.approve(
            await ctx.tr(
                "cogs.eco.companies.create_success",
                emoji=EMOJIS.ECONOMY.BUSINESS or "🏢",
                company_name=company["name"],
                prefix=ctx.clean_prefix,
            )
        )

    @company.command(
        name="leave",
        description="Leave your current company.",
    )
    async def company_leave(
        self,
        ctx: Context,
    ):
        db = self.bot.db
        company = await get_company_for_user(db, ctx.author.id)
        if not company:
            return await ctx.warn(await ctx.tr("cogs.eco.companies.leave_not_member"))
        if int(company["ceo_id"]) == ctx.author.id:
            return await ctx.warn(
                await ctx.tr(
                    "cogs.eco.companies.leave_is_ceo",
                    prefix=ctx.clean_prefix,
                )
            )
        ok = await remove_member(db, company["id"], ctx.author.id)
        if not ok:
            return await ctx.warn(await ctx.tr("cogs.eco.companies.leave_failed"))
        await ctx.approve(
            await ctx.tr(
                "cogs.eco.companies.leave_success",
                company_name=company["name"],
            )
        )

    @company.command(
        name="invite",
        description="Invite a user to your company (CEO/officer only).",
        brief="@wanderer",
    )
    async def company_invite(
        self,
        ctx: Context,
        member: discord.Member,
    ):
        if member.bot:
            return await ctx.warn(await ctx.tr("cogs.eco.companies.invite_is_bot"))
        if member.id == ctx.author.id:
            return await ctx.warn(await ctx.tr("cogs.eco.companies.invite_self"))
        db = self.bot.db
        company = await get_company_for_user(db, ctx.author.id)
        if not company:
            return await ctx.warn(await ctx.tr("cogs.eco.companies.leave_not_member"))
        role = await get_member_role(db, company["id"], ctx.author.id)
        if not is_officer_or_above(role):
            return await ctx.warn(await ctx.tr("cogs.eco.companies.invite_no_permission"))
        if await get_user_company_id(db, member.id):
            return await ctx.warn(
                await ctx.tr(
                    "cogs.eco.companies.invite_already_member",
                    member=member,
                )
            )
        cap = effective_cap(company)
        if await member_count(db, company["id"]) >= cap:
            return await ctx.warn(
                await ctx.tr(
                    "cogs.eco.companies.invite_at_cap",
                    prefix=ctx.clean_prefix,
                )
            )
        await ensure_account(db, member.id)
        invite = await issue_invite(
            db,
            company_id=company["id"],
            user_id=member.id,
            invited_by=ctx.author.id,
        )
        if not invite:
            return await ctx.warn(await ctx.tr("cogs.eco.companies.invite_failed"))
        await ctx.approve(
            await ctx.tr(
                "cogs.eco.companies.invite_success",
                emoji=EMOJIS.CONTEXT.ARROW or "📨",
                member_mention=member.mention,
                company_name=company["name"],
                invite_id=invite["id"],
                prefix=ctx.clean_prefix,
            )
        )

    @company.command(
        name="invites",
        description="List your pending company invites.",
    )
    async def company_invites_cmd(
        self,
        ctx: Context,
    ):
        db = self.bot.db
        invites = await list_invites_for_user(db, ctx.author.id)
        if not invites:
            return await ctx.neutral(await ctx.tr("cogs.eco.companies.invites_none"))
        em = Embed(color=COLORS.NEUTRAL)
        em.set_author(
            name=await ctx.tr(
                "cogs.eco.companies.invites_author",
                display_name=ctx.author.display_name,
            )
        )
        lines = []
        for inv in invites:
            ts = inv["sent_at"]
            if ts.tzinfo is None:
                ts = ts.replace(tzinfo=timezone.utc)
            lines.append(
                f"`#{inv['id']}` **{inv['company_name']}** — invited <t:{int(ts.timestamp())}:R> "
                f"by <@{inv['invited_by']}>"
            )
        em.description = "\n".join(lines)
        em.set_footer(
            text=await ctx.tr(
                "cogs.eco.companies.invites_footer",
                prefix=ctx.clean_prefix,
            )
        )
        await ctx.send(embed=em)

    @company.command(
        name="accept",
        description="Accept a company invitation.",
        brief="42",
    )
    async def company_accept(
        self,
        ctx: Context,
        invite_id: int,
    ):
        db = self.bot.db
        if await get_user_company_id(db, ctx.author.id):
            return await ctx.warn(await ctx.tr("cogs.eco.companies.accept_already_member"))
        invite = await consume_invite(db, invite_id, ctx.author.id)
        if not invite:
            return await ctx.warn(await ctx.tr("cogs.eco.companies.accept_invalid_invite"))
        company = await get_company_by_id(db, invite["company_id"])
        if not company:
            return await ctx.warn(await ctx.tr("cogs.eco.companies.accept_company_gone"))
        cap = effective_cap(company)
        if await member_count(db, company["id"]) >= cap:
            return await ctx.warn(await ctx.tr("cogs.eco.companies.accept_at_cap"))
        ok = await add_member(
            db,
            company_id=company["id"],
            user_id=ctx.author.id,
        )
        if not ok:
            return await ctx.warn(await ctx.tr("cogs.eco.companies.accept_failed"))
        await ctx.approve(
            await ctx.tr(
                "cogs.eco.companies.accept_success",
                emoji=EMOJIS.CONTEXT.APPROVE or "🤝",
                company_name=company["name"],
            )
        )

    @company.command(
        name="decline",
        description="Decline a company invitation.",
        brief="42",
    )
    async def company_decline(
        self,
        ctx: Context,
        invite_id: int,
    ):
        db = self.bot.db
        result = await db.execute(
            "DELETE FROM economy.company_invites WHERE id = $1 AND user_id = $2",
            invite_id,
            ctx.author.id,
        )
        if result.endswith(" 0"):
            return await ctx.warn(await ctx.tr("cogs.eco.companies.decline_no_invite"))
        await ctx.approve(await ctx.tr("cogs.eco.companies.decline_success"))

    @company.command(
        name="remove",
        aliases=["kick"],
        description="Remove a member from your company (CEO/officer only).",
    )
    async def company_remove(
        self,
        ctx: Context,
    ):
        db = self.bot.db
        company = await get_company_for_user(db, ctx.author.id)
        if not company:
            return await ctx.warn(await ctx.tr("cogs.eco.companies.leave_not_member"))
        role = await get_member_role(db, company["id"], ctx.author.id)
        if not is_officer_or_above(role):
            return await ctx.warn(await ctx.tr("cogs.eco.companies.remove_no_permission"))

        members = await list_company_members(db, company["id"])
        removable = [m for m in members if int(m["user_id"]) != int(company["ceo_id"])]
        if not removable:
            return await ctx.warn(await ctx.tr("cogs.eco.companies.remove_none_removable"))

        view = _CompanyRemoveView(
            ctx=ctx,
            company=company,
            members=removable,
            prev_label=await ctx.tr("cogs.eco.companies.remove_view_prev"),
            next_label=await ctx.tr("cogs.eco.companies.remove_view_next"),
            picker_placeholder=await ctx.tr("cogs.eco.companies.remove_view_picker_placeholder"),
        )
        view.message = await ctx.send(embed=await view.build_embed(), view=view)

    @company.command(
        name="promote",
        description="Promote a member to officer (CEO only).",
        brief="@wanderer",
    )
    async def company_promote(
        self,
        ctx: Context,
        member: discord.Member,
    ):
        db = self.bot.db
        company = await get_company_for_user(db, ctx.author.id)
        if not company or int(company["ceo_id"]) != ctx.author.id:
            return await ctx.warn(await ctx.tr("cogs.eco.companies.promote_no_permission"))
        ok = await set_role(db, company["id"], member.id, ROLE_OFFICER)
        if not ok:
            return await ctx.warn(
                await ctx.tr(
                    "cogs.eco.companies.promote_not_member",
                    member=member,
                )
            )
        await ctx.approve(
            await ctx.tr(
                "cogs.eco.companies.promote_success",
                emoji=EMOJIS.ECONOMY.SHIELD or "🏆️",
                member_mention=member.mention,
            )
        )

    @company.command(
        name="demote",
        description="Demote an officer back to member (CEO only).",
        brief="@wanderer",
    )
    async def company_demote(
        self,
        ctx: Context,
        member: discord.Member,
    ):
        db = self.bot.db
        company = await get_company_for_user(db, ctx.author.id)
        if not company or int(company["ceo_id"]) != ctx.author.id:
            return await ctx.warn(await ctx.tr("cogs.eco.companies.demote_no_permission"))
        ok = await set_role(db, company["id"], member.id, ROLE_MEMBER)
        if not ok:
            return await ctx.warn(
                await ctx.tr(
                    "cogs.eco.companies.promote_not_member",
                    member=member,
                )
            )
        await ctx.approve(
            await ctx.tr(
                "cogs.eco.companies.demote_success",
                member=member,
            )
        )

    @company.command(
        name="transfer",
        description="Transfer CEO role to another member (CEO only).",
        brief="@wanderer",
    )
    async def company_transfer(
        self,
        ctx: Context,
        member: discord.Member,
    ):
        db = self.bot.db
        company = await get_company_for_user(db, ctx.author.id)
        if not company or int(company["ceo_id"]) != ctx.author.id:
            return await ctx.warn(await ctx.tr("cogs.eco.companies.transfer_no_permission"))
        if member.id == ctx.author.id:
            return await ctx.warn(await ctx.tr("cogs.eco.companies.transfer_already_ceo"))
        target_role = await get_member_role(db, company["id"], member.id)
        if not target_role:
            return await ctx.warn(
                await ctx.tr(
                    "cogs.eco.companies.promote_not_member",
                    member=member,
                )
            )

        await db.execute(
            """
            UPDATE economy.company_members SET role = 'member'
            WHERE company_id = $1 AND user_id = $2
            """,
            company["id"],
            ctx.author.id,
        )
        await db.execute(
            """
            UPDATE economy.company_members SET role = 'ceo'
            WHERE company_id = $1 AND user_id = $2
            """,
            company["id"],
            member.id,
        )
        await db.execute(
            "UPDATE economy.companies SET ceo_id = $2 WHERE id = $1",
            company["id"],
            member.id,
        )
        await ctx.approve(
            await ctx.tr(
                "cogs.eco.companies.transfer_success",
                member=member,
                company_name=company["name"],
            )
        )

    @company.command(
        name="deposit",
        aliases=["dep"],
        description="Deposit dallars into the company vault.",
        brief="100000",
    )
    async def company_deposit(
        self,
        ctx: Context,
        amount: int,
    ):
        if amount <= 0:
            return await ctx.warn(await ctx.tr("cogs.eco.companies.deposit_amount_invalid"))
        db = self.bot.db
        company = await get_company_for_user(db, ctx.author.id)
        if not company:
            return await ctx.warn(await ctx.tr("cogs.eco.companies.leave_not_member"))
        ok = await deposit_to_vault(db, company["id"], ctx.author.id, amount)
        if not ok:
            return await ctx.warn(
                await ctx.tr(
                    "cogs.eco.companies.deposit_insufficient_funds",
                    amount=fmt_money(amount),
                )
            )
        await update_quest_progress(db, ctx.author.id, "company_contribute", amount)
        await ctx.approve(
            await ctx.tr(
                "cogs.eco.companies.deposit_success",
                emoji=EMOJIS.ECONOMY.MONEY or "💰",
                amount=fmt_money(amount),
                company_name=company["name"],
            )
        )

    @company.command(
        name="withdraw",
        aliases=["wd"],
        description="Withdraw from the company vault (CEO only).",
        brief="50000",
    )
    async def company_withdraw(
        self,
        ctx: Context,
        amount: int,
    ):
        if amount <= 0:
            return await ctx.warn(await ctx.tr("cogs.eco.companies.withdraw_amount_invalid"))
        db = self.bot.db
        company = await get_company_for_user(db, ctx.author.id)
        if not company or int(company["ceo_id"]) != ctx.author.id:
            return await ctx.warn(await ctx.tr("cogs.eco.companies.withdraw_no_permission"))
        ok = await withdraw_from_vault(db, company["id"], ctx.author.id, amount)
        if not ok:
            return await ctx.warn(await ctx.tr("cogs.eco.companies.withdraw_vault_insufficient"))
        await ctx.approve(
            await ctx.tr(
                "cogs.eco.companies.withdraw_success",
                emoji=EMOJIS.ECONOMY.CASH or "📤",
                amount=fmt_money(amount),
                company_name=company["name"],
            )
        )

    @company.command(
        name="upgrade",
        description="Upgrade your company's stage (CEO only, costs vault funds).",
    )
    async def company_upgrade(
        self,
        ctx: Context,
    ):
        db = self.bot.db
        company = await get_company_for_user(db, ctx.author.id)
        if not company or int(company["ceo_id"]) != ctx.author.id:
            return await ctx.warn(await ctx.tr("cogs.eco.companies.upgrade_no_permission"))
        nxt = next_stage_info(int(company["stage"]))
        if nxt is None:
            return await ctx.warn(await ctx.tr("cogs.eco.companies.upgrade_max_stage"))
        if int(company["vault"]) < int(nxt["upgrade_cost"]):
            return await ctx.warn(
                await ctx.tr(
                    "cogs.eco.companies.upgrade_vault_insufficient",
                    needed=fmt_money(int(nxt["upgrade_cost"])),
                    current=fmt_money(int(company["vault"])),
                )
            )
        if int(company["reputation"]) < int(nxt["rep_threshold"]):
            return await ctx.warn(
                await ctx.tr(
                    "cogs.eco.companies.upgrade_reputation_insufficient",
                    needed=f"{int(nxt['rep_threshold']):,}",
                    current=f"{int(company['reputation']):,}",
                )
            )
        new_stage = await upgrade_stage(db, company["id"])
        if not new_stage:
            return await ctx.warn(await ctx.tr("cogs.eco.companies.upgrade_failed"))
        info = stage_info(new_stage)
        await ctx.approve(
            await ctx.tr(
                "cogs.eco.companies.upgrade_success",
                emoji=EMOJIS.ECONOMY.LEVEL_UP or "⬆️",
                company_name=company["name"],
                new_stage=new_stage,
                stage_name=info["name"],
                earn_bonus_pct=int(info["earn_bonus"] * 100),
                cap=info["cap"],
            )
        )

    @company.command(
        name="vote",
        description="Submit your weekly company vote (boosts reputation).",
    )
    async def company_vote(
        self,
        ctx: Context,
    ):
        db = self.bot.db
        company = await get_company_for_user(db, ctx.author.id)
        if not company:
            return await ctx.warn(await ctx.tr("cogs.eco.companies.leave_not_member"))
        ok = await submit_vote(db, company["id"], ctx.author.id)
        if not ok:
            return await ctx.warn(await ctx.tr("cogs.eco.companies.vote_already_voted"))
        await update_quest_progress(db, ctx.author.id, "company_vote")
        await ctx.approve(
            await ctx.tr(
                "cogs.eco.companies.vote_success",
                company_name=company["name"],
            )
        )

    @company.command(
        name="rename",
        description="Rename your company (CEO only).",
        brief="WamBam Aura",
    )
    async def company_rename(
        self,
        ctx: Context,
        *,
        new_name: str,
    ):
        new_name = new_name.strip()
        if len(new_name) < COMPANY_NAME_MIN or len(new_name) > COMPANY_NAME_MAX:
            return await ctx.warn(
                await ctx.tr(
                    "cogs.eco.companies.rename_invalid_length",
                    min_len=COMPANY_NAME_MIN,
                    max_len=COMPANY_NAME_MAX,
                )
            )
        db = self.bot.db
        company = await get_company_for_user(db, ctx.author.id)
        if not company or int(company["ceo_id"]) != ctx.author.id:
            return await ctx.warn(await ctx.tr("cogs.eco.companies.rename_no_permission"))
        if await get_company_by_name(db, new_name):
            return await ctx.warn(await ctx.tr("cogs.eco.companies.rename_taken", name=new_name))
        ok = await self._confirm_spend(
            ctx,
            cost=COMPANY_RENAME_COST,
            title=await ctx.tr("cogs.eco.companies.rename_confirm_title", new_name=new_name),
            details=await ctx.tr(
                "cogs.eco.companies.rename_confirm_details",
                old_name=company["name"],
            ),
        )
        if not ok:
            return
        if not await remove_currency(db, ctx.author.id, COMPANY_RENAME_COST):
            return await ctx.warn(await ctx.tr("cogs.eco.companies.rename_insufficient_funds"))
        import asyncpg

        try:
            await db.execute(
                "UPDATE economy.companies SET name = $2 WHERE id = $1",
                company["id"],
                new_name,
            )
        except asyncpg.UniqueViolationError:
            await add_currency(db, ctx.author.id, COMPANY_RENAME_COST)
            return await ctx.warn(
                await ctx.tr("cogs.eco.companies.rename_race_condition", name=new_name)
            )
        await ctx.approve(
            await ctx.tr(
                "cogs.eco.companies.rename_success",
                emoji=EMOJIS.ECONOMY.BUSINESS or "🏢",
                company_name=company["name"],
                new_name=new_name,
            )
        )

    @company.command(
        name="setdesc",
        description="Set company description (CEO/officer).",
        brief="The aura empire",
    )
    async def company_setdesc(
        self,
        ctx: Context,
        *,
        description: str,
    ):
        db = self.bot.db
        company = await get_company_for_user(db, ctx.author.id)
        if not company:
            return await ctx.warn(await ctx.tr("cogs.eco.companies.leave_not_member"))
        role = await get_member_role(db, company["id"], ctx.author.id)
        if not is_officer_or_above(role):
            return await ctx.warn(await ctx.tr("cogs.eco.companies.setdesc_no_permission"))
        await db.execute(
            "UPDATE economy.companies SET description = $2 WHERE id = $1",
            company["id"],
            description[:300],
        )
        await ctx.approve(await ctx.tr("cogs.eco.companies.setdesc_success"))

    @company.command(
        name="public",
        description="Toggle public-join mode (CEO only).",
    )
    async def company_public(
        self,
        ctx: Context,
    ):
        db = self.bot.db
        company = await get_company_for_user(db, ctx.author.id)
        if not company or int(company["ceo_id"]) != ctx.author.id:
            return await ctx.warn(await ctx.tr("cogs.eco.companies.public_no_permission"))
        new_val = not bool(company["public_join"])
        await db.execute(
            "UPDATE economy.companies SET public_join = $2 WHERE id = $1",
            company["id"],
            new_val,
        )
        await ctx.approve(
            await ctx.tr(
                "cogs.eco.companies.public_toggle",
                state=await ctx.tr(
                    "cogs.eco.companies.public_state_on"
                    if new_val
                    else "cogs.eco.companies.public_state_off"
                ),
            )
        )

    @company.command(
        name="top",
        aliases=["leaderboard", "lb"],
        description="View top companies by networth.",
    )
    async def company_top(
        self,
        ctx: Context,
    ):
        rows = await list_top_companies(self.bot.db, limit=10)
        em = await build_top_embed(ctx, rows=rows, bot=self.bot)
        await ctx.send(embed=em)

    @company.command(
        name="disband",
        description="Disband your company (CEO only). Returns 50% of vault.",
    )
    async def company_disband(
        self,
        ctx: Context,
    ):
        db = self.bot.db
        company = await get_company_for_user(db, ctx.author.id)
        if not company or int(company["ceo_id"]) != ctx.author.id:
            return await ctx.warn(await ctx.tr("cogs.eco.companies.disband_no_permission"))
        view = ConfirmSpendView(ctx)
        em = Embed(color=COLORS.WARN)
        em.set_author(
            name=f"{ctx.author.display_name} · Disband {company['name']}?",
            icon_url=ctx.author.display_avatar.url,
        )
        em.description = await ctx.tr(
            "cogs.eco.companies.disband_confirm_desc",
            company_name=company["name"],
            vault_amount=fmt_money(int(company["vault"])),
            refund_amount=fmt_money(int(company["vault"]) // 2),
        )
        em.set_footer(text=await ctx.tr("cogs.eco.companies.disband_footer_undone"))
        msg = await ctx.send(embed=em, view=view)
        view.message = msg
        await view.wait()
        if view.value is not True:
            em.color = COLORS.NEUTRAL
            em.description = await ctx.tr("cogs.eco.companies.disband_cancelled")
            try:
                await msg.edit(embed=em, view=None)
            except Exception:
                pass
            return
        vault = await disband_company(db, company["id"])
        refund = vault // 2
        if refund > 0:
            await add_currency(db, ctx.author.id, refund)
        em.color = COLORS.DENY
        em.description = await ctx.tr(
            "cogs.eco.companies.disband_success",
            emoji=EMOJIS.ECONOMY.WORK or "💼",
            company_name=company["name"],
            refund=fmt_money(refund),
        )
        try:
            await msg.edit(embed=em, view=None)
        except Exception:
            pass


class _CompanyRemoveView(discord.ui.View):
    def __init__(
        self,
        *,
        ctx: Context,
        company: dict,
        members: list,
        per_page: int = 10,
        prev_label: str = "Prev",
        next_label: str = "Next",
        picker_placeholder: str = "Pick a user to remove…",
    ) -> None:
        super().__init__(timeout=180)
        self.ctx = ctx
        self.company = company
        self.members = members
        self.per_page = per_page
        self.page = 0
        self.message: Optional[discord.Message] = None
        self._prev_label = prev_label
        self._next_label = next_label
        self._picker_placeholder = picker_placeholder
        self._build_components()

    @property
    def total_pages(self) -> int:
        return max(1, -(-len(self.members) // self.per_page))

    def _page_slice(self) -> list:
        start = self.page * self.per_page
        return self.members[start : start + self.per_page]

    async def build_embed(self) -> Embed:
        page_members = self._page_slice()
        lines: list[str] = []
        for i, m in enumerate(page_members, start=self.page * self.per_page + 1):
            label = role_label(m["role"])
            lines.append(f"`{i:>2}` <@{m['user_id']}> · {label}")
        if not lines:
            lines.append("*(no removable members)*")
        em = Embed(
            title=await self.ctx.tr(
                "cogs.eco.companies.remove_view_title",
                company_name=self.company["name"],
            ),
            description="\n".join(lines),
            color=COLORS.NEUTRAL,
        )
        em.set_footer(
            text=await self.ctx.tr(
                "cogs.eco.companies.remove_view_footer",
                page=self.page + 1,
                total_pages=self.total_pages,
                member_count=len(self.members),
            )
        )
        return em

    def _build_components(self) -> None:
        self.clear_items()
        prev_btn = discord.ui.Button(
            label=self._prev_label,
            style=discord.ButtonStyle.secondary,
            disabled=self.page <= 0,
            row=0,
        )
        next_btn = discord.ui.Button(
            label=self._next_label,
            style=discord.ButtonStyle.secondary,
            disabled=self.page >= self.total_pages - 1,
            row=0,
        )

        async def _prev(interaction: discord.Interaction) -> None:
            if interaction.user.id != self.ctx.author.id:
                return await interaction.response.send_message(
                    await self.ctx.tr("cogs.eco.companies.view_not_your_menu"),
                    ephemeral=True,
                )
            self.page = max(0, self.page - 1)
            self._build_components()
            await interaction.response.edit_message(embed=await self.build_embed(), view=self)

        async def _next(interaction: discord.Interaction) -> None:
            if interaction.user.id != self.ctx.author.id:
                return await interaction.response.send_message(
                    await self.ctx.tr("cogs.eco.companies.view_not_your_menu"),
                    ephemeral=True,
                )
            self.page = min(self.total_pages - 1, self.page + 1)
            self._build_components()
            await interaction.response.edit_message(embed=await self.build_embed(), view=self)

        prev_btn.callback = _prev
        next_btn.callback = _next
        self.add_item(prev_btn)
        self.add_item(next_btn)

        picker = discord.ui.UserSelect(
            placeholder=self._picker_placeholder,
            min_values=1,
            max_values=1,
            row=1,
        )

        async def _picked(interaction: discord.Interaction) -> None:
            if interaction.user.id != self.ctx.author.id:
                return await interaction.response.send_message(
                    await self.ctx.tr("cogs.eco.companies.view_not_your_menu"),
                    ephemeral=True,
                )
            target = picker.values[0]
            member_ids = {int(m["user_id"]) for m in self.members}
            if target.id not in member_ids:
                return await interaction.response.send_message(
                    await self.ctx.tr(
                        "cogs.eco.companies.remove_not_member",
                        target=target,
                        company_name=self.company["name"],
                    ),
                    ephemeral=True,
                )
            confirm_em = Embed(
                title=await self.ctx.tr(
                    "cogs.eco.companies.remove_confirm_title",
                    target_name=target.display_name,
                ),
                description=await self.ctx.tr(
                    "cogs.eco.companies.remove_confirm_desc",
                    target=target,
                    company_name=self.company["name"],
                ),
                color=COLORS.WARN,
            )
            confirm_view = _CompanyRemoveConfirmView(parent=self, target=target)
            await interaction.response.edit_message(embed=confirm_em, view=confirm_view)

        picker.callback = _picked
        self.add_item(picker)

    async def on_timeout(self) -> None:
        if not self.message:
            return
        for child in self.children:
            child.disabled = True
        try:
            await self.message.edit(view=self)
        except Exception:
            pass


class _CompanyRemoveConfirmView(discord.ui.View):
    def __init__(
        self,
        *,
        parent: _CompanyRemoveView,
        target: discord.abc.User,
    ) -> None:
        super().__init__(timeout=60)
        self.parent_view = parent
        self.target = target

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.parent_view.ctx.author.id:
            await interaction.response.send_message(
                await self.parent_view.ctx.tr("cogs.eco.companies.view_not_your_menu"),
                ephemeral=True,
            )
            return False
        return True

    @discord.ui.button(label="Approve", style=ButtonStyle.danger)
    async def approve(
        self,
        interaction: discord.Interaction,
        _: discord.ui.Button,
    ) -> None:
        db = self.parent_view.ctx.bot.db
        company = self.parent_view.company
        ok = await remove_member(db, company["id"], self.target.id)
        if not ok:
            return await interaction.response.send_message(
                await self.parent_view.ctx.tr(
                    "cogs.eco.companies.remove_already_gone",
                    target=self.target,
                ),
                ephemeral=True,
            )
        self.parent_view.members = [
            m for m in self.parent_view.members if int(m["user_id"]) != self.target.id
        ]
        if not self.parent_view.members:
            done_em = Embed(
                title=await self.parent_view.ctx.tr(
                    "cogs.eco.companies.remove_done_title",
                    company_name=company["name"],
                ),
                description=await self.parent_view.ctx.tr(
                    "cogs.eco.companies.remove_done_desc",
                    target=self.target,
                ),
                color=COLORS.APPROVE,
            )
            await interaction.response.edit_message(embed=done_em, view=None)
            return
        if self.parent_view.page >= self.parent_view.total_pages:
            self.parent_view.page = self.parent_view.total_pages - 1
        self.parent_view._build_components()
        await interaction.response.edit_message(
            embed=await self.parent_view.build_embed(),
            view=self.parent_view,
        )

    @discord.ui.button(label="Cancel", style=ButtonStyle.secondary)
    async def cancel(
        self,
        interaction: discord.Interaction,
        _: discord.ui.Button,
    ) -> None:
        self.parent_view._build_components()
        await interaction.response.edit_message(
            embed=await self.parent_view.build_embed(),
            view=self.parent_view,
        )
