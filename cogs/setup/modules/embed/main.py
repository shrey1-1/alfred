# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

import json

from cogs.setup.modules._header import *


class EmbedMixin(MixinMeta):
    @group(
        name="embed",
        description="Create and manage custom embeds.",
        invoke_without_command=True,
    )
    async def embed_group(
        self,
        ctx: Context,
    ) -> None:
        await ctx.send_help(ctx.command)

    @embed_group.command(
        name="wizard",
        aliases=["builder", "build"],
        description="Open an interactive embed builder and save it as a reusable template.",
        brief="welcome",
    )
    @FakePerms("manage_guild")
    async def embed_wizard(
        self,
        ctx: Context,
        *,
        name: str,
    ) -> None:
        if len(name) > 64:
            return await ctx.error("Name must be 64 characters or less.")
        from cogs.setup.modules.embed.wizard import EmbedWizardView

        await EmbedWizardView.start(ctx, name)

    @embed_group.command(
        name="create",
        description="Create a new embed and send it to a channel.",
        brief="#announcements {embed}$v{title: Hello!}$v{description: World}",
    )
    @FakePerms("manage_messages")
    async def embed_create(
        self,
        ctx: Context,
        channel: discord.TextChannel,
        *,
        code: str,
    ) -> None:
        try:
            from bot.slug.parser.TagScript.converters.converter import EmbedConverter

            response = await EmbedConverter().convert(ctx, code)
            view = response.layout_view or response.view
            content = None if (response.layout_view and not response.embeds) else response.content
            msg = None
            if response.embeds:
                msg = await channel.send(content=content, embeds=response.embeds, view=view)
            elif content or view:
                msg = await channel.send(content, view=view)
            if msg:
                await ctx.approve(await ctx.tr("config.embed.sent", channel=channel.mention))
        except Exception as e:
            await ctx.error(await ctx.tr("config.embed.invalid", error=e))

    @embed_group.command(
        name="edit",
        description="Edit an existing embed message.",
        brief="https://discord.com/channels/... {embed}$v{title: Updated}",
    )
    @FakePerms("manage_messages")
    async def embed_edit(
        self,
        ctx: Context,
        message: discord.Message,
        *,
        code: str,
    ) -> None:
        if message.guild != ctx.guild:
            return await ctx.error(await ctx.tr("config.embed.not_my_message"))
        if message.author != ctx.guild.me:
            return await ctx.error(await ctx.tr("config.embed.not_my_message"))
        try:
            from bot.slug.parser.TagScript.converters.converter import EmbedConverter

            response = await EmbedConverter().convert(ctx, code)
            view = response.layout_view or response.view
            content = None if (response.layout_view and not response.embeds) else response.content
            if response.embeds:
                await message.edit(content=content, embeds=response.embeds, view=view)
            elif content:
                await message.edit(content=content)
            await ctx.approve(await ctx.tr("config.embed.updated"))
        except Exception as e:
            await ctx.error(await ctx.tr("config.embed.invalid", error=e))

    @embed_group.command(
        name="copy",
        description="Copy an embed from a message as embed code.",
        brief="https://discord.com/channels/...",
    )
    async def embed_copy(
        self,
        ctx: Context,
        message: discord.Message,
    ) -> None:
        if message.guild != ctx.guild:
            return await ctx.error(await ctx.tr("config.embed.no_embeds"))
        if not message.embeds and not message.content:
            return await ctx.error(await ctx.tr("config.embed.no_embeds"))

        parts: list[str] = []
        if message.content:
            parts.append(f"{{content: {message.content}}}")

        for embed in message.embeds:
            parts.append("{embed}")
            if embed.title:
                parts.append(f"{{title: {embed.title}}}")
            if embed.description:
                parts.append(f"{{description: {embed.description}}}")
            if embed.url:
                parts.append(f"{{url: {embed.url}}}")
            if embed.color is not None:
                parts.append(f"{{color: #{embed.color.value:06x}}}")
            if embed.author and embed.author.name:
                author_parts = [embed.author.name]
                if embed.author.icon_url:
                    author_parts.append(embed.author.icon_url)
                parts.append(f"{{author: {' && '.join(author_parts)}}}")
            if embed.thumbnail and embed.thumbnail.url:
                parts.append(f"{{thumbnail: {embed.thumbnail.url}}}")
            if embed.image and embed.image.url:
                parts.append(f"{{image: {embed.image.url}}}")
            for field in embed.fields:
                field_parts = [field.name, field.value, "true" if field.inline else "false"]
                parts.append(f"{{field: {' && '.join(field_parts)}}}")
            if embed.footer and embed.footer.text:
                footer_parts = [embed.footer.text]
                if embed.footer.icon_url:
                    footer_parts.append(embed.footer.icon_url)
                parts.append(f"{{footer: {' && '.join(footer_parts)}}}")
            if embed.timestamp:
                parts.append("{timestamp: true}")

        if message.components:
            from bot.slug.parser.TagScript.serializer import serialize_component
            import json

            for comp in message.components:
                data = serialize_component(comp)
                if data:
                    if data.get("type") == "actionrow":
                        for child in data.get("children", []):
                            if child.get("type") == "button":
                                style_map = {
                                    "primary": "blue",
                                    "secondary": "grey",
                                    "success": "green",
                                    "danger": "red",
                                    "link": "url",
                                }
                                style = style_map.get(child.get("style", "grey"), "grey")
                                label = child.get("label", "")
                                custom_id = child.get("custom_id", "")
                                url = child.get("url", "")
                                emoji = child.get("emoji", {})
                                emoji_str = ""
                                if emoji:
                                    if emoji.get("id"):
                                        emoji_str = f"<{'a' if emoji.get('animated') else ''}:{emoji.get('name')}:{emoji.get('id')}>"
                                    else:
                                        emoji_str = emoji.get("name", "")
                                if url:
                                    parts.append(
                                        f"{{button: {label} && {url} && {style}{' && ' + emoji_str if emoji_str else ''}}}"
                                    )
                                else:
                                    parts.append(
                                        f"{{button: {label} && {custom_id} && {style}{' && ' + emoji_str if emoji_str else ''}}}"
                                    )
                    elif data.get("type") == "container":
                        parts.append(f"{{container: {json.dumps(data, ensure_ascii=False)}}}")

        code = "".join(parts)
        if len(code) > 1900:
            file = discord.File(
                fp=__import__("io").BytesIO(code.encode("utf-8")),
                filename="embed.tagscript",
            )
            return await ctx.send(file=file)
        await ctx.send(f"```\n{code}\n```")

    @embed_group.command(
        name="clone",
        description="Clone an embed from a message to another channel.",
        brief="https://discord.com/channels/... #announcements",
    )
    @FakePerms("manage_messages")
    async def embed_clone(
        self,
        ctx: Context,
        message: discord.Message,
        channel: discord.TextChannel,
    ) -> None:
        if message.guild != ctx.guild:
            return await ctx.error(await ctx.tr("config.embed.nothing_to_clone"))
        if not message.embeds and not message.content:
            return await ctx.error(await ctx.tr("config.embed.nothing_to_clone"))
        await channel.send(
            content=message.content or None,
            embeds=message.embeds or [],
        )
        await ctx.approve(await ctx.tr("config.embed.cloned", channel=channel.mention))

    @embed_group.command(
        name="import",
        description="Import a JSON embed and send it to a channel.",
        brief='#announcements {"title": "Hello"}',
    )
    @FakePerms("manage_messages")
    async def embed_import(
        self,
        ctx: Context,
        channel: discord.TextChannel,
        *,
        json_data: str,
    ) -> None:
        import json

        try:
            data = json.loads(json_data)
            embed = discord.Embed.from_dict(data)
            await channel.send(embed=embed)
            await ctx.approve(await ctx.tr("config.embed.sent", channel=channel.mention))
        except Exception as e:
            await ctx.error(await ctx.tr("config.embed.invalid_json", error=e))

    @embed_group.command(
        name="list",
        description="List saved embed templates for this server.",
    )
    async def embed_list(
        self,
        ctx: Context,
    ) -> None:
        rows = await self.bot.db.fetch(
            "SELECT id, name, kind, updated_at FROM dashboard.embeds WHERE guild_id = $1 ORDER BY updated_at DESC",
            ctx.guild.id,
        )
        if not rows:
            return await ctx.error("No embed templates saved. Use `embed save` or the dashboard.")
        lines = [
            f"`{r['name']}` · {r['kind'].upper()} · <t:{int(r['updated_at'].timestamp())}:R>"
            for r in rows
        ]
        embed = discord.Embed(
            title=f"Embed Templates ({len(rows)})",
            description="\n".join(lines)[:4000],
            color=COLORS.NEUTRAL,
        )
        await ctx.send(embed=embed)

    @embed_group.command(
        name="send",
        description="Send a saved embed template to a channel.",
        brief="my welcome embed #announcements",
    )
    @FakePerms("manage_messages")
    async def embed_send(
        self,
        ctx: Context,
        *,
        args: str,
    ) -> None:
        channel: discord.TextChannel | None = None
        name = args.strip()
        parts = name.rsplit(" ", 1)
        if len(parts) == 2:
            try:
                channel = await commands.TextChannelConverter().convert(ctx, parts[1])
                name = parts[0].strip()
            except commands.BadArgument:
                pass
        channel = channel or ctx.channel
        if not name:
            return await ctx.error("Template name required.")
        row = await self.bot.db.fetchrow(
            "SELECT kind, payload FROM dashboard.embeds WHERE guild_id = $1 AND name = $2",
            ctx.guild.id,
            name,
        )
        if row is None:
            return await ctx.error(f"No template named `{name}`.")
        payload = row["payload"] if isinstance(row["payload"], dict) else json.loads(row["payload"])
        code = payload.get("code")
        if not code:
            return await ctx.error(
                "Template has no TagScript code (saved before code generation). Resave from the dashboard."
            )
        try:
            from bot.slug.parser.TagScript.converters.converter import EmbedConverter

            response = await EmbedConverter().convert(ctx, code)
        except Exception as e:
            return await ctx.error(f"Failed to render template: {e}")
        view = response.layout_view or response.view
        content = None if (response.layout_view and not response.embeds) else response.content
        try:
            if response.embeds:
                msg = await channel.send(content=content, embeds=response.embeds, view=view)
            elif content or view:
                msg = await channel.send(content, view=view)
            else:
                return await ctx.error("Template is empty.")

            for emoji in response.reactions:
                try:
                    await msg.add_reaction(emoji)
                except discord.HTTPException:
                    pass

            await ctx.approve(f"Sent `{name}` to {channel.mention}.")
        except discord.Forbidden:
            await ctx.error(f"Missing permission to send in {channel.mention}.")

    @embed_group.command(
        name="save",
        description="Save TagScript embed code as a named template.",
        brief="welcome {embed}$v{title: Hi}$v{description: ...}",
    )
    @FakePerms("manage_guild")
    async def embed_save(
        self,
        ctx: Context,
        name: str,
        *,
        code: str,
    ) -> None:
        if len(name) > 64:
            return await ctx.error("Name must be 64 characters or less.")
        try:
            from bot.slug.parser.TagScript.converters.converter import EmbedConverter

            await EmbedConverter().convert(ctx, code)
        except Exception as e:
            return await ctx.error(f"Invalid embed code: {e}")
        payload = {"code": code, "cv2": False}
        try:
            await self.bot.db.execute(
                """
                INSERT INTO dashboard.embeds (guild_id, name, kind, payload, created_by)
                VALUES ($1, $2, 'embed', $3::jsonb, $4)
                ON CONFLICT (guild_id, name)
                DO UPDATE SET payload = EXCLUDED.payload, updated_at = NOW()
                """,
                ctx.guild.id,
                name,
                json.dumps(payload),
                ctx.author.id,
            )
        except Exception as e:
            return await ctx.error(f"Could not save: {e}")
        await ctx.approve(f"Saved template `{name}`. Send with `{ctx.prefix}embed send {name}`.")

    @embed_group.command(
        name="delete",
        description="Delete a saved embed template.",
        brief="welcome",
    )
    @FakePerms("manage_guild")
    async def embed_delete(
        self,
        ctx: Context,
        *,
        name: str,
    ) -> None:
        res = await self.bot.db.execute(
            "DELETE FROM dashboard.embeds WHERE guild_id = $1 AND name = $2",
            ctx.guild.id,
            name,
        )
        if res == "DELETE 0":
            return await ctx.error(f"No template named `{name}`.")
        await ctx.approve(f"Deleted template `{name}`.")

    @embed_group.command(
        name="rename",
        description="Rename a saved embed template.",
        brief="oldname newname",
    )
    @FakePerms("manage_guild")
    async def embed_rename(
        self,
        ctx: Context,
        old_name: str,
        new_name: str,
    ) -> None:
        if len(new_name) > 64:
            return await ctx.error("Name must be 64 characters or less.")
        try:
            res = await self.bot.db.execute(
                "UPDATE dashboard.embeds SET name = $3, updated_at = NOW() WHERE guild_id = $1 AND name = $2",
                ctx.guild.id,
                old_name,
                new_name,
            )
        except Exception as e:
            return await ctx.error(f"Could not rename (already exists?): {e}")
        if res == "UPDATE 0":
            return await ctx.error(f"No template named `{old_name}`.")
        await ctx.approve(f"Renamed `{old_name}` → `{new_name}`.")

    async def _h_embed_send(self, data: dict) -> dict:
        guild_id = int(data.get("guild_id", 0))
        actor_id = int(data.get("actor_id", 0))
        target_str = data.get("target")
        type_ = data.get("type", "channel")
        payload = data.get("payload", {})

        guild = self.bot.get_guild(guild_id)
        if not guild:
            return {"ok": False, "error": "Guild not found"}

        actor = guild.get_member(actor_id)

        code = payload.get("code")
        if not code:
            return {"ok": False, "error": "No tagscript code found"}

        class DummyContext:
            def __init__(self, bot, guild, author, channel):
                self.bot = bot
                self.guild = guild
                self.author = author
                self.channel = channel
                self.message = None

        channel = None
        webhook = None

        if type_ == "channel":
            try:
                channel = guild.get_channel(int(target_str))
                if not channel:
                    return {"ok": False, "error": "Channel not found"}
            except ValueError:
                return {"ok": False, "error": "Invalid channel ID"}
        elif type_ == "webhook":
            try:
                from aiohttp import ClientSession

                webhook = discord.Webhook.from_url(target_str, session=self.bot.session)
            except Exception:
                return {"ok": False, "error": "Invalid webhook URL"}

        ctx = DummyContext(self.bot, guild, actor or guild.me, channel)
        try:
            from bot.slug.parser.TagScript.converters.converter import EmbedConverter

            response = await EmbedConverter().convert(ctx, code)
        except Exception as e:
            return {"ok": False, "error": str(e)}

        view = response.layout_view or response.view
        content = None if (response.layout_view and not response.embeds) else response.content

        try:
            if type_ == "channel":
                if response.embeds:
                    await channel.send(content=content, embeds=response.embeds, view=view)
                elif content or view:
                    await channel.send(content, view=view)
            elif type_ == "webhook":
                if response.embeds:
                    await webhook.send(
                        content=content,
                        embeds=response.embeds,
                        view=view,
                        username="Embed Template",
                    )
                elif content or view:
                    await webhook.send(content=content, view=view, username="Embed Template")
            return {"ok": True}
        except Exception as e:
            return {"ok": False, "error": str(e)}
