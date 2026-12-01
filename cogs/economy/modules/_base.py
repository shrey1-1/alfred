# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

from cogs.economy.modules._header import *


class ConfirmSpendView(ui.View):
    def __init__(
        self,
        ctx: Context,
    ):
        super().__init__(timeout=60)
        self.ctx = ctx
        self.value: Optional[bool] = None
        self.message: Optional[discord.Message] = None

    async def interaction_check(
        self,
        interaction: discord.Interaction,
    ) -> bool:
        if interaction.user.id != self.ctx.author.id:
            await interaction.response.send_message(
                await self.ctx.tr("cogs.eco.confirm_not_yours"),
                ephemeral=True,
            )
            return False
        return True

    @ui.button(
        label="Confirm",
        style=ButtonStyle.secondary,
        emoji=EMOJIS.CONTEXT.APPROVE or "✅",
    )
    async def _confirm(
        self,
        interaction: discord.Interaction,
        button: ui.Button,
    ):
        self.value = True
        for child in self.children:
            child.disabled = True
        await interaction.response.defer()
        self.stop()

    @ui.button(
        label="Cancel",
        style=ButtonStyle.secondary,
        emoji=EMOJIS.CONTEXT.DENY or "❌",
    )
    async def _cancel(
        self,
        interaction: discord.Interaction,
        button: ui.Button,
    ):
        self.value = False
        for child in self.children:
            child.disabled = True
        await interaction.response.defer()
        self.stop()


class BaseEcoMixin(MixinMeta):
    async def cog_check(self, ctx: Context) -> bool:
        if ctx.command and ctx.command.qualified_name == "open":
            return True

        if ctx.guild is not None:
            qn = ctx.command.qualified_name if ctx.command else ""
            if not qn.startswith("econ admin") and not qn.startswith("econ"):
                gs = await get_guild_settings(self.bot.db, ctx.guild.id)
                channel_id = gs.get("economy_channel")
                if channel_id and ctx.channel.id != channel_id:
                    return False

        exists = await account_exists(self.bot.db, ctx.author.id)
        if not exists:
            try:
                await ctx.warn(
                    await ctx.tr(
                        "cogs.eco.no_account",
                        arrow=EMOJIS.CONTEXT.ARROW,
                        prefix=ctx.prefix,
                    )
                )
            except discord.Forbidden:
                pass
            return False
        return True

    async def _validate_bet(
        self, ctx: Context, bet: int, min_bet: int = 10, max_bet: int = 100000
    ) -> bool:
        if bet < min_bet:
            await ctx.warn(await ctx.tr("cogs.eco.bet_minimum", min_bet=min_bet))
            return False
        if bet > max_bet:
            await ctx.warn(await ctx.tr("cogs.eco.bet_maximum", max_bet=max_bet))
            return False
        ok = await remove_currency(self.bot.db, ctx.author.id, bet)
        if not ok:
            await ctx.warn(await ctx.tr("cogs.eco.insufficient_funds"))
            return False

        import random
        from cogs.economy.helpers import grant_lab_energy

        await grant_lab_energy(self.bot.db, ctx.author.id, random.randint(15, 20), 0.0)

        return True

    async def _check_bet(
        self,
        ctx: Context,
        bet: int,
        min_bet: int = 10,
        max_bet: int = 100000,
    ) -> bool:
        """Bounds + wallet check WITHOUT deducting. View manages deduction."""
        if bet < min_bet:
            await ctx.warn(await ctx.tr("cogs.eco.check_bet_minimum", min_bet=min_bet))
            return False
        if bet > max_bet:
            await ctx.warn(await ctx.tr("cogs.eco.check_bet_maximum", max_bet=max_bet))
            return False
        bal = await get_balance(self.bot.db, ctx.author.id)
        if bal["wallet"] < bet:
            await ctx.warn(await ctx.tr("cogs.eco.check_bet_insufficient"))
            return False

        import random
        from cogs.economy.helpers import grant_lab_energy

        await grant_lab_energy(self.bot.db, ctx.author.id, random.randint(15, 20), 0.0)

        return True

    async def _confirm_spend(
        self,
        ctx: Context,
        *,
        cost: int,
        title: str,
        details: str = "",
    ) -> bool:
        bal = await get_balance(self.bot.db, ctx.author.id)
        if bal["wallet"] < cost:
            await ctx.warn(
                await ctx.tr(
                    "cogs.eco.insufficient_wallet",
                    wallet=bal["wallet"],
                    cost=cost,
                )
            )
            return False

        after = bal["wallet"] - cost
        em = Embed(color=COLORS.NEUTRAL)
        em.set_author(
            name=await ctx.tr(
                "cogs.eco.confirm_embed_author",
                author=ctx.author.display_name,
            ),
            icon_url=ctx.author.display_avatar.url,
        )
        em.title = title
        if details:
            em.description = details

        em.add_field(
            name=await ctx.tr(
                "cogs.eco.confirm_field_cost",
                wallet_emoji=EMOJIS.ECONOMY.WALLET or "💰",
            ),
            value=f"```ansi\n\x1b[1;31m-{fmt_money(cost)}\x1b[0m\n```",
            inline=True,
        )
        em.add_field(
            name=await ctx.tr(
                "cogs.eco.confirm_field_wallet_now",
                cash_emoji=EMOJIS.ECONOMY.CASH or "💵",
            ),
            value=f"```\n{fmt_money(bal['wallet'])}\n```",
            inline=True,
        )
        em.add_field(
            name=await ctx.tr(
                "cogs.eco.confirm_field_wallet_after",
                arrow_emoji=EMOJIS.CONTEXT.ARROW or "➡️",
            ),
            value=f"```ansi\n\x1b[1;32m{fmt_money(after)}\x1b[0m\n```",
            inline=True,
        )

        em.set_footer(text=await ctx.tr("cogs.eco.confirm_footer"))

        view = ConfirmSpendView(ctx)
        msg = await ctx.send(embed=em, view=view)
        view.message = msg
        await view.wait()

        if view.value is None:
            em.color = COLORS.WARN
            em.set_author(
                name=await ctx.tr(
                    "cogs.eco.confirm_timeout_author",
                    author=ctx.author.display_name,
                ),
                icon_url=ctx.author.display_avatar.url,
            )
            try:
                await msg.edit(embed=em, view=None)
            except Exception:
                pass
            return False
        if not view.value:
            em.color = COLORS.DENY
            em.set_author(
                name=await ctx.tr(
                    "cogs.eco.confirm_cancelled_author",
                    author=ctx.author.display_name,
                ),
                icon_url=ctx.author.display_avatar.url,
            )
            try:
                await msg.edit(embed=em, view=None)
            except Exception:
                pass
            return False

        em.color = COLORS.APPROVE
        em.set_author(
            name=await ctx.tr(
                "cogs.eco.confirm_confirmed_author",
                author=ctx.author.display_name,
            ),
            icon_url=ctx.author.display_avatar.url,
        )
        try:
            await msg.edit(embed=em, view=None)
        except Exception:
            pass
        return True
