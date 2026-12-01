# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

import asyncpg
import discord
from discord import ui, ButtonStyle

from bot.slug.compat import COLORS, EMOJIS
from bot.slug.compat import Context, Embed
from bot.slug.compat import tr, resolve_locale

from cogs.economy.helpers import (
    fmt_money,
    fmt_short_money,
    add_currency,
    remove_currency,
    get_balance,
)


def _e_business() -> str:
    return EMOJIS.ECONOMY.BUSINESS or "🏢"


def _e_money() -> str:
    return EMOJIS.ECONOMY.MONEY or "💰"


def _e_cash() -> str:
    return EMOJIS.ECONOMY.CASH or "💵"


def _e_bank() -> str:
    return EMOJIS.ECONOMY.BANK or "🏛️"


def _e_share() -> str:
    return EMOJIS.ECONOMY.SHARE or "📈"


def _e_vote() -> str:
    return EMOJIS.ECONOMY.VOTE or "🗳️"


def _e_levelup() -> str:
    return EMOJIS.ECONOMY.LEVEL_UP or "⬆️"


def _e_shield() -> str:
    return EMOJIS.ECONOMY.SHIELD or "🛡️"


def _e_work() -> str:
    return EMOJIS.ECONOMY.WORK or "💼"


def _e_arrow() -> str:
    return EMOJIS.CONTEXT.ARROW or "➡️"


def _e_approve() -> str:
    return EMOJIS.CONTEXT.APPROVE or "✅"


def _e_deny() -> str:
    return EMOJIS.CONTEXT.DENY or "❌"


COMPANY_CREATE_COST = 50_000
COMPANY_RENAME_COST = 100_000
COMPANY_NAME_MIN = 3
COMPANY_NAME_MAX = 24
COMPANY_VOTE_PERIOD_SECONDS = 7 * 24 * 3600

COMPANY_EXPAND_BASE_COST = 250_000
COMPANY_EXPAND_GROWTH = 1.6
COMPANY_EXPAND_MAX_EXTRA = 10

COMPANY_STAGES = {
    1: {"name": "Startup", "cap": 10, "earn_bonus": 0.01, "upgrade_cost": 0, "rep_threshold": 0},
    2: {
        "name": "Growth",
        "cap": 20,
        "earn_bonus": 0.02,
        "upgrade_cost": 250_000,
        "rep_threshold": 500,
    },
    3: {
        "name": "Scaling",
        "cap": 35,
        "earn_bonus": 0.04,
        "upgrade_cost": 1_000_000,
        "rep_threshold": 2_500,
    },
    4: {
        "name": "Industry",
        "cap": 60,
        "earn_bonus": 0.08,
        "upgrade_cost": 5_000_000,
        "rep_threshold": 10_000,
    },
    5: {
        "name": "Empire",
        "cap": 100,
        "earn_bonus": 0.12,
        "upgrade_cost": 25_000_000,
        "rep_threshold": 50_000,
    },
}

ROLE_CEO = "ceo"
ROLE_OFFICER = "officer"
ROLE_MEMBER = "member"

ROLE_LABELS = {
    ROLE_CEO: "👑 CEO",
    ROLE_OFFICER: "🎖️ Officer",
    ROLE_MEMBER: "🧑 Member",
}


def stage_info(
    stage: int,
) -> dict:
    return COMPANY_STAGES.get(stage, COMPANY_STAGES[1])


def next_stage_info(
    stage: int,
) -> Optional[dict]:
    return COMPANY_STAGES.get(stage + 1)


def effective_cap(company: dict) -> int:
    base = stage_info(int(company["stage"]))["cap"]
    extra = int(company.get("extra_slots") or 0)
    return base + extra


def expand_cost(extra_slots: int) -> int:
    return int(COMPANY_EXPAND_BASE_COST * (COMPANY_EXPAND_GROWTH**extra_slots))


async def get_user_company_id(
    db,
    user_id: int,
) -> Optional[int]:
    return await db.fetchval(
        "SELECT company_id FROM economy.company_members WHERE user_id = $1",
        user_id,
    )


async def get_company_by_id(
    db,
    company_id: int,
) -> Optional[dict]:
    row = await db.fetchrow(
        "SELECT * FROM economy.companies WHERE id = $1",
        company_id,
    )
    return dict(row) if row else None


async def get_company_by_name(
    db,
    name: str,
) -> Optional[dict]:
    row = await db.fetchrow(
        "SELECT * FROM economy.companies WHERE LOWER(name) = LOWER($1)",
        name,
    )
    return dict(row) if row else None


