# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

import io
import secrets
from contextlib import suppress

import discord
from bot.slug.compat import COLORS

# Alfred: slug used a fixed pool of CAPTCHA images on its own CDN, with the answers
# in this (public) source file. Each challenge is now generated fresh.
_CAPTCHA_ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"  # no 0/o, 1/l/i look-alikes
_CAPTCHA_MAX_FAILS = 3
_CAPTCHA_FAIL_WINDOW = 600  # seconds


def _make_captcha() -> tuple[str, io.BytesIO]:
    """Random 5-character code drawn with rotation and noise. Returns (answer, png)."""
    from PIL import Image, ImageDraw, ImageFilter, ImageFont

    rng = secrets.SystemRandom()
    answer = "".join(secrets.choice(_CAPTCHA_ALPHABET) for _ in range(5))
    img = Image.new("RGB", (240, 90), (rng.randint(225, 255),) * 3)
    draw = ImageDraw.Draw(img)
    for _ in range(8):  # noise lines
        draw.line(
            [(rng.randint(0, 240), rng.randint(0, 90)), (rng.randint(0, 240), rng.randint(0, 90))],
            fill=tuple(rng.randint(80, 180) for _ in range(3)),
            width=2,
        )
    font = ImageFont.load_default(size=44)
    for i, ch in enumerate(answer):
        tile = Image.new("RGBA", (50, 70), (0, 0, 0, 0))
        ImageDraw.Draw(tile).text(
            (8, 6), ch, font=font, fill=tuple(rng.randint(0, 90) for _ in range(3))
        )
        tile = tile.rotate(rng.uniform(-30, 30), resample=Image.BICUBIC, expand=False)
        img.paste(tile, (12 + i * 44, rng.randint(2, 18)), tile)
    for _ in range(300):  # noise dots
        draw.point(
            (rng.randint(0, 239), rng.randint(0, 89)),
            fill=tuple(rng.randint(0, 255) for _ in range(3)),
        )
    buf = io.BytesIO()
    img.filter(ImageFilter.SMOOTH).save(buf, format="PNG")
    buf.seek(0)
    return answer, buf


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
            fails_key = f"captcha:fails:{self.guild.id}:{interaction.user.id}"
            redis = interaction.client.redis
            await redis.incr(fails_key)
            await redis.expire(fails_key, _CAPTCHA_FAIL_WINDOW, nx=True)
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
            fails = int(
                await interaction.client.redis.get(f"captcha:fails:{guild.id}:{member.id}") or 0
            )
            if fails >= _CAPTCHA_MAX_FAILS:
                return await interaction.response.send_message(
                    "Too many wrong answers. Try again in a few minutes.", ephemeral=True
                )
            answer, image = _make_captcha()
            _active_captchas[member.id] = answer

            cfg_dict = dict(cfg) if cfg else {}
            embed = discord.Embed(
                title="CAPTCHA Verification",
                description=(
                    "Type the code shown in the image.\nClick **Submit Answer** when ready."
                ),
                color=COLORS.NEUTRAL,
            )
            embed.set_image(url="attachment://captcha.png")

            submit_view = _CaptchaSubmitView(answer=answer, cfg=cfg_dict, guild=guild)
            await interaction.response.send_message(
                embed=embed,
                view=submit_view,
                file=discord.File(image, filename="captcha.png"),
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
