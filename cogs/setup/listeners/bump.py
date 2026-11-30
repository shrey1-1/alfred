# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

import discord
from discord import Message, Member
from discord.ext import commands, tasks
import time

from bot.slug.compat import log
from bot.slug.compat import MixinMeta
from bot.slug.parser.TagScript.script import ActionExecutor, EmbedParser
import types


class BumpListenerMixin(MixinMeta):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.bump_reminder_loop.start()

    async def cog_unload(self):
        self.bump_reminder_loop.cancel()
        await super().cog_unload()

    @tasks.loop(minutes=1)
    async def bump_reminder_loop(self):
        await self.bot.wait_until_ready()
        try:
            rows = await self.bot.db.fetch(
                "SELECT guild_id, channel_id, embed_code FROM public.bump_settings WHERE channel_id IS NOT NULL AND embed_code IS NOT NULL"
            )
            for row in rows:
                guild_id = row["guild_id"]
                key = f"bump:next:{guild_id}"
                next_bump = await self.bot.redis.get(key)

                if next_bump and float(next_bump) <= time.time():
                    await self.bot.redis.delete(key)

                    guild = self.bot.get_guild(guild_id)
                    if not guild:
                        continue
                    channel = guild.get_channel(row["channel_id"])
                    if not channel:
                        continue

                    try:
                        fake_source = types.SimpleNamespace(
                            author=guild.me,
                            guild=guild,
                            channel=channel,
                        )
                        script = ActionExecutor._replace_placeholders(
                            row["embed_code"],
                            fake_source,
                        )
                        response = EmbedParser().parse(script)
                        view = response.layout_view or response.view
                        content = (
                            None
                            if (response.layout_view and not response.embeds)
                            else response.content
                        )

                        if response.embeds:
                            await channel.send(content=content, embeds=response.embeds, view=view)
                        elif content or view:
                            await channel.send(content, view=view)
                    except Exception as exc:
                        log.warning("bump reminder failed in guild %s: %s", guild_id, exc)
        except Exception as e:
            log.warning("bump reminder loop error: %s", e)

    @commands.Cog.listener("on_message")
    async def bump_thanks_listener(self, message: Message):
        if not message.guild or message.author.id != 302050872383242240:
            return

        if not message.embeds:
            return

        embed = message.embeds[0]
        if not embed.description or "Bump done" not in embed.description:
            return

        user = None
        if getattr(message, "interaction_metadata", None):
            user = message.interaction_metadata.user
        elif getattr(message, "interaction", None):
            user = message.interaction.user
        elif message.reference and getattr(message.reference, "cached_message", None):
            user = message.reference.cached_message.author

        row = await self.bot.db.fetchrow(
            "SELECT channel_id, embed_code, thank_code, role_id FROM public.bump_settings WHERE guild_id = $1",
            message.guild.id,
        )
        if not row:
            return

        if user and row["role_id"]:
            role = message.guild.get_role(row["role_id"])
            if role and isinstance(user, Member):
                try:
                    await user.add_roles(role, reason="Bumped the server")
                except discord.HTTPException:
                    pass

        if row["channel_id"] and row["embed_code"]:
            await self.bot.redis.set(f"bump:next:{message.guild.id}", time.time() + 7200)

        if row["thank_code"]:
            try:
                fake_source = types.SimpleNamespace(
                    author=user or message.guild.me,
                    guild=message.guild,
                    channel=message.channel,
                )

                script = ActionExecutor._replace_placeholders(
                    row["thank_code"],
                    fake_source,
                    target=user or message.guild.me,
                )
                response = EmbedParser().parse(script)
                view = response.layout_view or response.view
                content = (
                    None if (response.layout_view and not response.embeds) else response.content
                )

                if response.embeds:
                    await message.channel.send(content=content, embeds=response.embeds, view=view)
                elif content or view:
                    await message.channel.send(content, view=view)
            except Exception as exc:
                log.warning("bump thank message failed in guild %s: %s", message.guild.id, exc)