async def get_company_for_user(
    db,
    user_id: int,
) -> Optional[dict]:
    row = await db.fetchrow(
        """
        SELECT c.*
        FROM economy.companies c
        JOIN economy.company_members m ON m.company_id = c.id
        WHERE m.user_id = $1
        """,
        user_id,
    )
    return dict(row) if row else None


async def list_company_members(
    db,
    company_id: int,
) -> list:
    rows = await db.fetch(
        """
        SELECT user_id, role, joined_at, contributed, last_voted
        FROM economy.company_members
        WHERE company_id = $1
        ORDER BY
            CASE role WHEN 'ceo' THEN 0 WHEN 'officer' THEN 1 ELSE 2 END,
            contributed DESC,
            joined_at
        """,
        company_id,
    )
    return [dict(r) for r in rows]


async def member_count(
    db,
    company_id: int,
) -> int:
    val = await db.fetchval(
        "SELECT COUNT(*) FROM economy.company_members WHERE company_id = $1",
        company_id,
    )
    return int(val or 0)


async def compute_networth(
    db,
    company_id: int,
) -> int:
    val = await db.fetchval(
        """
        SELECT COALESCE(SUM(u.wallet + u.bank), 0)
        FROM economy.company_members m
        JOIN economy.users u ON u.user_id = m.user_id
        WHERE m.company_id = $1
        """,
        company_id,
    )
    return int(val or 0)


async def compute_rank(
    db,
    company_id: int,
) -> int:
    val = await db.fetchval(
        """
        WITH worth AS (
            SELECT m.company_id AS cid,
                   COALESCE(SUM(u.wallet + u.bank), 0) AS w
            FROM economy.company_members m
            JOIN economy.users u ON u.user_id = m.user_id
            GROUP BY m.company_id
        )
        SELECT COUNT(*) + 1
        FROM worth
        WHERE w > (SELECT w FROM worth WHERE cid = $1)
        """,
        company_id,
    )
    return int(val or 1)


async def list_invites_for_user(
    db,
    user_id: int,
) -> list:
    rows = await db.fetch(
        """
        SELECT i.*, c.name AS company_name
        FROM economy.company_invites i
        JOIN economy.companies c ON c.id = i.company_id
        WHERE i.user_id = $1 AND i.expires_at > NOW()
        ORDER BY i.sent_at DESC
        """,
        user_id,
    )
    return [dict(r) for r in rows]


async def create_company(
    db,
    *,
    name: str,
    ceo_id: int,
) -> Optional[dict]:
    try:
        row = await db.fetchrow(
            """
            INSERT INTO economy.companies (name, ceo_id)
            VALUES ($1, $2)
            RETURNING *
            """,
            name,
            ceo_id,
        )
    except asyncpg.UniqueViolationError:
        return None
    if not row:
        return None
    company = dict(row)
    await db.execute(
        """
        INSERT INTO economy.company_members (company_id, user_id, role)
        VALUES ($1, $2, $3)
        """,
        company["id"],
        ceo_id,
        ROLE_CEO,
    )
    return company


async def disband_company(
    db,
    company_id: int,
) -> int:
    vault = await db.fetchval(
        "SELECT vault FROM economy.companies WHERE id = $1",
        company_id,
    )
    await db.execute(
        "DELETE FROM economy.companies WHERE id = $1",
        company_id,
    )
    return int(vault or 0)


async def add_member(
    db,
    *,
    company_id: int,
    user_id: int,
    role: str = ROLE_MEMBER,
) -> bool:
    existing = await get_user_company_id(db, user_id)
    if existing:
        return False
    await db.execute(
        """
        INSERT INTO economy.company_members (company_id, user_id, role)
        VALUES ($1, $2, $3)
        ON CONFLICT (company_id, user_id) DO NOTHING
        """,
        company_id,
        user_id,
        role,
    )
    return True


async def remove_member(
    db,
    company_id: int,
    user_id: int,
) -> bool:
    result = await db.execute(
        """
        DELETE FROM economy.company_members
        WHERE company_id = $1 AND user_id = $2 AND role <> 'ceo'
        """,
        company_id,
        user_id,
    )
    return not result.endswith(" 0")


async def set_role(
    db,
    company_id: int,
    user_id: int,
    role: str,
) -> bool:
    result = await db.execute(
        """
        UPDATE economy.company_members
        SET role = $3
        WHERE company_id = $1 AND user_id = $2 AND role <> 'ceo'
        """,
        company_id,
        user_id,
        role,
    )
    return not result.endswith(" 0")


