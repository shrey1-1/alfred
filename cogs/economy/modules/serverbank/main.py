# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Optional

import discord
from discord.ext import commands as _commands


_DAYS_PATTERN = re.compile(r"^\s*(\d+)\s*(d|day|days)?\s*$", re.IGNORECASE)


class LoanDays(_commands.Converter[int]):
    async def convert(self, ctx, argument: str) -> int:
        m = _DAYS_PATTERN.match(argument)
        if not m:
            raise _commands.BadArgument(await ctx.tr("cogs.eco.serverbank.loan_converter.invalid"))
        return int(m.group(1))


from cogs.economy.modules._header import *
from cogs.economy.modules._base import BaseEcoMixin
from cogs.economy.modules.reputation.main import bump_rep


BANK_INITIAL_VAULT = 0
BANK_PROPOSAL_NEEDED = 3
MIN_GUILD_MEMBERS = 50
LOAN_MIN = 5_000
LOAN_MAX = 500_000
LOAN_DAYS_MIN = 1
LOAN_DAYS_MAX = 30
LOAN_GLOBAL_MAX = 1
DEFAULT_JAIL_MINUTES = 60
DEFAULT_BAIL_MULTIPLIER = 0.5


async def _get_bank(db, guild_id: int):
    return await db.fetchrow(
        "SELECT * FROM economy.server_banks WHERE guild_id = $1",
        guild_id,
    )


async def _get_staff(db, guild_id: int, user_id: int) -> Optional[str]:
    return await db.fetchval(
        "SELECT role FROM economy.server_bank_staff WHERE guild_id = $1 AND user_id = $2",
        guild_id,
        user_id,
    )


def _is_mod(member: discord.Member) -> bool:
    return (
        member.guild_permissions.manage_guild
        or member.guild_permissions.manage_channels
        or member.guild_permissions.kick_members
        or member.guild_permissions.ban_members
    )


