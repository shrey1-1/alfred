# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Adapted to Alfred through .compat.
# ruff: noqa: F403, F405, E501, F401, UP007, UP035, UP045, B904, B006, B008, E731, E741, F841, B007, UP006, E722
from __future__ import annotations

from bot.slug.compat import *
from pathlib import PurePosixPath
from urllib.parse import urlparse

_CUSTOM_EMOJI_RE = re.compile(r"<(a?):(\w{2,32}):(\d{17,20})>")
_CDN_EMOJI_URL_RE = re.compile(
    r"https?://(?:cdn|media)\.discordapp\.(?:com|net)/emojis/(\d{17,20})\.(\w+)(\?\S*)?",
    re.IGNORECASE,
)


def _emoji_from_cdn_link(url: str, state: Any) -> Optional[PartialEmoji]:
    """A pasted Discord emoji link becomes the emoji itself, so animated ones stay animated."""
    match = _CDN_EMOJI_URL_RE.fullmatch(url)
    if not match:
        return None
    emoji_id, ext, query = match.groups()
    animated = ext.lower() == "gif" or "animated=true" in (query or "").lower()
    emoji = PartialEmoji(name="emoji", id=int(emoji_id), animated=animated)
    emoji._state = state
    return emoji


def _name_from_url(url: str) -> str:
    return PurePosixPath(urlparse(url).path).stem


# Discord sends a link with a label as [label](url), sometimes with <url> inside.
_MASKED_LINK_RE = re.compile(r"\[([^\]]*)\]\(<?(https?://[^\s<>]+?)>?\)")


class EmojiImage(Converter):
    """An emoji, an image link, or a labelled link [name](url) whose label names the emoji."""

    async def convert(self, ctx: Context, argument: str) -> PartialEmoji | PartialAttachment:
        label = None
        if match := _MASKED_LINK_RE.fullmatch(argument):
            label, argument = match.groups()

        with suppress(BadArgument):
            image = await commands.PartialEmojiConverter().convert(ctx, argument)
            if label:
                image.name = label
            return image

        image = _emoji_from_cdn_link(argument, ctx.bot._connection)
        if image is None:
            image = await PartialAttachment.convert(ctx, argument)
        if label:
            if isinstance(image, PartialEmoji):
                image.name = label
            else:
                image.filename = f"{label}.{image.extension}"
        return image


def _custom_emojis_from_message(message: Message) -> List[PartialEmoji]:
    found: List[PartialEmoji] = []
    seen: set[int] = set()
    state = getattr(message, "_state", None)
    for animated, name, emoji_id in _CUSTOM_EMOJI_RE.findall(message.content or ""):
        eid = int(emoji_id)
        if eid in seen:
            continue
        seen.add(eid)
        emoji = PartialEmoji(name=name, id=eid, animated=bool(animated))
        if state is not None:
            emoji._state = state
        found.append(emoji)
    return found


async def _emoji_or_attachment_fallback(ctx: Context) -> PartialEmoji | PartialAttachment:
    if ctx.replied_message:
        emojis = _custom_emojis_from_message(ctx.replied_message)
        if emojis:
            return emojis[0]
    return await PartialAttachment.fallback(ctx)


def safe_emoji_name(raw: str | None) -> str:
    """Discord requires 2-32 characters of [A-Za-z0-9_].

    Stripping the unsupported characters can leave a name too short — a single
    letter, or nothing at all — which Discord rejects as a regex mismatch.
    """
    cleaned = re.sub(r"[^a-zA-Z0-9_]", "", raw or "")[:32]
    if len(cleaned) < 2:
        cleaned = f"{cleaned}emoji"[:32]
    return cleaned