async def get_member_role(
    db,
    company_id: int,
    user_id: int,
) -> Optional[str]:
    val = await db.fetchval(
        "SELECT role FROM economy.company_members WHERE company_id = $1 AND user_id = $2",
        company_id,
        user_id,
    )
    return val


async def deposit_to_vault(
    db,
    company_id: int,
    user_id: int,
    amount: int,
) -> bool:
    if amount <= 0:
        return False
    ok = await remove_currency(db, user_id, amount)
    if not ok:
        return False
    await db.execute(
        "UPDATE economy.companies SET vault = vault + $2 WHERE id = $1",
        company_id,
        amount,
    )
    await db.execute(
        """
        UPDATE economy.company_members
        SET contributed = contributed + $3
        WHERE company_id = $1 AND user_id = $2
        """,
        company_id,
        user_id,
        amount,
    )
    return True


async def withdraw_from_vault(
    db,
    company_id: int,
    user_id: int,
    amount: int,
) -> bool:
    if amount <= 0:
        return False
    current = await db.fetchval(
        "SELECT vault FROM economy.companies WHERE id = $1",
        company_id,
    )
    if int(current or 0) < amount:
        return False
    res = await db.execute(
        "UPDATE economy.companies SET vault = vault - $2 WHERE id = $1 AND vault >= $2",
        company_id,
        amount,
    )
    if res == "UPDATE 0":
        return False
    await add_currency(db, user_id, amount)
    await db.execute(
        (
            "INSERT INTO economy.transactions"
            " (user_id, type, amount, currency, description)"
            " VALUES ($1, 'company_withdraw', $2, 'aura', $3)"
        ),
        user_id,
        amount,
        (f"company vault withdraw (company {company_id})"),
    )
    return True


async def upgrade_stage(
    db,
    company_id: int,
) -> Optional[int]:
    row = await db.fetchrow(
        "SELECT stage, vault, reputation FROM economy.companies WHERE id = $1",
        company_id,
    )
    if not row:
        return None
    cur = int(row["stage"])
    nxt = next_stage_info(cur)
    if nxt is None:
        return None
    if int(row["vault"]) < int(nxt["upgrade_cost"]):
        return None
    if int(row["reputation"]) < int(nxt["rep_threshold"]):
        return None
    await db.execute(
        """
        UPDATE economy.companies
        SET stage = $2, vault = vault - $3
        WHERE id = $1
        """,
        company_id,
        cur + 1,
        int(nxt["upgrade_cost"]),
    )
    return cur + 1


async def submit_vote(
    db,
    company_id: int,
    user_id: int,
) -> bool:
    now = datetime.now(timezone.utc)
    row = await db.fetchrow(
        "SELECT last_voted FROM economy.company_members WHERE company_id = $1 AND user_id = $2",
        company_id,
        user_id,
    )
    if not row:
        return False
    last = row["last_voted"]
    if last is not None:
        if last.tzinfo is None:
            last = last.replace(tzinfo=timezone.utc)
        if (now - last).total_seconds() < COMPANY_VOTE_PERIOD_SECONDS:
            return False
    await db.execute(
        "UPDATE economy.company_members SET last_voted = NOW() WHERE company_id = $1 AND user_id = $2",
        company_id,
        user_id,
    )
    await db.execute(
        """
        UPDATE economy.companies
        SET vote_count = vote_count + 1,
            total_votes = total_votes + 1,
            reputation = reputation + 25
        WHERE id = $1
        """,
        company_id,
    )
    return True


async def add_reputation(
    db,
    company_id: int,
    amount: int,
) -> None:
    if amount == 0:
        return
    await db.execute(
        "UPDATE economy.companies SET reputation = GREATEST(0, reputation + $2) WHERE id = $1",
        company_id,
        amount,
    )


async def issue_invite(
    db,
    *,
    company_id: int,
    user_id: int,
    invited_by: int,
) -> Optional[dict]:
    row = await db.fetchrow(
        """
        INSERT INTO economy.company_invites (company_id, user_id, invited_by)
        VALUES ($1, $2, $3)
        ON CONFLICT (company_id, user_id) DO UPDATE
            SET invited_by = EXCLUDED.invited_by, sent_at = NOW(),
                expires_at = NOW() + INTERVAL '7 days'
        RETURNING *
        """,
        company_id,
        user_id,
        invited_by,
    )
    return dict(row) if row else None


