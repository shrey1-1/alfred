# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

import json

import discord
from discord import (
    ButtonStyle,
    Interaction,
    TextStyle,
)
from discord.ui import (
    Button,
    Modal,
    TextInput,
    View,
    button,
)

from bot.slug.parser.parser import EmbedParser
from bot.slug.compat import COLORS, CLIENT, EMOJIS


def build_embed_code(
    content: str | None,
    embed: discord.Embed,
) -> str:
    parts: list[str] = []
    if content:
        parts.append(f"{{content: {content}}}")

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
        field_parts = [
            field.name,
            field.value,
            "true" if field.inline else "false",
        ]
        parts.append(f"{{field: {' && '.join(field_parts)}}}")
    if embed.footer and embed.footer.text:
        footer_parts = [embed.footer.text]
        if embed.footer.icon_url:
            footer_parts.append(embed.footer.icon_url)
        parts.append(f"{{footer: {' && '.join(footer_parts)}}}")
    if embed.timestamp:
        parts.append("{timestamp: true}")

    return "".join(parts)


def load_embed_code(
    code: str,
) -> tuple[str | None, discord.Embed]:
    try:
        response = EmbedParser().parse(code)
    except Exception:
        return None, discord.Embed()
    embed = response.embeds[0] if response.embeds else discord.Embed()
    return response.content, embed


def _is_empty(
    embed: discord.Embed,
) -> bool:
    return not (
        embed.title
        or embed.description
        or embed.fields
        or (embed.author and embed.author.name)
        or (embed.footer and embed.footer.text)
        or (embed.image and embed.image.url)
        or (embed.thumbnail and embed.thumbnail.url)
    )


def _first_upload_url(
    upload,
) -> str | None:
    files = getattr(upload, "attachments", None) or getattr(upload, "values", None) or []
    for item in files:
        url = getattr(item, "url", None)
        if url:
            return url
    return None


class _BasicInfoModal(Modal, title="Edit Basic Information"):
    def __init__(
        self,
        parent: "EmbedWizardView",
    ) -> None:
        super().__init__()
        self.parent = parent
        self.field_title = TextInput(
            label="Title",
            style=TextStyle.short,
            required=False,
            max_length=256,
            default=parent.embed.title or None,
        )
        self.field_description = TextInput(
            label="Description",
            style=TextStyle.paragraph,
            required=False,
            max_length=4000,
            default=parent.embed.description or None,
        )
        self.field_color = TextInput(
            label="Hex Color",
            style=TextStyle.short,
            required=False,
            max_length=7,
            placeholder="#5865F2",
            default=(
                f"#{parent.embed.color.value:06x}" if parent.embed.color is not None else None
            ),
        )
        self.field_url = TextInput(
            label="Title URL",
            style=TextStyle.short,
            required=False,
            max_length=512,
            placeholder="https://...",
            default=parent.embed.url or None,
        )
        for item in (
            self.field_title,
            self.field_description,
            self.field_color,
            self.field_url,
        ):
            self.add_item(item)

    async def on_submit(
        self,
        interaction: Interaction,
    ) -> None:
        self.parent.embed.title = self.field_title.value or None
        self.parent.embed.description = self.field_description.value or None
        self.parent.embed.url = self.field_url.value.strip() or None
        raw_color = self.field_color.value.strip().replace("#", "")
        if raw_color:
            try:
                self.parent.embed.color = discord.Color(int(raw_color, 16))
            except ValueError:
                pass
        else:
            self.parent.embed.color = None
        await self.parent.commit(interaction)