class EmojiMixin(MixinMeta):
    @group(
        aliases=["emote", "e"],
        description="Enlarge an emoji or view emoji commands.",
        brief=":kiss:",
        invoke_without_command=True,
    )
    async def emoji(self, ctx: Context, emoji: PartialEmoji | str) -> Message:
        if isinstance(emoji, str):
            url, name = unicode_emoji(emoji)
        else:
            url, name = emoji.url, emoji.name

        response = await self.bot.session.get(url, headers={"Accept-Encoding": "identity"})
        if not response.ok:
            return await ctx.send_help(ctx.command)

        buffer = await response.read()
        _, suffix = url_to_mime(url)

        image, suffix = await enlarge_emoji(buffer, suffix[1:])
        if not image:
            return await ctx.error(await ctx.tr("cogs.mod.emoji.process_failed"))

        filename = f"{re.sub(r'[^a-zA-Z0-9_]', '', name) or 'emoji'}.{suffix}"
        embed = Embed(color=COLORS.NEUTRAL)
        embed.set_image(url=f"attachment://{filename}")

        try:
            return await ctx.send(
                embed=embed,
                file=File(BytesIO(image), filename=filename),
            )
        except HTTPException:
            return await ctx.warn(await ctx.tr("cogs.mod.emoji.send_failed"))

    @emoji.group(
        name="add",
        aliases=[
            "upload",
            "steal",
        ],
        description="Add an emoji to the server.",
        invoke_without_command=True,
        brief=":slug: slug",
    )
    @FakePerms("manage_expressions")
    async def emoji_add(
        self,
        ctx: Context,
        image: EmojiImage = parameter(
            default=_emoji_or_attachment_fallback,
        ),
        *,
        name: Optional[Range[str, 2, 32]],
    ) -> Optional[Message]:

        if not image.url:
            return await ctx.send_help(ctx.command)

        if isinstance(image, PartialAttachment):
            if not image.is_image():
                return await ctx.warn(await ctx.tr("cogs.mod.emoji.not_an_image"))

        is_animated = image.animated if isinstance(image, PartialEmoji) else bool(image.is_gif())
        if sum(1 for e in ctx.guild.emojis if e.animated == is_animated) >= ctx.guild.emoji_limit:
            return await ctx.warn(await ctx.tr("cogs.mod.emoji.limit_reached"))

        try:
            if isinstance(image, PartialEmoji):
                buffer = await image.read()

                if not image.animated:
                    buffer = await convert_image(
                        buffer,
                        "png",
                    )

                emoji_name = safe_emoji_name(name or image.name)

                emoji = await ctx.guild.create_custom_emoji(
                    name=emoji_name,
                    image=buffer,
                    reason=f"Created by {ctx.author} ({ctx.author.id})",
                )

            else:
                buffer = image.buffer
                if not image.is_gif() and image.content_type == "image/webp":
                    buffer = await convert_image(
                        buffer,
                        "png",
                    )

                filename = image.filename.split(".")[0]
                if image.filename.startswith("unknown."):  # a pasted link, not an upload
                    filename = _name_from_url(image.url)

                emoji_name = safe_emoji_name(name or filename)

                emoji = await ctx.guild.create_custom_emoji(
                    name=emoji_name,
                    image=buffer,
                    reason=f"Created by {ctx.author} ({ctx.author.id})",
                )

        except RateLimited as exc:
            retry_after = timedelta(seconds=exc.retry_after)

            return await ctx.warn(
                await ctx.tr("cogs.mod.emoji.rate_limited", retry_after=precisedelta(retry_after))
            )

        except HTTPException as exc:
            return await ctx.warn(await ctx.tr("cogs.mod.emoji.add_failed", error=exc))

        return await ctx.approve(await ctx.tr("cogs.mod.emoji.added", emoji=emoji))

    @emoji.command(
        name="sticker", description="Convert a custom emoji to a sticker.", brief="slug :slug:"
    )
    @FakePerms("manage_expressions")
    async def emoji_sticker(
        self, ctx: Context, name: Optional[Range[str, 2, 32]], emoji: PartialEmoji
    ):
        if len(ctx.guild.stickers) == ctx.guild.sticker_limit:
            return await ctx.warn(await ctx.tr("cogs.mod.emoji.sticker_limit_reached"))

        try:
            sticker = await ctx.guild.create_sticker(
                name=name or emoji.name,
                description=await ctx.tr("cogs.mod.emoji.sticker_description"),
                emoji=str(emoji),
                file=File(BytesIO(await emoji.read())),
                reason=f"Created by {ctx.author} ({ctx.author.id})",
            )
        except RateLimited as exc:
            retry_after = timedelta(seconds=exc.retry_after)
            return await ctx.warn(
                await ctx.tr("cogs.mod.emoji.rate_limited", retry_after=precisedelta(retry_after))
            )

        except HTTPException as exc:
            return await ctx.warn(
                await ctx.tr("cogs.mod.emoji.sticker_create_failed"), codeblock(exc.text)
            )

        return await ctx.approve(
            await ctx.tr("cogs.mod.emoji.sticker_created", name=sticker.name, url=sticker.url)
        )

    @emoji.command(
        name="information",
        aliases=["i", "info", "details"],
        description="View detailed information about an emoji.",
        brief=":slug:",
    )
    async def emoji_information(self, ctx: Context, emoji: PartialEmoji) -> Message:
        button = Button(
            label=await ctx.tr("cogs.mod.emoji.info_button_label"),
            style=discord.ButtonStyle.gray,
            emoji=emoji,
            url=f"{emoji.url}",
        )

        embed = Embed(
            title=f"{emoji.name}",
        )
        embed.set_thumbnail(url=emoji.url)
        embed.add_field(
            name=await ctx.tr("cogs.mod.emoji.info_field_id"),
            value=f"-# **{EMOJIS.CONTEXT.ARROW} `{emoji.id}`**",
            inline=True,
        )
        embed.add_field(
            name=await ctx.tr("cogs.mod.emoji.info_field_animated"),
            value=f"-# **{EMOJIS.CONTEXT.ARROW} `{emoji.animated}`**",
            inline=True,
        )
        embed.add_field(
            name=await ctx.tr("cogs.mod.emoji.info_field_created_at"),
            value=f"-# **{EMOJIS.CONTEXT.ARROW} {format_dt(emoji.created_at, 'R')}**",
            inline=True,
        )
        embed.add_field(
            name=await ctx.tr("cogs.mod.emoji.info_field_code"),
            value=f"```\n{emoji}```",
            inline=False,
        )

        view = View()
        view.add_item(button)

        return await ctx.send(embed=embed, view=view)

    @emoji_add.command(
        name="reactions",
        aliases=[
            "reaction",
            "react",
        ],
        description="Add emojis from the reactions on a message.",
        brief="1475391601202171964",
    )
    @FakePerms("manage_expressions")
    async def emoji_add_reactions(
        self,
        ctx: Context,
        message: Optional[Message],
    ) -> Message:

        message = message or ctx.replied_message
        if not message:
            async for _message in ctx.channel.history(limit=25, before=ctx.message):
                if _message.reactions:
                    message = _message
                    break

        if not message:
            return await ctx.send_help(ctx.command)

        elif not message.reactions:
            return await ctx.warn(await ctx.tr("cogs.mod.emoji.no_reactions"))

        added_emojis: List[Emoji] = []
        async with ctx.typing():
            for reaction in message.reactions:
                if not reaction.is_custom_emoji():
                    continue

                emoji = reaction.emoji
                if isinstance(emoji, str):
                    continue

                try:
                    emoji = await ctx.guild.create_custom_emoji(
                        name=safe_emoji_name(emoji.name),
                        image=await emoji.read(),
                        reason=f"Created by {ctx.author} ({ctx.author.id})",
                    )
                except RateLimited as exc:
                    return await ctx.warn(
                        await ctx.tr(
                            "cogs.mod.emoji.added_before_rate_limit",
                            count=f"{plural(added_emojis, md='`'):emoji}",
                            plural="",
                        ),
                        await ctx.tr(
                            "cogs.mod.emoji.wait_before_retry",
                            time=f"**{format_timespan(int(exc.retry_after))}**",
                        ),
                        patch=ctx.response,
                    )

                except HTTPException:
                    if len(ctx.guild.emojis) + len(added_emojis) > ctx.guild.emoji_limit:
                        return await ctx.warn(
                            await ctx.tr("cogs.mod.emoji.limit_reached"),
                            patch=ctx.response,
                        )

                    break

                added_emojis.append(emoji)

        return await ctx.approve(
            await ctx.tr(
                "cogs.mod.emoji.added_to_server", count=f"{plural(added_emojis, md='`'):emoji}"
            )
            + (
                await ctx.tr(
                    "cogs.mod.emoji.failed_suffix",
                    failed=len(message.reactions) - len(added_emojis),
                )
                if len(added_emojis) < len(message.reactions)
                else ""
            )
        )

    @emoji_add.command(
        name="many",
        description="Add multiple emojis to the server.",
        aliases=["bulk", "multi"],
        brief=":slug: :fly:",
    )
    @FakePerms("manage_expressions")
    async def emoji_add_many(
        self,
        ctx: Context,
        *emojis: PartialEmoji,
    ) -> Message:

        if not emojis and ctx.replied_message:
            emojis = tuple(_custom_emojis_from_message(ctx.replied_message))

        if not emojis:
            return await ctx.send_help(ctx.command)

        elif len(emojis) > 50:
            return await ctx.warn(await ctx.tr("cogs.mod.emoji.too_many_emojis"))

        elif len(ctx.guild.emojis) + len(emojis) > ctx.guild.emoji_limit:
            return await ctx.warn(
                await ctx.tr("cogs.mod.emoji.would_exceed_limit"),
            )

        added_emojis: List[Emoji] = []
        async with ctx.typing():
            for emoji in emojis:
                try:
                    emoji = await ctx.guild.create_custom_emoji(
                        name=safe_emoji_name(emoji.name),
                        image=await emoji.read(),
                        reason=f"Created by {ctx.author} ({ctx.author.id})",
                    )
                except RateLimited as exc:
                    return await ctx.warn(
                        await ctx.tr(
                            "cogs.mod.emoji.added_before_rate_limit",
                            count=f"{plural(added_emojis, md='`'):emoji}",
                            plural="",
                        ),
                        await ctx.tr(
                            "cogs.mod.emoji.wait_before_retry",
                            time=f"**{format_timespan(int(exc.retry_after))}**",
                        ),
                        patch=ctx.response,
                    )

                except HTTPException:
                    if len(ctx.guild.emojis) + len(emojis) > ctx.guild.emoji_limit:
                        return await ctx.warn(
                            await ctx.tr("cogs.mod.emoji.limit_reached"),
                            patch=ctx.response,
                        )

                    break

                added_emojis.append(emoji)

        return await ctx.approve(
            await ctx.tr(
                "cogs.mod.emoji.added_to_server", count=f"{plural(added_emojis, md='`'):emoji}"
            )
            + (
                await ctx.tr("cogs.mod.emoji.failed_suffix", failed=len(emojis) - len(added_emojis))
                if len(added_emojis) < len(emojis)
                else ""
            )
        )

    @emoji.command(
        name="many",
        description="Add multiple emojis to the server.",
        aliases=[
            "bulk",
            "multi",
            "stealmany",
        ],
        brief=":slug: :fly:",
    )
    @FakePerms("manage_expressions")
    async def emoji_many(
        self,
        ctx: Context,
        *emojis: PartialEmoji,
    ) -> Message:
        return await ctx.invoke(self.emoji_add_many, *emojis)

    @emoji.command(
        name="rename",
        aliases=["name"],
        description="Rename an existing emoji.",
        brief=":hello: :hi:",
    )
    @FakePerms("manage_expressions")
    async def emoji_rename(
        self,
        ctx: Context,
        emoji: Emoji,
        *,
        name: str,
    ) -> Message:
        if emoji.guild_id != ctx.guild.id:
            return await ctx.warn(await ctx.tr("cogs.mod.emoji.not_server_emoji"))

        elif len(name) < 2:
            return await ctx.warn(await ctx.tr("cogs.mod.emoji.name_too_short"))

        name = name[:32].replace(" ", "_")
        try:
            await emoji.edit(
                name=name,
                reason=f"Updated by {ctx.author} ({ctx.author.id})",
            )
        except HTTPException as exc:
            if exc.code == 50035:
                return await ctx.warn(await ctx.tr("cogs.mod.emoji.invalid_name"))
            raise

        return await ctx.approve(await ctx.tr("cogs.mod.emoji.renamed", name=name))

    @emoji.command(
        name="delete",
        description="Delete an existing emoji.",
        aliases=["remove", "del"],
        brief=":hello:",
    )
    @FakePerms("manage_expressions")
    async def emoji_delete(
        self,
        ctx: Context,
        emoji: Emoji,
    ) -> Optional[Message]:

        if emoji.guild_id != ctx.guild.id:
            return await ctx.warn(await ctx.tr("cogs.mod.emoji.not_server_emoji"))

        await emoji.delete(reason=f"Deleted by {ctx.author} ({ctx.author.id})")
        return await ctx.check()

    @emoji.group(
        name="archive",
        aliases=["zip"],
        description="Archive all emojis into a zip file.",
        invoke_without_command=True,
    )
    @FakePerms("manage_expressions")
    @cooldown(1, 30, BucketType.guild)
    async def emoji_archive(self, ctx: Context) -> Message:

        await ctx.neutral(await ctx.tr("cogs.mod.emoji.archive_starting"))

        async with ctx.typing():
            buffer = BytesIO()
            with ZipFile(buffer, "w") as zip:
                for index, emoji in enumerate(ctx.guild.emojis):
                    name = f"{emoji.name}.{emoji.animated and 'gif' or 'png'}"
                    if name in zip.namelist():
                        name = f"{emoji.name}_{index}.{emoji.animated and 'gif' or 'png'}"

                    __buffer = await emoji.read()

                    zip.writestr(name, __buffer)

            buffer.seek(0)

        if ctx.response:
            with suppress(HTTPException):
                await ctx.response.delete()

        return await ctx.send(
            file=File(
                buffer,
                filename=f"{ctx.guild.name}_emojis.zip",
            ),
        )

    @emoji_archive.command(
        name="restore", aliases=["load"], description="Restore emojis from an archive."
    )
    @FakePerms("manage_expressions")
    @max_concurrency(1, BucketType.guild)
    async def emoji_archive_restore(
        self,
        ctx: Context,
        attachment: PartialAttachment = parameter(
            default=PartialAttachment.fallback,
        ),
    ) -> Message:
        if not attachment.is_archive():
            return await ctx.warn(await ctx.tr("cogs.mod.emoji.must_be_zip"))

        await ctx.neutral(await ctx.tr("cogs.mod.emoji.restore_starting"))

        emojis: List[Emoji] = []
        buffer = BytesIO(attachment.buffer)
        with ZipFile(buffer, "r") as zip:
            if len(zip.namelist()) > (ctx.guild.emoji_limit - len(ctx.guild.emojis)):
                return await ctx.warn(
                    await ctx.tr("cogs.mod.emoji.archive_too_large"),
                    patch=ctx.response,
                )

            for archive_name in zip.namelist():
                if not archive_name.endswith((".png", ".gif")):
                    continue

                name = archive_name[:-4]
                if discord.utils.get(ctx.guild.emojis, name=name):
                    continue

                try:
                    emoji = await ctx.guild.create_custom_emoji(
                        name=safe_emoji_name(name),
                        image=zip.read(archive_name),
                        reason=f"Archive loaded by {ctx.author} ({ctx.author.id})",
                    )
                except RateLimited as exc:
                    return await ctx.warn(
                        await ctx.tr(
                            "cogs.mod.emoji.restored_before_rate_limit",
                            count=f"{plural(emojis, md='`'):emoji}",
                            plural="",
                        ),
                        await ctx.tr(
                            "cogs.mod.emoji.wait_before_retry",
                            time=f"**{format_timespan(int(exc.retry_after))}**",
                        ),
                        patch=ctx.response,
                    )

                except HTTPException:
                    if len(ctx.guild.emojis) == ctx.guild.emoji_limit:
                        return await ctx.warn(
                            await ctx.tr("cogs.mod.emoji.limit_reached"),
                            patch=ctx.response,
                        )

                    break

                emojis.append(emoji)

        if ctx.response:
            await quietly_delete(ctx.response)

        return await ctx.approve(
            await ctx.tr(
                "cogs.mod.emoji.restored",
                count=f"{plural(emojis, md='`'):emoji}",
                plural="",
                filename=f"[{attachment.filename}]({attachment.url})",
            )
        )