async def consume_invite(
    db,
    invite_id: int,
    user_id: int,
) -> Optional[dict]:
    row = await db.fetchrow(
        """
        DELETE FROM economy.company_invites
        WHERE id = $1 AND user_id = $2 AND expires_at > NOW()
        RETURNING *
        """,
        invite_id,
        user_id,
    )
    return dict(row) if row else None


async def list_top_companies(
    db,
    *,
    limit: int = 10,
) -> list:
    rows = await db.fetch(
        """
        WITH worth AS (
            SELECT m.company_id AS cid,
                   COALESCE(SUM(u.wallet + u.bank), 0) AS w
            FROM economy.company_members m
            JOIN economy.users u ON u.user_id = m.user_id
            GROUP BY m.company_id
        )
        SELECT c.*, COALESCE(w.w, 0) AS networth,
               (SELECT COUNT(*) FROM economy.company_members WHERE company_id = c.id) AS member_count
        FROM economy.companies c
        LEFT JOIN worth w ON w.cid = c.id
        ORDER BY networth DESC
        LIMIT $1
        """,
        limit,
    )
    return [dict(r) for r in rows]


def role_label(
    role: str,
) -> str:
    return ROLE_LABELS.get(role, role)


def is_officer_or_above(
    role: Optional[str],
) -> bool:
    return role in (ROLE_CEO, ROLE_OFFICER)


async def build_info_embed(
    ctx: Context,
    *,
    company: dict,
    rank: int,
    members: list,
    networth: int,
    bot,
) -> Embed:
    stage = stage_info(int(company["stage"]))
    next_stage = next_stage_info(int(company["stage"]))
    cap = stage["cap"]
    member_n = len(members)

    em = Embed(color=COLORS.NEUTRAL)
    em.set_author(
        name=f"{company['name']} · {stage['name']}",
    )
    em.title = f"{_e_business()} {company['name']}"
    desc_lines = []
    if company.get("description"):
        desc_lines.append(company["description"])
    desc_lines.append(
        await ctx.tr(
            "cogs.eco.companies.info_embed_earn_bonus",
            earn_bonus_pct=int(stage["earn_bonus"] * 100),
        )
    )
    em.description = "\n\n".join(desc_lines)

    founded = company["founded_at"]
    if founded.tzinfo is None:
        founded = founded.replace(tzinfo=timezone.utc)

    em.add_field(
        name="👑 CEO",
        value=f"<@{company['ceo_id']}>",
        inline=True,
    )
    em.add_field(
        name="👥 Members",
        value=f"```\n{member_n}/{cap}\n```",
        inline=True,
    )
    em.add_field(
        name=f"{EMOJIS.ECONOMY.DAILY or '📅'} Since",
        value=f"<t:{int(founded.timestamp())}:D>",
        inline=True,
    )
    em.add_field(
        name="🏅 Rank",
        value=f"```\n#{rank}\n```",
        inline=True,
    )
    em.add_field(
        name="⭐ Reputation",
        value=f"```\n{int(company['reputation']):,}\n```",
        inline=True,
    )
    em.add_field(
        name=f"{_e_bank()} Stage",
        value=f"```\n{stage['name']} ({company['stage']}/5)\n```",
        inline=True,
    )
    em.add_field(
        name=f"{_e_money()} Vault",
        value=f"```\n{fmt_short_money(int(company['vault']))}\n```",
        inline=True,
    )
    em.add_field(
        name=f"{_e_share()} Networth",
        value=f"```\n{fmt_short_money(networth)}\n```",
        inline=True,
    )
    em.add_field(
        name=f"{_e_vote()} Votes",
        value=(
            "```\n"
            + await ctx.tr(
                "cogs.eco.companies.info_embed_votes",
                vote_count=int(company["vote_count"]),
            )
            + "\n```"
        ),
        inline=True,
    )

    if next_stage:
        em.add_field(
            name=f"{_e_levelup()} Upgrade to {next_stage['name']}",
            value="-# "
            + await ctx.tr(
                "cogs.eco.companies.info_embed_upgrade_details",
                cost=fmt_money(int(next_stage["upgrade_cost"])),
                rep_threshold=f"{int(next_stage['rep_threshold']):,}",
                earn_bonus_pct=int(next_stage["earn_bonus"] * 100),
                cap=next_stage["cap"],
            ),
            inline=False,
        )

    em.set_footer(text=f"company_id: {company['id']}")
    return em


