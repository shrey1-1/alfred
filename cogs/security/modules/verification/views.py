# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

import random
from contextlib import suppress

import discord
from bot.slug.compat import COLORS

_CAPTCHA_POOL: dict[str, str] = {
    "226md": "https://cdn.slug.lat/cdn/captcha/1781153523-489795.png",
    "22d5n": "https://cdn.slug.lat/cdn/captcha/1781153523-668818.png",
    "2356g": "https://cdn.slug.lat/cdn/captcha/1781153523-558843.png",
    "23mdg": "https://cdn.slug.lat/cdn/captcha/1781153523-293779.png",
    "23n88": "https://cdn.slug.lat/cdn/captcha/1781153523-802604.png",
    "243mm": "https://cdn.slug.lat/cdn/captcha/1781153523-988630.png",
    "244e2": "https://cdn.slug.lat/cdn/captcha/1781153523-368527.png",
    "245y5": "https://cdn.slug.lat/cdn/captcha/1781153523-946219.png",
    "24f6w": "https://cdn.slug.lat/cdn/captcha/1781153524-409595.png",
    "24pew": "https://cdn.slug.lat/cdn/captcha/1781153524-133402.png",
    "25257": "https://cdn.slug.lat/cdn/captcha/1781153524-239827.png",
    "253dc": "https://cdn.slug.lat/cdn/captcha/1781153524-249169.png",
    "25egp": "https://cdn.slug.lat/cdn/captcha/1781153524-579090.png",
    "25m6p": "https://cdn.slug.lat/cdn/captcha/1781153524-423829.png",
    "25p2m": "https://cdn.slug.lat/cdn/captcha/1781153524-993412.png",
    "25w53": "https://cdn.slug.lat/cdn/captcha/1781153524-268297.png",
    "264m5": "https://cdn.slug.lat/cdn/captcha/1781153524-942381.png",
    "268g2": "https://cdn.slug.lat/cdn/captcha/1781153524-129230.png",
    "28348": "https://cdn.slug.lat/cdn/captcha/1781153525-474650.png",
    "28x47": "https://cdn.slug.lat/cdn/captcha/1781153525-627644.png",
    "2b827": "https://cdn.slug.lat/cdn/captcha/1781153525-846022.png",
    "2bg48": "https://cdn.slug.lat/cdn/captcha/1781153525-724647.png",
    "2cegf": "https://cdn.slug.lat/cdn/captcha/1781153525-337883.png",
    "2cg58": "https://cdn.slug.lat/cdn/captcha/1781153525-808938.png",
    "2cgyx": "https://cdn.slug.lat/cdn/captcha/1781153525-241101.png",
    "2en7g": "https://cdn.slug.lat/cdn/captcha/1781153525-988674.png",
    "2enf4": "https://cdn.slug.lat/cdn/captcha/1781153525-652345.png",
    "2fxgd": "https://cdn.slug.lat/cdn/captcha/1781153525-792365.png",
    "2g783": "https://cdn.slug.lat/cdn/captcha/1781153525-798788.png",
    "2g7nm": "https://cdn.slug.lat/cdn/captcha/1781153526-744319.png",
    "2gyb6": "https://cdn.slug.lat/cdn/captcha/1781153526-373408.png",
    "2mg87": "https://cdn.slug.lat/cdn/captcha/1781153526-673394.png",
    "2mpnn": "https://cdn.slug.lat/cdn/captcha/1781153526-273234.png",
    "2n73f": "https://cdn.slug.lat/cdn/captcha/1781153526-327140.png",
    "2nbcx": "https://cdn.slug.lat/cdn/captcha/1781153526-645482.png",
}

_active_captchas: dict[int, str] = {}