class ServerBankMixin(BaseEcoMixin):
    @group(
        name="serverbank",
        aliases=["sbank"],
        description="Server-run bank — propose, lend, borrow.",
        invoke_without_command=True,
    )
    async def serverbank(self, ctx: Context) -> None:
        await self.serverbank_status(ctx)

    @serverbank.command(
        name="status",
        description="Show this server's bank.",
    )
    async def serverbank_status(self, ctx: Context) -> None:
        bank = await _get_bank(self.bot.db, ctx.guild.id)
        if not bank:
            return await ctx.warn(
                await ctx.tr("cogs.eco.serverbank.status.no_bank", prefix=ctx.clean_prefix)
            )

        deposits_total = (
            await self.bot.db.fetchval(
                "SELECT COALESCE(SUM(balance), 0) FROM economy.server_bank_deposits WHERE guild_id = $1",
                ctx.guild.id,
            )
            or 0
        )
        active_loans = (
            await self.bot.db.fetchval(
                "SELECT COUNT(*) FROM economy.server_bank_loans WHERE guild_id = $1 AND NOT repaid AND NOT defaulted",
                ctx.guild.id,
            )
            or 0
        )
        staff_rows = await self.bot.db.fetch(
            "SELECT user_id, role FROM economy.server_bank_staff WHERE guild_id = $1",
            ctx.guild.id,
        )
        managers = [r["user_id"] for r in staff_rows if r["role"] == "manager"]
        cashiers = [r["user_id"] for r in staff_rows if r["role"] == "cashier"]

        em = Embed(color=COLORS.NEUTRAL)
        em.set_author(
            name=await ctx.tr("cogs.eco.serverbank.status.author", bank_name=bank["name"]),
            icon_url=getattr(ctx.guild.icon, "url", None),
        )
        if bank.get("owner_id") if isinstance(bank, dict) else bank["owner_id"]:
            em.add_field(
                name=await ctx.tr("cogs.eco.serverbank.status.owner_field"),
                value=f"<@{bank['owner_id']}>",
                inline=True,
            )
        em.add_field(
            name=await ctx.tr("cogs.eco.serverbank.status.vault_field"),
            value=f"```\n${int(bank['vault']):,}\n```",
            inline=True,
        )
        em.add_field(
            name=await ctx.tr("cogs.eco.serverbank.status.debt_field"),
            value=f"```\n${int(bank['debt']):,}\n```",
            inline=True,
        )
        em.add_field(
            name=await ctx.tr("cogs.eco.serverbank.status.deposits_field"),
            value=f"```\n${int(deposits_total):,}\n```",
            inline=True,
        )
        em.add_field(
            name=await ctx.tr("cogs.eco.serverbank.status.rate_field"),
            value=f"`{float(bank['base_rate']) * 100:.2f}%`",
            inline=True,
        )
        em.add_field(
            name=await ctx.tr("cogs.eco.serverbank.status.loans_field"),
            value=f"`{active_loans:,}`",
            inline=True,
        )
        em.add_field(
            name=await ctx.tr("cogs.eco.serverbank.status.managers_field", count=len(managers)),
            value=" ".join(f"<@{u}>" for u in managers) or "*none*",
            inline=False,
        )
        em.add_field(
            name=await ctx.tr("cogs.eco.serverbank.status.cashiers_field", count=len(cashiers)),
            value=" ".join(f"<@{u}>" for u in cashiers) or "*none*",
            inline=False,
        )
        await ctx.send(embed=em)

    @serverbank.command(
        name="propose",
        description="Propose a new server bank — needs 3 mod approvals.",
        brief="First National",
    )
    async def serverbank_propose(self, ctx: Context, *, name: str) -> None:
        if await _get_bank(self.bot.db, ctx.guild.id):
            return await ctx.warn(await ctx.tr("cogs.eco.serverbank.propose.exists"))
        if ctx.guild.member_count < MIN_GUILD_MEMBERS:
            return await ctx.warn(
                await ctx.tr(
                    "cogs.eco.serverbank.propose.min_members", min_members=MIN_GUILD_MEMBERS
                )
            )
        owned_count = (
            await self.bot.db.fetchval(
                "SELECT COUNT(*) FROM economy.server_banks WHERE owner_id = $1",
                ctx.author.id,
            )
            or 0
        )
        if owned_count >= 1:
            return await ctx.warn(await ctx.tr("cogs.eco.serverbank.propose.already_owns"))
        existing = await self.bot.db.fetchrow(
            "SELECT name FROM economy.server_bank_proposals WHERE guild_id = $1",
            ctx.guild.id,
        )
        if existing:
            return await ctx.warn(
                await ctx.tr(
                    "cogs.eco.serverbank.propose.exists_proposal",
                    bank_name=existing["name"],
                    prefix=ctx.clean_prefix,
                )
            )
        if not (3 <= len(name) <= 32):
            return await ctx.warn(await ctx.tr("cogs.eco.serverbank.propose.name_length"))

        await self.bot.db.execute(
            """
            INSERT INTO economy.server_bank_proposals (guild_id, proposer_id, name)
            VALUES ($1, $2, $3)
            """,
            ctx.guild.id,
            ctx.author.id,
            name,
        )
        await ctx.approve(
            await ctx.tr(
                "cogs.eco.serverbank.propose.success",
                name=name,
                needed_approvals=BANK_PROPOSAL_NEEDED,
                prefix=ctx.clean_prefix,
            )
        )

    @serverbank.command(
        name="approve",
        description="Approve the pending bank proposal (mod-only).",
    )
    async def serverbank_approve(self, ctx: Context) -> None:
        if not _is_mod(ctx.author):
            return await ctx.warn(await ctx.tr("cogs.eco.serverbank.approve.not_mod"))
        prop = await self.bot.db.fetchrow(
            "SELECT * FROM economy.server_bank_proposals WHERE guild_id = $1",
            ctx.guild.id,
        )
        if not prop:
            return await ctx.warn(await ctx.tr("cogs.eco.serverbank.approve.no_proposal"))
        if ctx.author.id == prop["proposer_id"]:
            return await ctx.warn(await ctx.tr("cogs.eco.serverbank.approve.proposer_cant_vote"))
        approvals = list(prop["approvals"])
        if ctx.author.id in approvals:
            return await ctx.warn(await ctx.tr("cogs.eco.serverbank.approve.already_voted"))
        approvals.append(ctx.author.id)

        if len(approvals) >= BANK_PROPOSAL_NEEDED:
            if ctx.guild.member_count < MIN_GUILD_MEMBERS:
                return await ctx.warn(
                    await ctx.tr(
                        "cogs.eco.serverbank.approve.min_members", min_members=MIN_GUILD_MEMBERS
                    )
                )
            await self.bot.db.execute(
                """
                INSERT INTO economy.server_banks (guild_id, name, vault, owner_id)
                VALUES ($1, $2, $3, $4)
                """,
                ctx.guild.id,
                prop["name"],
                BANK_INITIAL_VAULT,
                prop["proposer_id"],
            )
            await self.bot.db.execute(
                """
                INSERT INTO economy.server_bank_staff (guild_id, user_id, role)
                VALUES ($1, $2, 'manager')
                ON CONFLICT (guild_id, user_id) DO NOTHING
                """,
                ctx.guild.id,
                prop["proposer_id"],
            )
            await self.bot.db.execute(
                "DELETE FROM economy.server_bank_proposals WHERE guild_id = $1",
                ctx.guild.id,
            )
            return await ctx.approve(
                await ctx.tr(
                    "cogs.eco.serverbank.approve.chartered",
                    bank_name=prop["name"],
                    prefix=ctx.clean_prefix,
                    founder=prop["proposer_id"],
                )
            )

        await self.bot.db.execute(
            "UPDATE economy.server_bank_proposals SET approvals = $1 WHERE guild_id = $2",
            approvals,
            ctx.guild.id,
        )
        await ctx.approve(
            await ctx.tr(
                "cogs.eco.serverbank.approve.recorded",
                current=len(approvals),
                needed=BANK_PROPOSAL_NEEDED,
            )
        )

    @serverbank.command(
        name="hire",
        description="Hire a member as bank manager or cashier (manager-only).",
        brief="@user manager",
    )
    async def serverbank_hire(
        self,
        ctx: Context,
        member: discord.Member,
        role: str,
    ) -> None:
        bank = await _get_bank(self.bot.db, ctx.guild.id)
        if not bank:
            return await ctx.warn(await ctx.tr("cogs.eco.serverbank.hire.no_bank"))
        my_role = await _get_staff(self.bot.db, ctx.guild.id, ctx.author.id)
        if my_role != "manager":
            return await ctx.warn(await ctx.tr("cogs.eco.serverbank.hire.not_manager"))
        role = role.lower().strip()
        if role not in ("manager", "cashier"):
            return await ctx.warn(await ctx.tr("cogs.eco.serverbank.hire.invalid_role"))
        await self.bot.db.execute(
            """
            INSERT INTO economy.server_bank_staff (guild_id, user_id, role)
            VALUES ($1, $2, $3)
            ON CONFLICT (guild_id, user_id) DO UPDATE SET role = EXCLUDED.role
            """,
            ctx.guild.id,
            member.id,
            role,
        )
        await ctx.approve(
            await ctx.tr("cogs.eco.serverbank.hire.success", member=member.mention, role=role)
        )

    @serverbank.command(
        name="fire",
        description="Remove a staff member (manager-only).",
        brief="@user",
    )
    async def serverbank_fire(self, ctx: Context, member: discord.Member) -> None:
        bank = await _get_bank(self.bot.db, ctx.guild.id)
        if not bank:
            return await ctx.warn(await ctx.tr("cogs.eco.serverbank.fire.no_bank"))
        my_role = await _get_staff(self.bot.db, ctx.guild.id, ctx.author.id)
        if my_role != "manager":
            return await ctx.warn(await ctx.tr("cogs.eco.serverbank.fire.not_manager"))
        if member.id == ctx.author.id:
            return await ctx.warn(await ctx.tr("cogs.eco.serverbank.fire.cant_self"))
        if bank["owner_id"] and member.id == bank["owner_id"]:
            return await ctx.warn(
                await ctx.tr("cogs.eco.serverbank.fire.cant_fire_owner", prefix=ctx.clean_prefix)
            )
        result = await self.bot.db.execute(
            "DELETE FROM economy.server_bank_staff WHERE guild_id = $1 AND user_id = $2",
            ctx.guild.id,
            member.id,
        )
        if result == "DELETE 0":
            return await ctx.warn(
                await ctx.tr("cogs.eco.serverbank.fire.not_staff", member=member.mention)
            )
        await ctx.approve(await ctx.tr("cogs.eco.serverbank.fire.success", member=member.mention))

    @serverbank.command(
        name="transfer",
        description="Transfer bank ownership to another manager — they must accept.",
        brief="@user",
    )
    async def serverbank_transfer(
        self,
        ctx: Context,
        member: discord.Member,
    ) -> None:
        bank = await _get_bank(self.bot.db, ctx.guild.id)
        if not bank:
            return await ctx.warn(await ctx.tr("cogs.eco.serverbank.transfer.no_bank"))
        if not bank["owner_id"]:
            return await ctx.warn(await ctx.tr("cogs.eco.serverbank.transfer.no_owner"))
        if ctx.author.id != bank["owner_id"]:
            return await ctx.warn(await ctx.tr("cogs.eco.serverbank.transfer.not_owner"))
        if member.bot:
            return await ctx.warn(await ctx.tr("cogs.eco.serverbank.transfer.no_bot"))
        if member.id == ctx.author.id:
            return await ctx.warn(await ctx.tr("cogs.eco.serverbank.transfer.already_owner"))

        confirmed = await ctx.prompt(
            await ctx.tr("cogs.eco.serverbank.transfer.prompt_title", bank_name=bank["name"]),
            await ctx.tr(
                "cogs.eco.serverbank.transfer.prompt_description",
                author=ctx.author.mention,
                bank_name=bank["name"],
                member=member.mention,
            ),
            user=member,
            timeout=60,
        )
        if not confirmed:
            return await ctx.warn(
                await ctx.tr("cogs.eco.serverbank.transfer.rejected", member=member.mention)
            )

        await self.bot.db.execute(
            """
            INSERT INTO economy.server_bank_staff (guild_id, user_id, role)
            VALUES ($1, $2, 'manager')
            ON CONFLICT (guild_id, user_id) DO UPDATE SET role = 'manager'
            """,
            ctx.guild.id,
            member.id,
        )
        await self.bot.db.execute(
            "UPDATE economy.server_banks SET owner_id = $1 WHERE guild_id = $2",
            member.id,
            ctx.guild.id,
        )
        await ctx.approve(
            await ctx.tr(
                "cogs.eco.serverbank.transfer.success",
                bank_name=bank["name"],
                member=member.mention,
            )
        )

    @serverbank.command(
        name="rename",
        description="Rename your server's bank (owner-only).",
        brief="First National",
    )
    async def serverbank_rename(
        self,
        ctx: Context,
        *,
        name: str,
    ) -> None:
        bank = await _get_bank(self.bot.db, ctx.guild.id)
        if not bank:
            return await ctx.warn(await ctx.tr("cogs.eco.serverbank.rename.no_bank"))
        if not bank["owner_id"]:
            return await ctx.warn(await ctx.tr("cogs.eco.serverbank.rename.no_owner"))
        if ctx.author.id != bank["owner_id"]:
            return await ctx.warn(await ctx.tr("cogs.eco.serverbank.rename.not_owner"))

        name = name.strip()
        if not (3 <= len(name) <= 32):
            return await ctx.warn(await ctx.tr("cogs.eco.serverbank.rename.name_length"))
        if name == bank["name"]:
            return await ctx.warn(
                await ctx.tr("cogs.eco.serverbank.rename.same_name", bank_name=bank["name"])
            )

        await self.bot.db.execute(
            "UPDATE economy.server_banks SET name = $1 WHERE guild_id = $2",
            name,
            ctx.guild.id,
        )
        await ctx.approve(
            await ctx.tr("cogs.eco.serverbank.rename.success", old_name=bank["name"], name=name)
        )

    @serverbank.command(
        name="deposit",
        description="Deposit money into your account at the bank.",
        brief="5000",
    )
    async def serverbank_deposit(self, ctx: Context, amount: int) -> None:
        if amount <= 0:
            return await ctx.warn(await ctx.tr("cogs.eco.serverbank.deposit.positive"))
        bank = await _get_bank(self.bot.db, ctx.guild.id)
        if not bank:
            return await ctx.warn(await ctx.tr("cogs.eco.serverbank.deposit.no_bank"))
        bal = await get_balance(self.bot.db, ctx.author.id)
        if int(bal["wallet"]) < amount:
            return await ctx.warn(
                await ctx.tr(
                    "cogs.eco.serverbank.deposit.insufficient_funds", wallet=int(bal["wallet"])
                )
            )
        if not await remove_currency(self.bot.db, ctx.author.id, amount):
            return await ctx.warn(await ctx.tr("cogs.eco.serverbank.deposit.deduct_failed"))
        await self.bot.db.execute(
            """
            INSERT INTO economy.server_bank_deposits (guild_id, user_id, balance)
            VALUES ($1, $2, $3)
            ON CONFLICT (guild_id, user_id) DO UPDATE SET balance = economy.server_bank_deposits.balance + $3
            """,
            ctx.guild.id,
            ctx.author.id,
            amount,
        )
        await self.bot.db.execute(
            "UPDATE economy.server_banks SET vault = vault + $1 WHERE guild_id = $2",
            amount,
            ctx.guild.id,
        )
        await ctx.approve(
            await ctx.tr(
                "cogs.eco.serverbank.deposit.success", amount=amount, bank_name=bank["name"]
            )
        )

    @serverbank.command(
        name="withdraw",
        description="Withdraw your deposits.",
        brief="5000",
    )
    async def serverbank_withdraw(self, ctx: Context, amount: int) -> None:
        if amount <= 0:
            return await ctx.warn(await ctx.tr("cogs.eco.serverbank.withdraw.positive"))
        bank = await _get_bank(self.bot.db, ctx.guild.id)
        if not bank:
            return await ctx.warn(await ctx.tr("cogs.eco.serverbank.withdraw.no_bank"))
        my_dep = (
            await self.bot.db.fetchval(
                "SELECT balance FROM economy.server_bank_deposits WHERE guild_id = $1 AND user_id = $2",
                ctx.guild.id,
                ctx.author.id,
            )
            or 0
        )
        if int(my_dep) < amount:
            return await ctx.warn(
                await ctx.tr(
                    "cogs.eco.serverbank.withdraw.insufficient_deposit", deposited=int(my_dep)
                )
            )
        if int(bank["vault"]) < amount:
            return await ctx.warn(await ctx.tr("cogs.eco.serverbank.withdraw.vault_insufficient"))
        async with self.bot.db.acquire() as conn:
            async with conn.transaction():
                res = await conn.execute(
                    "UPDATE economy.server_bank_deposits SET balance = balance - $1 WHERE guild_id = $2 AND user_id = $3 AND balance >= $1",
                    amount,
                    ctx.guild.id,
                    ctx.author.id,
                )
                if res == "UPDATE 0":
                    return await ctx.warn(
                        await ctx.tr(
                            "cogs.eco.serverbank.withdraw.insufficient_deposit_retry",
                            deposited=int(my_dep),
                        )
                    )

                res2 = await conn.execute(
                    "UPDATE economy.server_banks SET vault = vault - $1 WHERE guild_id = $2 AND vault >= $1",
                    amount,
                    ctx.guild.id,
                )
                if res2 == "UPDATE 0":
                    return await ctx.warn(
                        await ctx.tr("cogs.eco.serverbank.withdraw.vault_insufficient_retry")
                    )
                await add_currency(conn, ctx.author.id, amount)
        await ctx.approve(await ctx.tr("cogs.eco.serverbank.withdraw.success", amount=amount))

    @serverbank.command(
        name="loan",
        description="Take a loan from the server bank — staff approval required for big amounts.",
        brief="50000 7",
    )
    async def serverbank_loan(self, ctx: Context, amount: int, days: LoanDays) -> None:
        bank = await _get_bank(self.bot.db, ctx.guild.id)
        if not bank:
            return await ctx.warn(await ctx.tr("cogs.eco.serverbank.loan.no_bank"))
        if amount < LOAN_MIN or amount > LOAN_MAX:
            return await ctx.warn(
                await ctx.tr("cogs.eco.serverbank.loan.amount_range", min=LOAN_MIN, max=LOAN_MAX)
            )
        if days < LOAN_DAYS_MIN or days > LOAN_DAYS_MAX:
            return await ctx.warn(
                await ctx.tr(
                    "cogs.eco.serverbank.loan.days_range", min=LOAN_DAYS_MIN, max=LOAN_DAYS_MAX
                )
            )
        rate = float(bank["base_rate"])
        amount_due = int(amount * (1 + rate))
        due_at = datetime.now(timezone.utc) + timedelta(days=days)

        import asyncpg

        try:
            async with self.bot.db.acquire() as conn:
                async with conn.transaction():
                    bank_row = await conn.fetchrow(
                        "SELECT vault FROM economy.server_banks WHERE guild_id = $1 FOR UPDATE",
                        ctx.guild.id,
                    )
                    if not bank_row:
                        return await ctx.warn(await ctx.tr("cogs.eco.serverbank.loan.no_bank"))
                    global_loans = (
                        await conn.fetchval(
                            "SELECT COUNT(*) FROM economy.server_bank_loans WHERE borrower_id = $1 AND NOT repaid",
                            ctx.author.id,
                        )
                        or 0
                    )
                    if global_loans >= LOAN_GLOBAL_MAX:
                        return await ctx.warn(
                            await ctx.tr("cogs.eco.serverbank.loan.max_active", count=global_loans)
                        )
                    if int(bank_row["vault"]) < amount:
                        return await ctx.warn(
                            await ctx.tr(
                                "cogs.eco.serverbank.loan.insufficient_vault",
                                vault=int(bank_row["vault"]),
                            )
                        )
                    await conn.execute(
                        "UPDATE economy.server_banks SET vault = vault - $1 WHERE guild_id = $2",
                        amount,
                        ctx.guild.id,
                    )
                    await conn.execute(
                        """
                        INSERT INTO economy.server_bank_loans
                            (guild_id, borrower_id, principal, interest_rate, amount_due, due_at, approved_by)
                        VALUES ($1, $2, $3, $4, $5, $6, $7)
                        """,
                        ctx.guild.id,
                        ctx.author.id,
                        amount,
                        rate,
                        amount_due,
                        due_at,
                        ctx.author.id,
                    )
                    await add_currency(conn, ctx.author.id, amount)
        except asyncpg.UniqueViolationError:
            return await ctx.warn(
                await ctx.tr("cogs.eco.serverbank.loan.max_active", count=LOAN_GLOBAL_MAX)
            )
        await ctx.approve(
            await ctx.tr(
                "cogs.eco.serverbank.loan.approved",
                amount=amount,
                rate=f"{rate * 100:.2f}",
                amount_due=amount_due,
                due_date=int(due_at.timestamp()),
                prefix=ctx.clean_prefix,
            )
        )

    @serverbank.command(
        name="repay",
        description="Repay your outstanding bank loan.",
    )
    async def serverbank_repay(self, ctx: Context) -> None:
        bank = await _get_bank(self.bot.db, ctx.guild.id)
        if not bank:
            return await ctx.warn(await ctx.tr("cogs.eco.serverbank.repay.no_bank"))
        loan = await self.bot.db.fetchrow(
            """
            SELECT * FROM economy.server_bank_loans
            WHERE guild_id = $1 AND borrower_id = $2 AND NOT repaid
            ORDER BY created_at LIMIT 1
            """,
            ctx.guild.id,
            ctx.author.id,
        )
        if not loan:
            return await ctx.warn(await ctx.tr("cogs.eco.serverbank.repay.no_loan"))
        owed = int(loan["amount_due"])
        bal = await get_balance(self.bot.db, ctx.author.id)
        if int(bal["wallet"]) < owed:
            return await ctx.warn(
                await ctx.tr(
                    "cogs.eco.serverbank.repay.insufficient_funds",
                    owed=owed,
                    wallet=int(bal["wallet"]),
                )
            )
        if not await remove_currency(self.bot.db, ctx.author.id, owed):
            return await ctx.warn(await ctx.tr("cogs.eco.serverbank.repay.deduct_failed"))
        await self.bot.db.execute(
            "UPDATE economy.server_bank_loans SET repaid = TRUE WHERE id = $1",
            loan["id"],
        )
        await self.bot.db.execute(
            "UPDATE economy.server_banks SET vault = vault + $1, debt = GREATEST(0, debt - $1) WHERE guild_id = $2",
            owed,
            ctx.guild.id,
        )
        if loan["defaulted"]:
            from cogs.economy.modules.earn.runner import clear_jail

            await clear_jail(self.bot.db, ctx.author.id)
        await bump_rep(self.bot.db, ctx.author.id, 2)
        await ctx.approve(await ctx.tr("cogs.eco.serverbank.repay.success", amount=owed))

    @serverbank.command(
        name="default",
        description="Force-default an overdue borrower (manager/cashier only).",
        brief="@user",
    )
    async def serverbank_default(self, ctx: Context, member: discord.Member) -> None:
        my_role = await _get_staff(self.bot.db, ctx.guild.id, ctx.author.id)
        if my_role not in ("manager", "cashier"):
            return await ctx.warn(await ctx.tr("cogs.eco.serverbank.default.not_staff"))
        loan = await self.bot.db.fetchrow(
            """
            SELECT * FROM economy.server_bank_loans
            WHERE guild_id = $1 AND borrower_id = $2 AND NOT repaid AND NOT defaulted
            """,
            ctx.guild.id,
            member.id,
        )
        if not loan:
            return await ctx.warn(
                await ctx.tr("cogs.eco.serverbank.default.no_loan", member=member.mention)
            )
        if loan["due_at"] > datetime.now(timezone.utc):
            return await ctx.warn(
                await ctx.tr(
                    "cogs.eco.serverbank.default.not_overdue",
                    member=member.mention,
                    due_date=int(loan["due_at"].timestamp()),
                )
            )

        owed = int(loan["amount_due"])
        bank = await _get_bank(self.bot.db, ctx.guild.id)
        bank_name = bank["name"] if bank else None

        async with self.bot.db.acquire() as conn:
            async with conn.transaction():
                acc = await conn.fetchrow(
                    "SELECT wallet, bank FROM economy.users WHERE user_id = $1 FOR UPDATE",
                    member.id,
                )
                wallet = int(acc["wallet"]) if acc else 0
                bank_bal = int(acc["bank"]) if acc else 0
                dep = int(
                    await conn.fetchval(
                        "SELECT balance FROM economy.server_bank_deposits WHERE guild_id = $1 AND user_id = $2 FOR UPDATE",
                        ctx.guild.id,
                        member.id,
                    )
                    or 0
                )

                remaining = owed
                take_wallet = min(wallet, remaining)
                remaining -= take_wallet
                take_bank = min(bank_bal, remaining)
                remaining -= take_bank
                take_dep = min(dep, remaining)
                remaining -= take_dep
                seized = take_wallet + take_bank + take_dep

                if seized > 0:
                    await conn.execute(
                        "UPDATE economy.users SET wallet = wallet - $1, bank = bank - $2 WHERE user_id = $3",
                        take_wallet,
                        take_bank,
                        member.id,
                    )
                    if take_dep > 0:
                        await conn.execute(
                            "UPDATE economy.server_bank_deposits SET balance = balance - $1 WHERE guild_id = $2 AND user_id = $3",
                            take_dep,
                            ctx.guild.id,
                            member.id,
                        )
                    await conn.execute(
                        "UPDATE economy.server_banks SET vault = vault + $1 WHERE guild_id = $2",
                        seized,
                        ctx.guild.id,
                    )

                if remaining <= 0:
                    await conn.execute(
                        "UPDATE economy.server_bank_loans SET repaid = TRUE, amount_due = 0 WHERE id = $1",
                        loan["id"],
                    )
                else:
                    await conn.execute(
                        "UPDATE economy.server_bank_loans SET defaulted = TRUE, amount_due = $1 WHERE id = $2",
                        remaining,
                        loan["id"],
                    )
                    await conn.execute(
                        "UPDATE economy.server_banks SET debt = debt + $1 WHERE guild_id = $2",
                        remaining,
                        ctx.guild.id,
                    )

        if remaining > 0:
            bail = int(remaining * DEFAULT_BAIL_MULTIPLIER)
            from cogs.economy.modules.earn.runner import apply_jail

            await apply_jail(
                self.bot.db,
                member.id,
                minutes=DEFAULT_JAIL_MINUTES,
                bail=bail,
                reason=f"Loan default at {bank_name}" if bank_name else "Loan default",
            )
            await bump_rep(self.bot.db, member.id, -10)
            return await ctx.approve(
                await ctx.tr(
                    "cogs.eco.serverbank.default.success",
                    member=member.mention,
                    jail_minutes=DEFAULT_JAIL_MINUTES,
                    bail=bail,
                    owed=remaining,
                    seized=seized,
                )
            )

        await bump_rep(self.bot.db, member.id, -2)
        await ctx.approve(
            await ctx.tr(
                "cogs.eco.serverbank.default.recovered",
                member=member.mention,
                seized=seized,
            )
        )
