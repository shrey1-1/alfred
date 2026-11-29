# Copied from slug (https://github.com/slug-discord/slug), MIT License, Copyright (c) 2026 slug.
from __future__ import annotations

import types
import discord
from discord.ext.commands import Context
from bot.slug.parser.TagScript.executor import ActionExecutor
from bot.slug.parser.parser import EmbedParser
from typing import Dict, List, Optional, Tuple, Any, Union
from urllib.parse import urlparse, unquote


class Script:
    @classmethod
    def from_message(cls, message: discord.Message) -> Optional["Script"]:
        if not message.content and not message.embeds and not getattr(message, "components", None):
            return None

        parts = []
        if message.content:
            parts.append(f"{{content: {message.content}}}")

        for embed in message.embeds:
            parts.append("{embed}")
            if embed.title:
                parts.append(f"{{title: {embed.title}}}")
            if embed.url:
                parts.append(f"{{url: {embed.url}}}")
            if embed.description:
                parts.append(f"{{description: {embed.description}}}")
            if embed.color:
                parts.append(f"{{color: #{embed.color.value:06x}}}")
            if embed.timestamp:
                parts.append("{timestamp: true}")
            if embed.author:
                author_str = embed.author.name or ""
                if getattr(embed.author, "icon_url", None):
                    author_str += f" && {embed.author.icon_url}"
                if getattr(embed.author, "url", None):
                    author_str += f" && {embed.author.url}"
                parts.append(f"{{author: {author_str}}}")
            if embed.thumbnail and embed.thumbnail.url:
                parts.append(f"{{thumbnail: {embed.thumbnail.url}}}")
            if getattr(embed, "image", None) and embed.image.url:
                parts.append(f"{{image: {embed.image.url}}}")
            if embed.footer:
                footer_str = embed.footer.text or ""
                if getattr(embed.footer, "icon_url", None):
                    footer_str += f" && {embed.footer.icon_url}"
                parts.append(f"{{footer: {footer_str}}}")
            for field in embed.fields:
                parts.append(
                    f"{{field: {field.name} && {field.value} && {'true' if field.inline else 'false'}}}"
                )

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

        template = "$v".join(parts)
        if not template:
            return None
        return cls(template)

    def __init__(
        self,
        template: str,
        args: Optional[
            List[
                Union[
                    discord.Guild,
                    discord.TextChannel,
                    discord.Member,
                    discord.User,
                    Tuple[Any, str],
                ]
            ]
        ] = None,
        *,
        extras: Optional[Dict[str, str]] = None,
    ) -> None:
        self.template = template
        self.args = args or []
        self.extras = dict(extras) if extras else {}

    def _build_extras(self) -> Tuple[Dict[str, str], Optional[discord.Member]]:
        merged = dict(self.extras)
        target: Optional[discord.Member] = None

        for arg in self.args:
            if isinstance(arg, (discord.Member, discord.User)):
                target = arg
            elif isinstance(arg, tuple) and len(arg) == 2:
                value, key = arg
                str_value = (
                    value.url
                    if isinstance(value, (discord.Asset, discord.Attachment))
                    else str(value)
                )
                if key == "target" and isinstance(value, (discord.Member, discord.User)):
                    target = value
                else:
                    merged[key] = str_value

        return merged, target

    async def send(
        self,
        destination: Union[Context, discord.abc.Messageable],
        ctx: Optional[Context] = None,
        member: Optional[discord.Member] = None,
        allowed_mentions: Optional[discord.AllowedMentions] = None,
    ):
        if isinstance(destination, Context):
            ctx = destination
            channel = destination.channel
        else:
            channel = destination

        extras, target = self._build_extras()

        effective_member = member or target

        text = self.template
        if ctx:
            text = await ActionExecutor.replace_placeholders_async(
                text,
                ctx,
                target=target,
                extras=extras,
                bot=getattr(ctx, "bot", None),
            )
        elif effective_member:
            fake_source = types.SimpleNamespace(
                author=effective_member,
                guild=getattr(effective_member, "guild", None),
                channel=channel,
            )
            text = await ActionExecutor.replace_placeholders_async(
                text,
                fake_source,
                target=target or effective_member,
                extras=extras,
            )
        elif extras:
            for key, val in extras.items():
                text = text.replace(f"{{{key}}}", val)
        parser = EmbedParser()
        response = parser.parse(text)

        def _valid_url(u: str) -> bool:
            if not u or not isinstance(u, str):
                return False
            u = u.strip()
            if any(x in u for x in ("$", "{", "}")):
                return False
            p = urlparse(u)
            if p.scheme not in ("http", "https", "discord"):
                return False
            if p.scheme in ("http", "https") and not p.netloc:
                return False
            if any(c in unquote(u) for c in ("{", "}", "$")):
                return False
            return True

        cleaned_embeds = []
        for e in response.embeds:
            d = e.to_dict()
            if "url" in d and not _valid_url(d.get("url")):
                d.pop("url", None)
            if "thumbnail" in d and not _valid_url(d.get("thumbnail", {}).get("url")):
                d.pop("thumbnail", None)
            if "image" in d and not _valid_url(d.get("image", {}).get("url")):
                d.pop("image", None)
            if (
                "footer" in d
                and isinstance(d["footer"], dict)
                and "icon_url" in d["footer"]
                and not _valid_url(d["footer"].get("icon_url"))
            ):
                d["footer"].pop("icon_url", None)
            if (
                "author" in d
                and isinstance(d["author"], dict)
                and "icon_url" in d["author"]
                and not _valid_url(d["author"].get("icon_url"))
            ):
                d["author"].pop("icon_url", None)
            cleaned_embeds.append(discord.Embed.from_dict(d))
        if cleaned_embeds:
            response.embeds = cleaned_embeds

        if response.view and hasattr(response.view, "children"):
            to_remove = []
            for child in list(response.view.children):
                if getattr(child, "style", None) == discord.ButtonStyle.link:
                    btn_url = getattr(child, "url", None)
                    if not btn_url or not _valid_url(btn_url):
                        to_remove.append(child)
            for child in to_remove:
                response.view.remove_item(child)
            if not response.view.children:
                response.view = None

        msg = None
        send_kwargs = {}
        if allowed_mentions is not None:
            send_kwargs["allowed_mentions"] = allowed_mentions
        if response.embeds:
            msg = await channel.send(
                content=response.content,
                embeds=response.embeds,
                view=response.view,
                **send_kwargs,
            )
        elif response.content or response.view:
            msg = await channel.send(content=response.content, view=response.view, **send_kwargs)

        if response.reactions:
            target_msg = ctx.message if (ctx and getattr(ctx, "message", None)) else msg
            if target_msg:
                for r in response.reactions:
                    try:
                        await target_msg.add_reaction(r)
                    except discord.HTTPException:
                        pass

        return msg