async def build_top_embed(
    ctx: Context,
    *,
    rows: list,
    bot,
) -> Embed:
    em = Embed(color=COLORS.NEUTRAL)
    em.set_author(name=await ctx.tr("cogs.eco.companies.top_embed_title"))
    if not rows:
        em.description = await ctx.tr("cogs.eco.companies.top_embed_empty")
        return em
    medals = ["🥇", "🥈", "🥉"]
    lines = []
    for i, r in enumerate(rows):
        medal = medals[i] if i < 3 else f"`#{i + 1}`"
        stage = stage_info(int(r["stage"]))
        lines.append(
            f"{medal} **{r['name']}** · *{stage['name']}*\n"
            f"-# {fmt_short_money(int(r['networth']))} networth · "
            f"{int(r['member_count'])} members · "
            f"{fmt_short_money(int(r['vault']))} vault"
        )
    em.description = "\n\n".join(lines)
    return em


async def handle_join_button(
    cog,
    interaction: discord.Interaction,
    company: dict,
):
    db = cog.bot.db

    locale = await resolve_locale(
        cog.bot,
        user_id=interaction.user.id,
        guild_id=interaction.guild.id if interaction.guild else None,
    )

    existing = await get_user_company_id(
        db,
        interaction.user.id,
    )

    if existing:
        return await interaction.followup.send(
            await tr("cogs.eco.companies.join_already_member", locale=locale),
            ephemeral=True,
        )

    if not company.get("public_join"):
        return await interaction.followup.send(
            await tr("cogs.eco.companies.join_invite_only", locale=locale),
            ephemeral=True,
        )

    cap = effective_cap(company)

    if await member_count(db, company["id"]) >= cap:
        return await interaction.followup.send(
            await tr("cogs.eco.companies.join_at_cap", locale=locale),
            ephemeral=True,
        )

    ok = await add_member(
        db,
        company_id=company["id"],
        user_id=interaction.user.id,
    )

    if not ok:
        return await interaction.followup.send(
            await tr("cogs.eco.companies.join_failed", locale=locale),
            ephemeral=True,
        )

    await interaction.followup.send(
        await tr(
            "cogs.eco.companies.join_success",
            locale=locale,
            emoji=_e_approve(),
            company_name=company["name"],
        ),
        ephemeral=True,
    )


async def handle_members_button(
    cog,
    interaction: discord.Interaction,
    company: dict,
):
    db = cog.bot.db

    locale = await resolve_locale(
        cog.bot,
        user_id=interaction.user.id,
        guild_id=interaction.guild.id if interaction.guild else None,
    )

    members = await list_company_members(
        db,
        company["id"],
    )

    em = Embed(color=COLORS.NEUTRAL)
    em.set_author(
        name=await tr(
            "cogs.eco.companies.members_title",
            locale=locale,
            company_name=company["name"],
        ),
    )

    lines = []

    for m in members:
        cached = await cog.bot.user_cache.get(m["user_id"])

        if cached:
            display = cached.get("global_name") or cached.get("name") or f"User {m['user_id']}"
        else:
            display = f"User {m['user_id']}"

        ts = m["joined_at"]

        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)

        joined_unix = int(ts.timestamp())

        lines.append(
            f"{role_label(m['role'])} **{display}** — "
            f"joined <t:{joined_unix}:R> · "
            f"contrib **{fmt_short_money(int(m['contributed']))}**"
        )

    em.description = (
        "\n".join(lines)
        if lines
        else await tr(
            "cogs.eco.companies.members_empty",
            locale=locale,
        )
    )
    em.set_footer(text=f"{len(members)} members")

    await interaction.followup.send(
        embed=em,
        ephemeral=True,
    )


class CompanyJoinView(ui.View):
    def __init__(
        self,
        cog,
        ctx: Context,
        company: dict,
    ):
        super().__init__(timeout=180)
        self.cog = cog
        self.ctx = ctx
        self.company = company

    @ui.button(label="Join", style=ButtonStyle.success, emoji="🤝")
    async def join_btn(
        self,
        interaction: discord.Interaction,
        _: ui.Button,
    ):
        await interaction.response.defer(ephemeral=True)

        await handle_join_button(
            self.cog,
            interaction,
            self.company,
        )

    @ui.button(label="Members", style=ButtonStyle.primary, emoji="👥")
    async def members_btn(
        self,
        interaction: discord.Interaction,
        _: ui.Button,
    ):
        await interaction.response.defer(ephemeral=True)

        await handle_members_button(
            self.cog,
            interaction,
            self.company,
        )