class CaptchaModal(discord.ui.Modal, title="CAPTCHA Verification"):
    answer = discord.ui.TextInput(
        label="Enter the code shown in the image",
        placeholder="e.g. 244e2",
        min_length=3,
        max_length=10,
    )

    def __init__(
        self,
        expected: str,
        cfg: dict,
        guild: discord.Guild,
    ) -> None:
        super().__init__()
        self.expected = expected
        self.cfg = cfg
        self.guild = guild

    async def on_submit(
        self,
        interaction: discord.Interaction,
    ) -> None:
        _active_captchas.pop(interaction.user.id, None)

        if self.answer.value.strip().lower() != self.expected.lower():
            embed = discord.Embed(
                description="Incorrect code. Click **Verify** again to get a new image.",
                color=COLORS.WARN,
            )
            return await interaction.response.send_message(embed=embed, ephemeral=True)

        member = interaction.user

        if self.cfg and self.cfg.get("quarantine_role_id"):
            q_role = self.guild.get_role(self.cfg["quarantine_role_id"])
            if q_role and q_role in member.roles:
                with suppress(discord.HTTPException):
                    await member.remove_roles(q_role, reason="Captcha verified")

        if self.cfg and self.cfg.get("member_role_id"):
            m_role = self.guild.get_role(self.cfg["member_role_id"])
            if m_role and not m_role.permissions.administrator:
                with suppress(discord.HTTPException):
                    await member.add_roles(m_role, reason="Captcha verified")

        await interaction.client.db.execute(
            "DELETE FROM public.quarantined_members WHERE guild_id = $1 AND user_id = $2",
            self.guild.id,
            member.id,
        )

        embed = discord.Embed(
            description="You have been verified and granted access to the server.",
            color=COLORS.APPROVE,
        )
        await interaction.response.send_message(embed=embed, ephemeral=True)

        if self.cfg and self.cfg.get("log_channel_id"):
            log_ch = self.guild.get_channel(self.cfg["log_channel_id"])
            if log_ch:
                log_embed = discord.Embed(
                    title="Member Verified",
                    description=f"{member.mention} (`{member.id}`) passed captcha verification.",
                    color=COLORS.APPROVE,
                )
                with suppress(discord.HTTPException):
                    await log_ch.send(embed=log_embed)


class VerifyButton(discord.ui.View):
    def __init__(self) -> None:
        super().__init__(timeout=None)

    @discord.ui.button(
        label="Verify",
        style=discord.ButtonStyle.green,
        custom_id="verify:confirm",
    )
    async def verify(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button,
    ) -> None:
        guild = interaction.guild
        member = interaction.user

        cfg = await interaction.client.db.fetchrow(
            "SELECT mode, quarantine_role_id, member_role_id, log_channel_id "
            "FROM public.verification_config WHERE guild_id = $1",
            guild.id,
        )

        mode = cfg["mode"] if cfg else "button"

        if mode == "button":
            row = await interaction.client.db.fetchrow(
                "SELECT 1 FROM public.quarantined_members WHERE guild_id = $1 AND user_id = $2",
                guild.id,
                member.id,
            )
            if not row:
                embed = discord.Embed(
                    description="You are already verified.",
                    color=COLORS.NEUTRAL,
                )
                return await interaction.response.send_message(embed=embed, ephemeral=True)

            if cfg and cfg["quarantine_role_id"]:
                q_role = guild.get_role(cfg["quarantine_role_id"])
                if q_role and q_role in member.roles:
                    with suppress(discord.HTTPException):
                        await member.remove_roles(q_role, reason="Button verified")

            if cfg and cfg["member_role_id"]:
                m_role = guild.get_role(cfg["member_role_id"])
                if m_role and not m_role.permissions.administrator:
                    with suppress(discord.HTTPException):
                        await member.add_roles(m_role, reason="Button verified")

            await interaction.client.db.execute(
                "DELETE FROM public.quarantined_members WHERE guild_id = $1 AND user_id = $2",
                guild.id,
                member.id,
            )

            embed = discord.Embed(
                description="You have been verified and granted access to the server.",
                color=COLORS.APPROVE,
            )
            await interaction.response.send_message(embed=embed, ephemeral=True)

            if cfg and cfg["log_channel_id"]:
                log_ch = guild.get_channel(cfg["log_channel_id"])
                if log_ch:
                    log_embed = discord.Embed(
                        title="Member Verified",
                        description=f"{member.mention} (`{member.id}`) verified via button.",
                        color=COLORS.APPROVE,
                    )
                    with suppress(discord.HTTPException):
                        await log_ch.send(embed=log_embed)

        elif mode == "captcha":
            answer, url = random.choice(list(_CAPTCHA_POOL.items()))
            _active_captchas[member.id] = answer

            cfg_dict = dict(cfg) if cfg else {}
            embed = discord.Embed(
                title="CAPTCHA Verification",
                description=(
                    "Type the code shown in the image.\nClick **Submit Answer** when ready."
                ),
                color=COLORS.NEUTRAL,
            )
            embed.set_image(url=url)

            submit_view = _CaptchaSubmitView(answer=answer, cfg=cfg_dict, guild=guild)
            await interaction.response.send_message(
                embed=embed,
                view=submit_view,
                ephemeral=True,
            )


class _CaptchaSubmitView(discord.ui.View):
    def __init__(
        self,
        *,
        answer: str,
        cfg: dict,
        guild: discord.Guild,
    ) -> None:
        super().__init__(timeout=300)
        self.answer = answer
        self.cfg = cfg
        self.guild = guild

    @discord.ui.button(label="Submit Answer", style=discord.ButtonStyle.primary)
    async def submit(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button,
    ) -> None:
        await interaction.response.send_modal(
            CaptchaModal(expected=self.answer, cfg=self.cfg, guild=self.guild)
        )
