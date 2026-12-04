# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Adapted to Alfred through .compat.
# ruff: noqa: F403, F405, E501, F401, UP007, UP035, UP045, B904, B006, B008, E731, E741, F841, B007, UP006, E722
from __future__ import annotations

from PIL import Image, ImageSequence, UnidentifiedImageError

from bot.slug.compat import *


class StickerMixin(MixinMeta):
    @group(name="sticker", invoke_without_command=True)
    async def sticker(self, ctx: Context) -> Message:
        return await ctx.send_help(ctx.command)

    @sticker.command(
        name="add",
        aliases=["create", "upload"],
        brief="https://.../image.png sticker",
        description="Add a sticker to the server.",
    )
    @FakePerms("manage_expressions")
    async def sticker_add(
        self,
        ctx: Context,
        image_url: Optional[str] = None,
        *,
        name: Optional[Range[str, 2, 32]] = None,
    ) -> Optional[Message]:

        sticker = None
        attachment_url = None

        if image_url and not image_url.startswith("http"):
            name = image_url
            image_url = None

        if image_url:
            if image_url.startswith("http"):
                for _ in range(6):
                    try:
                        msg = await ctx.channel.fetch_message(ctx.message.id)
                        if msg.embeds:
                            if msg.embeds[0].image:
                                attachment_url = msg.embeds[0].image.url
                                break
                            elif msg.embeds[0].thumbnail:
                                attachment_url = msg.embeds[0].thumbnail.url
                                break
                    except Exception:
                        pass
                    await asyncio.sleep(0.5)
                else:
                    attachment_url = image_url
            else:
                attachment_url = image_url

        elif ctx.message.attachments:
            attachment_url = ctx.message.attachments[0].url

        elif ctx.message.stickers:
            sticker = ctx.message.stickers[0]

        elif ctx.message.reference:
            message = ctx.message.reference.resolved

            if message:
                if message.attachments:
                    attachment_url = message.attachments[0].url
                elif message.stickers:
                    sticker = message.stickers[0]
                elif message.embeds:
                    if message.embeds[0].image:
                        attachment_url = message.embeds[0].image.url
                    elif message.embeds[0].thumbnail:
                        attachment_url = message.embeds[0].thumbnail.url
                else:
                    urls = re.findall(r"(https?://\S+)", message.content or "")
                    if urls:
                        attachment_url = urls[0]

        if not attachment_url and not sticker:
            return await ctx.send_help(ctx.command)

        if len(ctx.guild.stickers) == ctx.guild.sticker_limit:
            return await ctx.warn(await ctx.tr("cogs.mod.sticker.add.limit_reached"))

        try:
            if attachment_url:
                async with self.bot.session.get(
                    attachment_url,
                    headers={
                        "Accept-Encoding": "gzip, deflate",
                    },
                ) as response:
                    if response.status != 200:
                        return await ctx.warn("Failed to download the image.")

                    image_data = await response.read()

                try:
                    image = Image.open(BytesIO(image_data))
                    image_format = (image.format or "").upper()
                    is_animated = getattr(image, "is_animated", False)
                    # Alfred: refuse images that would take a lot of memory to convert.
                    if (
                        getattr(image, "n_frames", 1) > 300
                        or image.width * image.height > 4096 * 4096
                    ):
                        return await ctx.warn("That image is too large to convert.")

                except (
                    UnidentifiedImageError,
                    OSError,
                    ValueError,
                ):
                    return await ctx.warn("The provided URL does not contain a valid image.")

                # Alfred: animated PNGs go through the same shrink path as GIFs.
                if image_format == "GIF" or (image_format == "PNG" and is_animated):
                    MAX_SIZE = 512 * 1024
                    frames = []
                    for frame in ImageSequence.Iterator(image):
                        frames.append(frame.copy().convert("RGBA").resize((320, 320)))

                    buffer = BytesIO()
                    duration = max(image.info.get("duration", 100), 50)

                    frames[0].save(
                        buffer,
                        format="PNG",
                        save_all=True,
                        append_images=frames[1:],
                        optimize=True,
                        duration=duration,
                        loop=0,
                    )
                    buffer.seek(0)

                    if buffer.getbuffer().nbytes > MAX_SIZE:
                        p_frames = []
                        for f in frames:
                            p_frames.append(f.convert("P", palette=Image.ADAPTIVE, colors=128))

                        buffer = BytesIO()
                        p_frames[0].save(
                            buffer,
                            format="PNG",
                            save_all=True,
                            append_images=p_frames[1:],
                            optimize=True,
                            duration=duration,
                            loop=0,
                        )
                        buffer.seek(0)

                    if buffer.getbuffer().nbytes > MAX_SIZE:
                        half_frames = frames[::2]
                        if len(half_frames) > 1:
                            buffer = BytesIO()
                            half_frames[0].save(
                                buffer,
                                format="PNG",
                                save_all=True,
                                append_images=half_frames[1:],
                                optimize=True,
                                duration=duration * 2,
                                loop=0,
                            )
                            buffer.seek(0)

                    if buffer.getbuffer().nbytes > MAX_SIZE:
                        return await ctx.warn(
                            "The GIF could not be compressed below Discord's sticker size limit."
                        )

                    filename = "sticker.apng"

                else:
                    if image.mode not in ("RGB", "RGBA"):
                        image = image.convert("RGBA")
                    # Alfred: stickers max out at 512 KB; a 320px PNG always fits.
                    image.thumbnail((320, 320))

                    buffer = BytesIO()

                    image.save(
                        buffer,
                        format="PNG",
                        optimize=True,
                    )

                    buffer.seek(0)
                    filename = "sticker.png"

                file = File(
                    buffer,
                    filename=filename,
                )

                sticker_name = name or "sticker"
                description = "Created from an image"
                emoji = "🥀"

            else:
                sticker = await sticker.fetch()

                if not isinstance(sticker, GuildSticker):
                    return await ctx.warn(await ctx.tr("cogs.mod.sticker.not_guild_sticker"))

                file = File(
                    BytesIO(await sticker.read()),
                    filename=f"sticker.{sticker.format}",
                )

                sticker_name = name or sticker.name
                description = sticker.description
                emoji = sticker.emoji

            await ctx.guild.create_sticker(
                name=sticker_name,
                description=description,
                emoji=emoji,
                file=file,
                reason=f"Created by {ctx.author} ({ctx.author.id})",
            )

        except RateLimited as exc:
            retry_after = timedelta(seconds=exc.retry_after)

            return await ctx.warn(
                await ctx.tr(
                    "cogs.mod.sticker.rate_limited",
                    time=precisedelta(retry_after),
                )
            )

        except HTTPException as exc:
            return await ctx.warn(
                await ctx.tr("cogs.mod.sticker.add.failed"),
                codeblock(exc.text),
            )

        await ctx.message.add_reaction(EMOJIS.CONTEXT.APPROVE)

    @sticker.command(name="tag", description="Rename all stickers to the server vanity.")
    @FakePerms("manage_expressions")
    async def sticker_tag(self, ctx: Context):

        if not ctx.guild.vanity_url_code:
            return await ctx.warn(await ctx.tr("cogs.mod.sticker.tag.no_vanity"))

        async with ctx.typing():
            for sticker in ctx.guild.stickers:
                if ctx.guild.vanity_url_code in sticker.name:
                    continue
                try:
                    await sticker.edit(
                        name=f"{sticker.name} /{ctx.guild.vanity_url_code}",
                        reason=f"Updated by {ctx.author} ({ctx.author.id})",
                    )
                except HTTPException as e:
                    return await ctx.warn(await ctx.tr("cogs.mod.sticker.tag.failed", error=e))

            await ctx.message.add_reaction(EMOJIS.CONTEXT.APPROVE)

    @sticker.command(
        name="steal",
        aliases=["grab"],
        brief="new sticker",
        description="Steal a sticker from a message.",
    )
    @FakePerms("manage_expressions")
    async def sticker_steal(
        self,
        ctx: Context,
        name: Optional[Range[str, 2, 32]] = None,
    ) -> Optional[Message]:

        message: Optional[Message] = ctx.replied_message
        if not message:
            async for _message in ctx.channel.history(limit=25, before=ctx.message):
                if _message.stickers:
                    message = _message
                    break

        if not message:
            return await ctx.warn(await ctx.tr("cogs.mod.sticker.steal.no_message"))

        if not message.stickers:
            return await ctx.warn(await ctx.tr("cogs.mod.sticker.steal.no_stickers"))

        if len(ctx.guild.stickers) == ctx.guild.sticker_limit:
            return await ctx.warn(await ctx.tr("cogs.mod.sticker.add.limit_reached"))

        sticker = await message.stickers[0].fetch()

        if not isinstance(sticker, GuildSticker):
            return await ctx.warn(await ctx.tr("cogs.mod.sticker.not_guild_sticker"))

        if sticker.guild_id == ctx.guild.id:
            return await ctx.warn(await ctx.tr("cogs.mod.sticker.steal.already_owned"))

        try:
            await ctx.guild.create_sticker(
                name=name or sticker.name,
                description=sticker.description,
                emoji=sticker.emoji,
                file=File(BytesIO(await sticker.read())),
                reason=f"Created by {ctx.author} ({ctx.author.id})",
            )
        except RateLimited as exc:
            retry_after = timedelta(seconds=exc.retry_after)
            return await ctx.warn(
                await ctx.tr("cogs.mod.sticker.rate_limited", time=precisedelta(retry_after))
            )

        except HTTPException as exc:
            return await ctx.warn(
                f"{await ctx.tr('cogs.mod.sticker.steal.failed')}\n{codeblock(exc.text)}"
            )

        await ctx.message.add_reaction(EMOJIS.CONTEXT.APPROVE)

    @sticker.command(
        name="rename",
        aliases=["name"],
        brief="new sticker",
        description="Rename an existing sticker.",
    )
    @FakePerms("manage_expressions")
    async def sticker_rename(
        self,
        ctx: Context,
        *,
        name: str,
    ) -> Message:

        sticker = None

        if ctx.message.stickers:
            sticker = ctx.message.stickers[0]

        elif ctx.replied_message and ctx.replied_message.stickers:
            sticker = ctx.replied_message.stickers[0]

        if not sticker:
            return await ctx.send_help(ctx.command)

        sticker = await sticker.fetch()

        if not isinstance(sticker, GuildSticker):
            return await ctx.warn(await ctx.tr("cogs.mod.sticker.not_guild_sticker"))

        if sticker.guild_id != ctx.guild.id:
            return await ctx.warn(await ctx.tr("cogs.mod.sticker.rename.not_owned"))

        elif len(name) < 2:
            return await ctx.warn(await ctx.tr("cogs.mod.sticker.rename.too_short"))

        name = name[:32]
        await sticker.edit(
            name=name,
            reason=f"Updated by {ctx.author} ({ctx.author.id})",
        )

        return await ctx.approve(await ctx.tr("cogs.mod.sticker.rename.success", name=f"`{name}`"))

    @sticker.command(
        name="delete",
        aliases=["remove", "del"],
        brief="<message link | sticker name>",
        description="Delete an existing sticker.",
    )
    @FakePerms("manage_expressions")
    async def sticker_delete(
        self,
        ctx: Context,
        *,
        query: Optional[str] = None,
    ) -> Optional[Message]:

        sticker = None

        if ctx.message.stickers:
            sticker = ctx.message.stickers[0]

        elif ctx.replied_message and ctx.replied_message.stickers:
            sticker = ctx.replied_message.stickers[0]

        if not sticker and query:
            query = query.strip().strip("<>").strip()
            link = re.match(
                r"https?://(?:ptb\.|canary\.)?discord(?:app)?\.com/channels/(\d+)/(\d+)/(\d+)",
                query,
            )

            if link:
                guild_id, channel_id, message_id = map(int, link.groups())

                if guild_id != ctx.guild.id:
                    return await ctx.warn("That message link is from another server.")

                channel = ctx.guild.get_channel_or_thread(channel_id)

                if channel is None:
                    try:
                        channel = await ctx.bot.fetch_channel(channel_id)
                    except HTTPException:
                        channel = None

                if channel is None:
                    return await ctx.warn("I couldn't access the channel from that message link.")

                try:
                    message = await channel.fetch_message(message_id)
                except HTTPException:
                    return await ctx.warn("I couldn't fetch the message from that link.")

                if message.stickers:
                    sticker = message.stickers[0]
                else:
                    return await ctx.warn("That message doesn't contain a sticker.")

            else:
                if query.isdigit():
                    sticker = next(
                        (s for s in ctx.guild.stickers if s.id == int(query)),
                        None,
                    )

                if sticker is None:
                    sticker = next(
                        (s for s in ctx.guild.stickers if s.name.casefold() == query.casefold()),
                        None,
                    )

                if sticker is None:
                    return await ctx.warn("I couldn't find a sticker with that name or ID.")

        if not sticker:
            return await ctx.send_help(ctx.command)

        if not isinstance(sticker, GuildSticker):
            sticker = await sticker.fetch()

        if not isinstance(sticker, GuildSticker):
            return await ctx.warn(await ctx.tr("cogs.mod.sticker.not_guild_sticker"))

        if sticker.guild_id != ctx.guild.id:
            return await ctx.warn(await ctx.tr("cogs.mod.sticker.delete.not_owned"))

        await sticker.delete(reason=f"Deleted by {ctx.author} ({ctx.author.id})")
        await ctx.message.add_reaction(EMOJIS.CONTEXT.APPROVE)

    @sticker.command(
        name="archive", aliases=["zip"], description="Archive all stickers into a zip file."
    )
    @FakePerms("manage_expressions")
    @cooldown(1, 30, BucketType.guild)
    async def sticker_archive(self, ctx: Context) -> Message:

        if ctx.guild.premium_tier < 2:
            return await ctx.warn(await ctx.tr("cogs.mod.sticker.archive.boost_required"))

        await ctx.neutral(await ctx.tr("cogs.mod.sticker.archive.starting"))

        async with ctx.typing():
            buffer = BytesIO()
            with ZipFile(buffer, "w") as zip:
                for index, sticker in enumerate(ctx.guild.stickers):
                    name = f"{sticker.name}.{sticker.format}"
                    if name in zip.namelist():
                        name = f"{sticker.name}_{index}.{sticker.format}"

                    __buffer = await sticker.read()

                    zip.writestr(name, __buffer)

            buffer.seek(0)

        if ctx.response:
            with suppress(HTTPException):
                await ctx.response.delete()

        return await ctx.send(
            file=File(
                buffer,
                filename=f"{ctx.guild.name}_stickers.zip",
            ),
        )