class _AuthorModal(Modal, title="Edit Author"):
    def __init__(
        self,
        parent: "EmbedWizardView",
    ) -> None:
        super().__init__()
        self.parent = parent
        author = parent.embed.author
        self.field_name = TextInput(
            label="Author Name",
            style=TextStyle.short,
            required=False,
            max_length=256,
            default=(author.name if author else None) or None,
        )
        self.field_icon = TextInput(
            label="Author Icon URL",
            style=TextStyle.short,
            required=False,
            max_length=512,
            placeholder="https://...",
            default=(author.icon_url if author else None) or None,
        )
        for item in (
            self.field_name,
            self.field_icon,
        ):
            self.add_item(item)

    async def on_submit(
        self,
        interaction: Interaction,
    ) -> None:
        name = self.field_name.value.strip()
        icon = self.field_icon.value.strip()
        if name:
            self.parent.embed.set_author(
                name=name,
                icon_url=icon if icon.startswith("http") else None,
            )
        else:
            self.parent.embed.remove_author()
        await self.parent.commit(interaction)


class _FooterModal(Modal, title="Edit Footer"):
    def __init__(
        self,
        parent: "EmbedWizardView",
    ) -> None:
        super().__init__()
        self.parent = parent
        footer = parent.embed.footer
        self.field_text = TextInput(
            label="Footer Text",
            style=TextStyle.short,
            required=False,
            max_length=2048,
            default=(footer.text if footer else None) or None,
        )
        self.field_icon = TextInput(
            label="Footer Icon URL",
            style=TextStyle.short,
            required=False,
            max_length=512,
            placeholder="https://...",
            default=(footer.icon_url if footer else None) or None,
        )
        self.field_timestamp = TextInput(
            label="Timestamp (true / false)",
            style=TextStyle.short,
            required=False,
            max_length=5,
            default="true" if parent.embed.timestamp else None,
        )
        for item in (
            self.field_text,
            self.field_icon,
            self.field_timestamp,
        ):
            self.add_item(item)

    async def on_submit(
        self,
        interaction: Interaction,
    ) -> None:
        text = self.field_text.value.strip()
        icon = self.field_icon.value.strip()
        if text:
            self.parent.embed.set_footer(
                text=text,
                icon_url=icon if icon.startswith("http") else None,
            )
        else:
            self.parent.embed.remove_footer()
        if self.field_timestamp.value.strip().lower() == "true":
            self.parent.embed.timestamp = discord.utils.utcnow()
        else:
            self.parent.embed.timestamp = None
        await self.parent.commit(interaction)


class _ImagesModal(Modal, title="Edit Images"):
    def __init__(
        self,
        parent: "EmbedWizardView",
    ) -> None:
        super().__init__()
        self.parent = parent
        self.image_upload = discord.ui.FileUpload(
            required=False,
        )
        self.thumbnail_upload = discord.ui.FileUpload(
            required=False,
        )
        self.add_item(
            discord.ui.Label(
                text="Image",
                description="Upload an image to show in the embed body.",
                component=self.image_upload,
            )
        )
        self.add_item(
            discord.ui.Label(
                text="Thumbnail",
                description="Upload a small image to show in the top-right.",
                component=self.thumbnail_upload,
            )
        )

    async def on_submit(
        self,
        interaction: Interaction,
    ) -> None:
        image_url = _first_upload_url(self.image_upload)
        thumbnail_url = _first_upload_url(self.thumbnail_upload)
        if image_url:
            self.parent.embed.set_image(url=image_url)
        if thumbnail_url:
            self.parent.embed.set_thumbnail(url=thumbnail_url)
        await self.parent.commit(interaction)


class _FieldModal(Modal, title="Add Field"):
    def __init__(
        self,
        parent: "EmbedWizardView",
    ) -> None:
        super().__init__()
        self.parent = parent
        self.field_name = TextInput(
            label="Field Name",
            style=TextStyle.short,
            required=True,
            max_length=256,
        )
        self.field_value = TextInput(
            label="Field Value",
            style=TextStyle.paragraph,
            required=True,
            max_length=1024,
        )
        self.field_inline = TextInput(
            label="Inline (true / false)",
            style=TextStyle.short,
            required=False,
            max_length=5,
            default="false",
        )
        for item in (
            self.field_name,
            self.field_value,
            self.field_inline,
        ):
            self.add_item(item)

    async def on_submit(
        self,
        interaction: Interaction,
    ) -> None:
        if len(self.parent.embed.fields) >= 25:
            return await interaction.response.send_message(
                "This embed already has the maximum of 25 fields.",
                ephemeral=True,
            )
        self.parent.embed.add_field(
            name=self.field_name.value,
            value=self.field_value.value,
            inline=self.field_inline.value.strip().lower() == "true",
        )
        await self.parent.commit(interaction)


