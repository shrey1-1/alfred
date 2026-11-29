# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.

import discord
from discord.ext.commands import (
    Cog,
    group,
)
from discord import (
    ButtonStyle,
    Color,
    Member,
    Message,
    PermissionOverwrite,
    Role,
)
from discord.ui import (
    Button,
    Container,
    LayoutView,
    ActionRow,
    TextDisplay,
)
from bot.slug.compat import MixinMeta
from bot.slug.compat import Context
from bot.slug.compat import FakePerms
from bot.slug.compat import log
import asyncio
import time

HONEYPOT_SYSTEM_PROMPT = """You are an ultra-fast spam detection system.
You are evaluating a message sent to a honeypot channel.
If the message or image CLEARLY contains any of the following, reply exactly with 'YES':
- 18+ promotions / NSFW Discord links
- Crypto / money-making scams
- Phishing links or free nitro scams
- Malicious QR codes

If it is just a normal human user, a random meme, a random picture, or anything ambiguous, reply exactly with 'NO'.
DO NOT say YES unless you are absolutely sure it is a scam or spam.

Respond ONLY with YES or NO, nothing else.
"""


class HoneypotMixin(MixinMeta):
    """Honeypot Anti-Spam System."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.honeypot_ratelimits = {}

    @group(
        name="honeypot",
        invoke_without_command=True,
        aliases=["hp"],
        description="Manage the Anti-Spam Honeypot channel.",
    )
    async def honeypot(self, ctx: Context):
        await ctx.send_help(ctx.command)

    @honeypot.command(name="setup", description="Setup the honeypot channel.")
    @FakePerms("manage_guild")
    async def honeypot_setup(self, ctx: Context):
        overwrites = {
            ctx.guild.default_role: PermissionOverwrite(
                read_messages=True, send_messages=True, attach_files=True, embed_links=True
            ),
            ctx.guild.me: PermissionOverwrite(
                read_messages=True, send_messages=True, manage_messages=True, manage_channels=True
            ),
        }

        channel = await ctx.guild.create_text_channel(
            name="chat",
            topic="General conversation channel.",
            overwrites=overwrites,
            reason="Honeypot Setup",
        )

        text = (
            "This channel is reserved for automated security monitoring and is not intended for regular use. "
            "Messages sent here are treated as suspicious activity and may trigger automatic moderation. "
            "If you are a legitimate member, simply ignore this channel and use the appropriate channels for communication."
        )

        container = Container(accent_colour=Color.red())

        container.add_item(TextDisplay(text))

        container.add_item(
            ActionRow(
                Button(
                    label="Caught: 0",
                    style=ButtonStyle.danger,
                    disabled=True,
                    custom_id="honeypot_caught_btn",
                )
            )
        )

        view = LayoutView()
        view.add_item(container)
        msg = await channel.send(view=view)
        await self.bot.db.execute(
            """
            INSERT INTO public.honeypot_config (guild_id, channel_id, message_id)
            VALUES ($1, $2, $3)
            ON CONFLICT (guild_id) DO UPDATE
            SET channel_id = EXCLUDED.channel_id, message_id = EXCLUDED.message_id
            """,
            ctx.guild.id,
            channel.id,
            msg.id,
        )

        await ctx.approve(f"Honeypot channel {channel.mention} created successfully.")

    @honeypot.command(name="disable", description="Disable the honeypot and delete the channel.")
    @FakePerms("manage_guild")
    async def honeypot_disable(self, ctx: Context):
        record = await self.bot.db.fetchrow(
            "SELECT channel_id FROM public.honeypot_config WHERE guild_id = $1", ctx.guild.id
        )
        if record and record["channel_id"]:
            channel = ctx.guild.get_channel(record["channel_id"])
            if channel:
                try:
                    await channel.delete(reason="Honeypot Disabled")
                except:
                    pass

        await self.bot.db.execute(
            "DELETE FROM public.honeypot_config WHERE guild_id = $1", ctx.guild.id
        )
        await ctx.approve("Honeypot disabled successfully.")

    @honeypot.command(
        name="action", brief="mute/role", description="Set the punish action: 'mute' or 'role'."
    )
    @FakePerms("manage_guild")
    async def honeypot_action(self, ctx: Context, action: str):
        action = action.lower()
        if action not in ["mute", "role"]:
            return await ctx.warn("Action must be `mute` or `role`.")

        await self.bot.db.execute(
            """
            INSERT INTO public.honeypot_config (guild_id, action_type)
            VALUES ($1, $2)
            ON CONFLICT (guild_id) DO UPDATE
            SET action_type = EXCLUDED.action_type
            """,
            ctx.guild.id,
            action,
        )
        await ctx.approve(f"Honeypot action set to `{action}`.")

    @honeypot.command(
        name="role",
        brief="@quarantine",
        description="Set the role to give if action is set to 'role'.",
    )
    @FakePerms("manage_guild")
    async def honeypot_role(self, ctx: Context, *, role: Role):
        await self.bot.db.execute(
            """
            INSERT INTO public.honeypot_config (guild_id, role_id)
            VALUES ($1, $2)
            ON CONFLICT (guild_id) DO UPDATE
            SET role_id = EXCLUDED.role_id
            """,
            ctx.guild.id,
            role.id,
        )
        await ctx.approve(f"Honeypot punish role set to {role.mention}.")

    @Cog.listener("on_message")
    async def honeypot_message_listener(self, message: Message):
        if message.author.bot or not message.guild:
            return
        config = await self.bot.db.fetchrow(
            "SELECT * FROM public.honeypot_config WHERE guild_id = $1", message.guild.id
        )
        if not config or config["channel_id"] != message.channel.id:
            return
        import base64

        content_payload = [{"type": "text", "text": f"User's message: '{message.content}'"}]
        for att in message.attachments[:3]:
            if att.content_type and att.content_type.startswith("image/"):
                try:
                    img_data = await att.read()
                    b64_img = base64.b64encode(img_data).decode("utf-8")
                    content_payload.append(
                        {
                            "type": "image_url",
                            "image_url": {"url": f"data:{att.content_type};base64,{b64_img}"},
                        }
                    )
                except:
                    pass

        try:
            await message.delete()
        except:
            pass

        if message.author.guild_permissions.manage_guild:
            return
        if not hasattr(self, "honeypot_ratelimits"):
            self.honeypot_ratelimits = {}

        user_key = f"{message.guild.id}-{message.author.id}"
        now = time.time()

        if user_key not in self.honeypot_ratelimits:
            self.honeypot_ratelimits[user_key] = []

        self.honeypot_ratelimits[user_key] = [
            t for t in self.honeypot_ratelimits[user_key] if now - t < 10
        ]
        self.honeypot_ratelimits[user_key].append(now)

        if len(self.honeypot_ratelimits[user_key]) > 3:
            await self._punish_spammer(message.author, config)
            return
        from bot.slug.ai_clients import MistralVisionClient

        client = MistralVisionClient("mistral-small-latest")

        messages = [
            {"role": "system", "content": HONEYPOT_SYSTEM_PROMPT},
            {"role": "user", "content": content_payload},
        ]

        try:
            answer, _ = await client.generate(messages, timeout=10)
            if answer and answer.strip().upper() == "YES":
                await self._punish_spammer(message.author, config)
        except Exception:
            log.exception(
                "Honeypot scam classification failed for guild=%s user=%s",
                message.guild.id,
                message.author.id,
            )

    async def _punish_spammer(self, member: Member, config: dict):
        action = config.get("action_type", "mute")

        if action == "mute":
            from datetime import timedelta

            try:
                await member.timeout(timedelta(days=7), reason="Honeypot Trap")
            except:
                pass
        elif action == "role":
            role_id = config.get("role_id")
            if role_id:
                role = member.guild.get_role(role_id)
                if role:
                    try:
                        await member.add_roles(role, reason="Honeypot Trap")
                    except:
                        pass

        new_count = config["caught_count"] + 1
        await self.bot.db.execute(
            "UPDATE public.honeypot_config SET caught_count = $1 WHERE guild_id = $2",
            new_count,
            member.guild.id,
        )

        asyncio.create_task(self._purge_recent_messages(member))

        channel = member.guild.get_channel(config["channel_id"])
        if channel:
            try:
                msg = await channel.fetch_message(config["message_id"])
                text = (
                    "This channel is reserved for automated security monitoring and is not intended for regular use. "
                    "Messages sent here are treated as suspicious activity and may trigger automatic moderation. "
                    "If you are a legitimate member, simply ignore this channel and use the appropriate channels for communication."
                )
                container = Container(
                    accent_colour=Color.red(),
                )
                container.add_item(TextDisplay(text))
                container.add_item(
                    ActionRow(
                        Button(
                            label=f"Caught: {new_count}",
                            style=ButtonStyle.danger,
                            disabled=True,
                            custom_id="honeypot_caught_btn",
                        )
                    )
                )
                view = LayoutView()
                view.add_item(container)
                await msg.edit(view=view)
            except:
                pass

    async def _purge_recent_messages(
        self,
        member: Member,
        limit: int = 10,
    ):
        guild = member.guild
        me = guild.me
        for channel in guild.text_channels:
            perms = channel.permissions_for(me)
            if not (perms.manage_messages and perms.read_message_history):
                continue
            try:
                await channel.purge(
                    limit=limit,
                    check=lambda m: m.author.id == member.id,
                )
            except (discord.Forbidden, discord.HTTPException):
                pass
            except Exception:
                log.exception(
                    "Honeypot cross-channel purge failed in channel=%s guild=%s",
                    channel.id,
                    guild.id,
                )
            await asyncio.sleep(0.75)