class _ContentModal(Modal, title="Edit Message Content"):
    def __init__(
        self,
        parent: "EmbedWizardView",
    ) -> None:
        super().__init__()
        self.parent = parent
        self.field_content = TextInput(
            label="Message Content",
            style=TextStyle.paragraph,
            required=False,
            max_length=2000,
            default=parent.content or None,
        )
        self.add_item(self.field_content)

    async def on_submit(
        self,
        interaction: Interaction,
    ) -> None:
        self.parent.content = self.field_content.value or None
        await self.parent.commit(interaction)


class EmbedWizardView(View):
    def __init__(
        self,
        bot,
        guild_id: int,
        author_id: int,
        name: str,
        content: str | None,
        embed: discord.Embed,
    ) -> None:
        super().__init__(timeout=600)
        self.bot = bot
        self.guild_id = guild_id
        self.author_id = author_id
        self.name = name
        self.content = content
        self.embed = embed
        self.message: discord.Message | None = None
        self.add_item(
            Button(
                label="need help? join the support server!",
                style=ButtonStyle.link,
                url=CLIENT.SUPPORT_URL,
                row=4,
            )
        )

    @classmethod
    async def start(
        cls,
        ctx,
        name: str,
    ) -> None:
        content: str | None = None
        embed = discord.Embed()
        existing = await ctx.bot.db.fetchval(
            "SELECT payload FROM dashboard.embeds WHERE guild_id = $1 AND name = $2",
            ctx.guild.id,
            name,
        )
        if existing:
            try:
                data = json.loads(existing) if isinstance(existing, str) else existing
                if isinstance(data, dict) and data.get("code"):
                    content, embed = load_embed_code(data["code"])
            except Exception:
                pass

        view = cls(
            ctx.bot,
            ctx.guild.id,
            ctx.author.id,
            name,
            content,
            embed,
        )
        view.message = await ctx.send(
            content=view.content or None,
            embeds=[
                view.preview_embed(),
                view.info_embed(),
            ],
            view=view,
            allowed_mentions=discord.AllowedMentions.none(),
        )

    def info_embed(self) -> discord.Embed:
        return discord.Embed(
            description=(
                f"{EMOJIS.CONTEXT.APPROVE} successfully created an embed called: `{self.name}`\n"
                f"select from the buttons below for what you'd like to edit! "
                f"every change is saved automatically.\n\n"
                f"to use it on a command, reference it like this:\n"
                f"- `greet add #channel {{embed:{self.name}}}`\n"
                f"works on greet, leave, boost, level, tag, autoresponder and vanity."
            ),
            color=COLORS.NEUTRAL,
        )

    def preview_embed(self) -> discord.Embed:
        preview = self.embed.copy()
        if _is_empty(preview):
            preview.description = "Your embed is empty — use the buttons below to edit it."
            if preview.color is None:
                preview.color = COLORS.NEUTRAL
        return preview

    async def interaction_check(
        self,
        interaction: Interaction,
    ) -> bool:
        if interaction.user.id != self.author_id:
            await interaction.response.send_message(
                "This isn't your embed builder.",
                ephemeral=True,
            )
            return False
        return True

    async def commit(
        self,
        interaction: Interaction,
    ) -> None:
        code = build_embed_code(self.content, self.embed)
        payload = {
            "code": code,
            "cv2": False,
        }
        await self.bot.db.execute(
            """
            INSERT INTO dashboard.embeds (guild_id, name, kind, payload, created_by)
            VALUES ($1, $2, 'embed', $3::jsonb, $4)
            ON CONFLICT (guild_id, name)
            DO UPDATE SET payload = EXCLUDED.payload, updated_at = NOW()
            """,
            self.guild_id,
            self.name,
            json.dumps(payload),
            self.author_id,
        )
        try:
            await interaction.response.edit_message(
                content=self.content or "",
                embeds=[
                    self.preview_embed(),
                    self.info_embed(),
                ],
                view=self,
                allowed_mentions=discord.AllowedMentions.none(),
            )
        except discord.HTTPException:
            if self.message:
                try:
                    await self.message.edit(
                        content=self.content or "",
                        embeds=[
                            self.preview_embed(),
                            self.info_embed(),
                        ],
                        view=self,
                        allowed_mentions=discord.AllowedMentions.none(),
                    )
                except discord.HTTPException:
                    pass

    async def on_timeout(self) -> None:
        for item in self.children:
            if isinstance(item, Button) and item.style != ButtonStyle.link:
                item.disabled = True
        if self.message:
            try:
                await self.message.edit(view=self)
            except discord.HTTPException:
                pass

    @button(
        label="edit basic information (color / title / description)",
        style=ButtonStyle.secondary,
        row=0,
    )
    async def basic(
        self,
        interaction: Interaction,
        _: Button,
    ) -> None:
        await interaction.response.send_modal(_BasicInfoModal(self))

    @button(
        label="edit author",
        style=ButtonStyle.secondary,
        row=1,
    )
    async def author(
        self,
        interaction: Interaction,
        _: Button,
    ) -> None:
        await interaction.response.send_modal(_AuthorModal(self))

    @button(
        label="edit footer",
        style=ButtonStyle.secondary,
        row=1,
    )
    async def footer(
        self,
        interaction: Interaction,
        _: Button,
    ) -> None:
        await interaction.response.send_modal(_FooterModal(self))

    @button(
        label="edit images",
        style=ButtonStyle.secondary,
        row=1,
    )
    async def images(
        self,
        interaction: Interaction,
        _: Button,
    ) -> None:
        await interaction.response.send_modal(_ImagesModal(self))

    @button(
        label="add field",
        style=ButtonStyle.secondary,
        row=2,
    )
    async def add_field(
        self,
        interaction: Interaction,
        _: Button,
    ) -> None:
        await interaction.response.send_modal(_FieldModal(self))

    @button(
        label="edit content",
        style=ButtonStyle.secondary,
        row=2,
    )
    async def content_button(
        self,
        interaction: Interaction,
        _: Button,
    ) -> None:
        await interaction.response.send_modal(_ContentModal(self))

    @button(
        label="clear fields",
        style=ButtonStyle.danger,
        row=2,
    )
    async def clear_fields(
        self,
        interaction: Interaction,
        _: Button,
    ) -> None:
        self.embed.clear_fields()
        await self.commit(interaction)

    @button(
        label="done",
        style=ButtonStyle.success,
        row=3,
    )
    async def done(
        self,
        interaction: Interaction,
        _: Button,
    ) -> None:
        for item in self.children:
            if isinstance(item, Button) and item.style != ButtonStyle.link:
                item.disabled = True
        self.stop()
        done = discord.Embed(
            description=(
                f"{EMOJIS.CONTEXT.APPROVE} saved embed `{self.name}`.\n"
                f"use it anywhere with `{{embed:{self.name}}}` "
                f"or send it with `embed send {self.name}`."
            ),
            color=COLORS.NEUTRAL,
        )
        await interaction.response.edit_message(
            content=self.content or "",
            embeds=[
                self.preview_embed(),
                done,
            ],
            view=self,
            allowed_mentions=discord.AllowedMentions.none(),
        )
