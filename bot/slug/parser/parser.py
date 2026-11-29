# Copied from slug (https://github.com/slug-discord/slug), MIT License, Copyright (c) 2026 slug.
import re
from urllib.parse import urlparse, unquote
import discord
from .TagScript.views import ScriptView, ScriptButton, ScriptSelect, ScriptLayoutView
import json


class EmbedParser:
    def __init__(self):
        self.block_regex = re.compile(r"\{(.*?)\}(?=\{|\Z)", re.DOTALL)
        pass

    def _is_valid_url(self, u: str) -> bool:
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

    def _split_args(self, value: str) -> list[str]:
        args = []
        buffer = []
        brace_count = 0
        i = 0
        while i < len(value):
            char = value[i]
            if char == "{":
                brace_count += 1
                buffer.append(char)
            elif char == "}":
                brace_count -= 1
                buffer.append(char)
            elif char == "&" and brace_count == 0:
                if i + 1 < len(value) and value[i + 1] == "&":
                    args.append("".join(buffer).strip())
                    buffer = []
                    i += 1
                else:
                    buffer.append(char)
            else:
                buffer.append(char)
            i += 1

        if buffer:
            args.append("".join(buffer).strip())

        return [a for a in args if a]

    def parse(self, raw_string: str):
        from .TagScript.objects import EmbedResponse

        response = EmbedResponse()

        raw_str_stripped = raw_string.strip()
        if raw_str_stripped.startswith("{") and raw_str_stripped.endswith("}"):
            try:
                data = json.loads(raw_str_stripped)
                if isinstance(data, dict) and ("embeds" in data or "content" in data):
                    if "content" in data and str(data["content"]).strip():
                        response.content = str(data["content"])

                    if "embeds" in data and isinstance(data["embeds"], list):
                        from .TagScript.executor import ActionExecutor

                        for e_data in data["embeds"][:10]:
                            if isinstance(e_data, dict):
                                if "authorName" in e_data or "authorIcon" in e_data:
                                    e_data["author"] = {
                                        "name": str(e_data.pop("authorName", "")),
                                        "icon_url": str(e_data.pop("authorIcon", "")),
                                    }
                                if "footerText" in e_data or "footerIcon" in e_data:
                                    e_data["footer"] = {
                                        "text": str(e_data.pop("footerText", "")),
                                        "icon_url": str(e_data.pop("footerIcon", "")),
                                    }
                                embed = ActionExecutor._build_embed_from_nested(e_data)
                                if embed:
                                    response.embeds.append(embed)

                    if response.embeds or response.content:
                        return response
            except json.JSONDecodeError:
                pass

        working_string = raw_string.replace("{embed}", "{_new_embed:true}")

        first_tag_index = working_string.find("{")

        if first_tag_index == -1:
            response.content = working_string.strip()
            return response

        plain_text_parts = []
        pre_text = working_string[:first_tag_index].replace("$v", "").strip()
        if pre_text:
            plain_text_parts.append(pre_text)

        tags_string = working_string[first_tag_index:]

        blocks = []
        current_pos = 0
        while True:
            start_marker = tags_string.find("{", current_pos)
            if start_marker == -1:
                after_text = tags_string[current_pos:].replace("$v", "").strip()
                if after_text:
                    plain_text_parts.append(after_text)
                break

            between_text = tags_string[current_pos:start_marker].replace("$v", "").strip()
            if between_text:
                plain_text_parts.append(between_text)

            brace_count = 0
            end_marker = -1
            content_start = start_marker + 1

            for i in range(content_start, len(tags_string)):
                char = tags_string[i]
                if char == "{":
                    brace_count += 1
                elif char == "}":
                    if brace_count == 0:
                        end_marker = i
                        break
                    brace_count -= 1

            if end_marker != -1:
                block_content = tags_string[content_start:end_marker]
                blocks.append(block_content)
                current_pos = end_marker + 1
            else:
                after_text = tags_string[start_marker:].replace("$v", "").strip()
                if after_text:
                    plain_text_parts.append(after_text)
                break

        response.content = "\n".join(plain_text_parts).strip() or None

        embed = discord.Embed()
        view = ScriptView(response.actions)
        has_visual_data = False
        has_components = False
        embed_set_keys = set()

        for block in blocks:
            if ":" not in block:
                continue

            key, value = block.split(":", 1)
            key = key.strip().lower()
            value = value.strip()

            args = self._split_args(value)
            if not args:
                continue

            UNIQUE_EMBED_KEYS = {
                "title",
                "description",
                "url",
                "color",
                "image",
                "thumbnail",
                "footer",
                "author",
                "timestamp",
            }

            if key == "_new_embed" or (key in UNIQUE_EMBED_KEYS and key in embed_set_keys):
                if has_visual_data and len(response.embeds) < 10:
                    response.embeds.append(embed)
                embed = discord.Embed()
                has_visual_data = False
                embed_set_keys = set()
                if key == "_new_embed":
                    continue

            if key == "content":
                if response.content:
                    response.content += f"\n{value}"
                else:
                    response.content = value

            elif key == "title":
                embed.title = value
                has_visual_data = True
                embed_set_keys.add("title")

            elif key == "description":
                embed.description = value
                has_visual_data = True
                embed_set_keys.add("description")

            elif key == "url":
                candidate = value.strip()

                m = re.search(r"https?://[^\s\{\$]+", candidate)
                if m:
                    candidate = m.group(0)
                parsed = urlparse(candidate)
                if (
                    parsed.scheme in ("http", "https")
                    and parsed.netloc
                    and "{" not in unquote(candidate)
                    and "}" not in unquote(candidate)
                    and "$" not in candidate
                ):
                    embed.url = candidate
                else:
                    pass

            elif key == "color":
                try:
                    color_val = value.replace("#", "").strip()
                    embed.color = discord.Color(min(int(color_val, 16), 0xFFFFFF))
                except ValueError:
                    pass

            elif key == "image":
                url_val = value.strip()
                if url_val and url_val.startswith("http"):
                    embed.set_image(url=url_val)
                has_visual_data = True

            elif key == "thumbnail":
                url_val = value.strip()
                if url_val and url_val.startswith("http"):
                    embed.set_thumbnail(url=url_val)
                has_visual_data = True

            elif key == "timestamp":
                if value.lower() == "true":
                    embed.timestamp = discord.utils.utcnow()

            elif key == "reaction":
                for arg in args:
                    if arg.strip():
                        response.reactions.append(arg.strip())

            elif key == "footer":
                text = args[0]
                icon_url = args[1].strip() if len(args) > 1 else None
                if not (icon_url and icon_url.startswith("http")):
                    icon_url = None
                embed.set_footer(text=text, icon_url=icon_url)
                has_visual_data = True

            elif key == "author":
                name = args[0]
                icon_url = args[1].strip() if len(args) > 1 else None
                if not (icon_url and icon_url.startswith("http")):
                    icon_url = None
                embed.set_author(name=name, icon_url=icon_url)
                has_visual_data = True

            elif key == "field":
                name = args[0]
                val = args[1] if len(args) > 1 else "\u200b"
                inline = args[2].lower() == "true" if len(args) > 2 else False
                embed.add_field(name=name, value=val, inline=inline)
                has_visual_data = True

            elif key == "container":
                from discord import ui as discord_ui

                container_tokens = self._split_args(value)
                container_items = []
                container_color = None
                current_component = None
                component_args = []
                pending_buttons = []
                cv2_id_counter = [0]
                used_ids = set()

                def _flush_buttons():
                    nonlocal pending_buttons
                    while pending_buttons:
                        batch = pending_buttons[:5]
                        pending_buttons = pending_buttons[5:]
                        row = discord_ui.ActionRow(*batch)
                        container_items.append(row)

                for token in container_tokens:
                    lower_token = token.lower()

                    if lower_token.startswith("title:"):
                        self._finalize_cv2_component(
                            pending_buttons,
                            component_args,
                            current_component,
                            container_items,
                            response,
                            _flush_buttons,
                            cv2_id_counter,
                            used_ids,
                        )
                        current_component = None
                        component_args = []
                        title_text = token[6:].strip()
                        container_items.append(discord_ui.TextDisplay(f"### **{title_text}**"))

                    elif lower_token.startswith("thumbnail:"):
                        self._finalize_cv2_component(
                            pending_buttons,
                            component_args,
                            current_component,
                            container_items,
                            response,
                            _flush_buttons,
                            cv2_id_counter,
                            used_ids,
                        )
                        current_component = None
                        component_args = []
                        thumb_url = token[10:].strip()
                        if container_items and isinstance(
                            container_items[-1], discord_ui.TextDisplay
                        ):
                            text_item = container_items.pop()
                            section = discord_ui.Section(
                                text_item,
                                accessory=discord_ui.Thumbnail(
                                    media=discord.UnfurledMediaItem(url=thumb_url)
                                ),
                            )
                            container_items.append(section)
                        else:
                            section = discord_ui.Section(
                                discord_ui.TextDisplay("\u200b"),
                                accessory=discord_ui.Thumbnail(
                                    media=discord.UnfurledMediaItem(url=thumb_url)
                                ),
                            )
                            container_items.append(section)

                    elif lower_token.startswith("image:") or lower_token.startswith("gallery:"):
                        self._finalize_cv2_component(
                            pending_buttons,
                            component_args,
                            current_component,
                            container_items,
                            response,
                            _flush_buttons,
                            cv2_id_counter,
                            used_ids,
                        )
                        current_component = None
                        component_args = []
                        img_url = (
                            token[6:].strip()
                            if lower_token.startswith("image:")
                            else token[8:].strip()
                        )
                        gallery = discord_ui.MediaGallery(
                            discord.MediaGalleryItem(media=discord.UnfurledMediaItem(url=img_url))
                        )
                        container_items.append(gallery)

                    elif lower_token.startswith("text:"):
                        self._finalize_cv2_component(
                            pending_buttons,
                            component_args,
                            current_component,
                            container_items,
                            response,
                            _flush_buttons,
                            cv2_id_counter,
                            used_ids,
                        )
                        current_component = None
                        component_args = []
                        text_content = token[5:].strip()
                        container_items.append(discord_ui.TextDisplay(text_content))

                    elif lower_token.startswith("button:"):
                        if current_component and current_component != "button":
                            self._finalize_cv2_component(
                                pending_buttons,
                                component_args,
                                current_component,
                                container_items,
                                response,
                                _flush_buttons,
                                cv2_id_counter,
                                used_ids,
                            )
                        elif current_component == "button":
                            btn = self._build_cv2_button(
                                component_args, response, cv2_id_counter, used_ids
                            )
                            if btn:
                                pending_buttons.append(btn)

                        current_component = "button"
                        label = token[7:].strip()
                        component_args = [label]

                    elif lower_token.startswith("select:"):
                        self._finalize_cv2_component(
                            pending_buttons,
                            component_args,
                            current_component,
                            container_items,
                            response,
                            _flush_buttons,
                            cv2_id_counter,
                            used_ids,
                        )
                        current_component = "select"
                        placeholder = token[7:].strip()
                        component_args = [placeholder]

                    elif lower_token == "separator":
                        self._finalize_cv2_component(
                            pending_buttons,
                            component_args,
                            current_component,
                            container_items,
                            response,
                            _flush_buttons,
                            cv2_id_counter,
                            used_ids,
                        )
                        current_component = None
                        component_args = []
                        container_items.append(discord_ui.Separator())

                    elif lower_token.startswith("color:") or lower_token.startswith("colour:"):
                        sep_idx = token.index(":")
                        color_val = token[sep_idx + 1 :].strip().replace("#", "")
                        try:
                            container_color = discord.Color(min(int(color_val, 16), 0xFFFFFF))
                        except ValueError:
                            pass

                    else:
                        if current_component:
                            component_args.append(token)

                self._finalize_cv2_component(
                    pending_buttons,
                    component_args,
                    current_component,
                    container_items,
                    response,
                    _flush_buttons,
                    cv2_id_counter,
                    used_ids,
                )

                if container_items:
                    kwargs = {}
                    if container_color:
                        kwargs["accent_colour"] = container_color
                    container = discord_ui.Container(*container_items, **kwargs)
                    layout_view = ScriptLayoutView(response.actions)
                    layout_view.add_item(container)
                    response.layout_view = layout_view

            elif key == "button":
                self._finalize_component(view, "button", args, response)
                has_components = True

            elif key in ("select", "dropdown"):
                self._finalize_component(view, key, args, response)
                has_components = True

            elif key in ("attachment", "attach", "file"):
                url = args[0].strip()
                if url:
                    response.attachments.append(url)

            elif key in ("reaction", "react"):
                emoji_val = args[0].strip()
                if emoji_val:
                    response.reactions.append(emoji_val)

            elif key == "thread":
                name = args[0].strip()
                if name:
                    response.thread_name = name[:100]

            elif key in ("role", "add_role", "remove_role", "modal"):
                action_data = {}
                if ":" in value and not value.strip().startswith("{"):
                    from .TagScript.objects import EmbedAction

                    action_data = EmbedAction._parse_nested_dict(value)
                elif value.strip().startswith("{"):
                    from .TagScript.objects import EmbedAction

                    action_data = EmbedAction._parse_nested_dict(value[1:-1])
                else:
                    if key in ("role", "add_role", "remove_role"):
                        action_data = {"id": value.strip()}
                    else:
                        action_data = {"id": value.strip()}

                action = {"type": key, "data": action_data}
                response.extra_actions.append(action)

        if has_visual_data and len(response.embeds) < 10:
            if (
                embed.title
                or embed.description
                or embed.image
                or embed.thumbnail
                or embed.footer
                or embed.author
                or embed.fields
            ):
                response.embeds.append(embed)

        if has_components:
            response.view = view

        if response.embeds:
            response.layout_view = None

        return response

    def _finalize_component(self, view, type, args, response):
        if not type or not args:
            return

        if type == "button":
            label = args[0]
            style = discord.ButtonStyle.secondary
            custom_id = None
            url = None
            emoji = None
            disabled = False

            style_map = {
                "primary": discord.ButtonStyle.primary,
                "secondary": discord.ButtonStyle.secondary,
                "success": discord.ButtonStyle.success,
                "danger": discord.ButtonStyle.danger,
                "link": discord.ButtonStyle.link,
                "gray": discord.ButtonStyle.secondary,
                "green": discord.ButtonStyle.success,
                "red": discord.ButtonStyle.danger,
                "blue": discord.ButtonStyle.primary,
            }

            first_lower = label.lower()
            if first_lower in style_map and (len(args) == 1 or args[1].lower() not in style_map):
                style = style_map[first_lower]
                label = ""
                remaining_args = args[1:]
            else:
                remaining_args = args[1:]

            remaining_args = [arg for arg in remaining_args if arg]

            matched_style = False

            for arg in remaining_args[:]:
                lower_arg = arg.lower()

                if lower_arg.startswith("emoji:"):
                    emoji_str = arg[6:].strip()
                    if (
                        emoji_str.startswith("<")
                        and ":" in emoji_str
                        and not emoji_str.endswith(">")
                    ):
                        emoji_str += ">"

                    try:
                        from discord import PartialEmoji

                        emoji = PartialEmoji.from_str(emoji_str)
                    except:
                        if emoji_str.startswith("<") or ":" in emoji_str:
                            emoji = None
                        else:
                            emoji = emoji_str

                    remaining_args.remove(arg)

                elif lower_arg.startswith("label:"):
                    label = arg[6:].strip()
                    remaining_args.remove(arg)

                elif lower_arg.startswith("disabled:"):
                    disabled = lower_arg[9:].strip() == "true"
                    remaining_args.remove(arg)

                elif lower_arg.startswith("action="):
                    pass

            if len(remaining_args) > 0:
                possible_style = remaining_args[0].lower()
                if possible_style in style_map:
                    style = style_map[possible_style]
                    remaining_args.pop(0)

            if len(remaining_args) > 0:
                id_or_url = remaining_args[0]
                if style == discord.ButtonStyle.link:
                    url = id_or_url
                else:
                    custom_id = id_or_url
                remaining_args.pop(0)

            if style == discord.ButtonStyle.link and (not url or not self._is_valid_url(url)):
                return

            if style != discord.ButtonStyle.link and not custom_id:
                custom_id = f"btn_{len(view.children)}"

            action_data = None
            for arg in args:
                if arg.startswith("action="):
                    action_data = arg[7:].strip()
                    break

            if action_data and custom_id:
                response.actions[custom_id] = self._parse_action(action_data)

            current_buttons = [child for child in view.children if isinstance(child, ScriptButton)]
            if len(current_buttons) >= 5:
                return

            btn = ScriptButton(
                label=label,
                style=style,
                custom_id=custom_id,
                url=url,
                emoji=emoji,
                disabled=disabled,
            )
            view.add_item(btn)

        elif type in ("select", "dropdown"):
            if type == "dropdown":
                is_rumi_dropdown = True
            else:
                is_rumi_dropdown = False
                if len(args) >= 3 and any("|" in str(arg) for arg in args[2:]):
                    is_rumi_dropdown = True
                elif not any(str(arg).lower().startswith("option:") for arg in args):
                    is_rumi_dropdown = True

            if is_rumi_dropdown:
                custom_id = args[0].strip()
                placeholder = args[1].strip() if len(args) > 1 else "Select an option"
                options = []
                disabled = False

                for opt_str in args[2:]:
                    opt_str = opt_str.strip()
                    if not opt_str:
                        continue
                    if opt_str.lower().startswith("disabled:"):
                        disabled = opt_str[9:].strip() == "true"
                        continue
                    if opt_str.lower().startswith("action="):
                        action_data = opt_str[7:].strip()
                        response.actions[custom_id] = self._parse_action(action_data)
                        continue

                    parts = [p.strip() for p in opt_str.split("|")]
                    label = parts[0]
                    if not label:
                        continue

                    opt_act_str = parts[1] if len(parts) > 1 else None
                    description = parts[2] if len(parts) > 2 else None
                    emoji_str = parts[3] if len(parts) > 3 else None

                    if opt_act_str:
                        if opt_act_str.lower().startswith("reply="):
                            opt_act_str = f"response{{content: {opt_act_str[6:].strip()}}}"
                        act_key = f"{custom_id}:{label}"
                        response.actions[act_key] = self._parse_action(opt_act_str)

                    opt_kwargs = {"label": label, "value": label}
                    if description:
                        opt_kwargs["description"] = description
                    if emoji_str:
                        opt_kwargs["emoji"] = emoji_str

                    options.append(discord.SelectOption(**opt_kwargs))

                if options:
                    if len(options) > 25:
                        options = options[:25]

                    current_selects = [
                        child for child in view.children if isinstance(child, ScriptSelect)
                    ]
                    if len(current_selects) >= 2:
                        return

                    select = ScriptSelect(
                        placeholder=placeholder,
                        custom_id=custom_id,
                        options=options,
                        disabled=disabled,
                    )
                    view.add_item(select)
            else:
                placeholder = args[0]
                custom_id = None
                disabled = False
                options = []

                remaining_args = args[1:]

                if len(remaining_args) > 0 and not remaining_args[0].startswith(
                    ("option:", "disabled:", "action=")
                ):
                    custom_id = remaining_args[0]
                    remaining_args.pop(0)

                if not custom_id:
                    custom_id = f"sel_{len(view.children)}"

                action_data = None
                for arg in args:
                    if arg.lower().startswith("option:"):
                        break
                    if arg.startswith("action="):
                        action_data = arg[7:].strip()

                if action_data:
                    response.actions[custom_id] = self._parse_action(action_data)

                current_option = {}
                for arg in remaining_args:
                    if arg.lower().startswith("disabled:"):
                        disabled = arg[9:].strip() == "true"
                        continue

                    if arg.lower().startswith("option:"):
                        if current_option:
                            if "_action_str" in current_option:
                                opt_act_str = current_option.pop("_action_str")
                                opt_val_raw = current_option.get("value") or current_option.get(
                                    "label"
                                )
                                if opt_val_raw:
                                    act_key = f"{custom_id}:{opt_val_raw}"
                                    response.actions[act_key] = self._parse_action(opt_act_str)

                            options.append(discord.SelectOption(**current_option))
                            current_option = {}

                        label = arg[7:].strip()
                        current_option["label"] = label
                        continue

                    if "label" in current_option:
                        if arg.startswith("emoji:"):
                            current_option["emoji"] = arg[6:].strip()
                        elif arg.startswith("description:"):
                            current_option["description"] = arg[12:].strip()
                        elif arg.startswith("value:"):
                            current_option["value"] = arg[6:].strip()
                        elif arg.startswith("action="):
                            current_option["_action_str"] = arg[7:].strip()
                        elif "value" not in current_option:
                            current_option["value"] = arg

                if current_option:
                    if "_action_str" in current_option:
                        opt_act_str = current_option.pop("_action_str")
                        opt_val_raw = current_option.get("value") or current_option.get("label")
                        if opt_val_raw:
                            act_key = f"{custom_id}:{opt_val_raw}"
                            response.actions[act_key] = self._parse_action(opt_act_str)
                    options.append(discord.SelectOption(**current_option))

                if options:
                    if len(options) > 25:
                        options = options[:25]

                    current_selects = [
                        child for child in view.children if isinstance(child, ScriptSelect)
                    ]
                    if len(current_selects) >= 2:
                        return

                    select = ScriptSelect(
                        placeholder=placeholder,
                        custom_id=custom_id,
                        options=options,
                        disabled=disabled,
                    )
                    view.add_item(select)

    def _parse_action(self, action_str):
        from .TagScript.objects import EmbedAction

        return EmbedAction.from_string(action_str)

    def _finalize_cv2_component(
        self,
        pending_buttons,
        component_args,
        current_component,
        container_items,
        response,
        flush_buttons_fn,
        cv2_id_counter,
        used_ids,
    ):
        from discord import ui as discord_ui

        if current_component == "button" and component_args:
            btn = self._build_cv2_button(component_args, response, cv2_id_counter, used_ids)
            if btn:
                pending_buttons.append(btn)
            flush_buttons_fn()

        elif current_component == "select" and component_args:
            flush_buttons_fn()
            select = self._build_cv2_select(component_args, response, cv2_id_counter, used_ids)
            if select:
                row = discord_ui.ActionRow(select)
                container_items.append(row)

        else:
            flush_buttons_fn()

    def _build_cv2_button(self, args, response, cv2_id_counter, used_ids):
        import discord as _discord
        from discord import ui as discord_ui

        if not args:
            return None

        label = args[0]
        style = _discord.ButtonStyle.secondary
        custom_id = None
        url = None
        emoji = None
        disabled = False

        style_map = {
            "primary": _discord.ButtonStyle.primary,
            "secondary": _discord.ButtonStyle.secondary,
            "success": _discord.ButtonStyle.success,
            "danger": _discord.ButtonStyle.danger,
            "link": _discord.ButtonStyle.link,
            "gray": _discord.ButtonStyle.secondary,
            "green": _discord.ButtonStyle.success,
            "red": _discord.ButtonStyle.danger,
            "blue": _discord.ButtonStyle.primary,
        }

        first_lower = label.lower()
        if first_lower in style_map and (len(args) == 1 or args[1].lower() not in style_map):
            style = style_map[first_lower]
            label = ""
            remaining_args = [a for a in args[1:] if a]
        else:
            remaining_args = [a for a in args[1:] if a]

        for arg in remaining_args[:]:
            lower_arg = arg.lower()
            if lower_arg.startswith("emoji:"):
                emoji_str = arg[6:].strip()
                if emoji_str.startswith("<") and ":" in emoji_str and not emoji_str.endswith(">"):
                    emoji_str += ">"
                try:
                    from discord import PartialEmoji

                    emoji = PartialEmoji.from_str(emoji_str)
                except:
                    emoji = (
                        emoji_str if not (emoji_str.startswith("<") or ":" in emoji_str) else None
                    )
                remaining_args.remove(arg)

            elif lower_arg.startswith("label:"):
                label = arg[6:].strip()
                remaining_args.remove(arg)

            elif lower_arg.startswith("disabled:"):
                disabled = lower_arg[9:].strip() == "true"
                remaining_args.remove(arg)

            elif lower_arg.startswith("action="):
                pass

        if remaining_args:
            possible_style = remaining_args[0].lower()
            if possible_style in style_map:
                style = style_map[possible_style]
                remaining_args.pop(0)

        if remaining_args:
            id_or_url = remaining_args[0]
            if style == _discord.ButtonStyle.link:
                url = id_or_url
                if not self._is_valid_url(url):
                    return None
            else:
                custom_id = id_or_url
            remaining_args.pop(0)

        if style != _discord.ButtonStyle.link and not custom_id:
            cv2_id_counter[0] += 1
            custom_id = f"cv2_btn_{cv2_id_counter[0]}"

        if custom_id and custom_id in used_ids:
            cv2_id_counter[0] += 1
            custom_id = f"{custom_id}_{cv2_id_counter[0]}"
        if custom_id:
            used_ids.add(custom_id)

        action_data = None
        for arg in args:
            if arg.startswith("action="):
                action_data = arg[7:].strip()
                break

        if action_data and custom_id:
            response.actions[custom_id] = self._parse_action(action_data)

        kwargs = {"label": label, "style": style, "disabled": disabled}
        if custom_id:
            kwargs["custom_id"] = custom_id
        if url:
            kwargs["url"] = url
        if emoji:
            kwargs["emoji"] = emoji

        btn = ScriptButton(**kwargs)
        return btn

    def _build_cv2_select(self, args, response, cv2_id_counter, used_ids):
        import discord as _discord

        if not args:
            return None

        placeholder = args[0]
        custom_id = None
        disabled = False
        options = []

        remaining_args = args[1:]

        if remaining_args and not remaining_args[0].startswith(("option:", "disabled:", "action=")):
            custom_id = remaining_args[0]
            remaining_args.pop(0)

        if not custom_id:
            cv2_id_counter[0] += 1
            custom_id = f"cv2_sel_{cv2_id_counter[0]}"

        if custom_id in used_ids:
            cv2_id_counter[0] += 1
            custom_id = f"{custom_id}_{cv2_id_counter[0]}"
        used_ids.add(custom_id)

        action_data = None
        for arg in args:
            if arg.lower().startswith("option:"):
                break
            if arg.startswith("action="):
                action_data = arg[7:].strip()

        if action_data:
            response.actions[custom_id] = self._parse_action(action_data)

        current_option = {}
        for arg in remaining_args:
            if arg.lower().startswith("disabled:"):
                disabled = arg[9:].strip() == "true"
                continue

            if arg.lower().startswith("option:"):
                if current_option:
                    if "_action_str" in current_option:
                        opt_act_str = current_option.pop("_action_str")
                        opt_val_raw = current_option.get("value") or current_option.get("label")
                        if opt_val_raw:
                            act_key = f"{custom_id}:{opt_val_raw}"
                            response.actions[act_key] = self._parse_action(opt_act_str)
                    options.append(_discord.SelectOption(**current_option))
                    current_option = {}
                label = arg[7:].strip()
                current_option["label"] = label
                continue

            if "label" in current_option:
                if arg.startswith("emoji:"):
                    current_option["emoji"] = arg[6:].strip()
                elif arg.startswith("description:"):
                    current_option["description"] = arg[12:].strip()
                elif arg.startswith("value:"):
                    current_option["value"] = arg[6:].strip()
                elif arg.startswith("action="):
                    current_option["_action_str"] = arg[7:].strip()
                elif "value" not in current_option:
                    current_option["value"] = arg

        if current_option:
            if "_action_str" in current_option:
                opt_act_str = current_option.pop("_action_str")
                opt_val_raw = current_option.get("value") or current_option.get("label")
                if opt_val_raw:
                    act_key = f"{custom_id}:{opt_val_raw}"
                    response.actions[act_key] = self._parse_action(opt_act_str)
            options.append(_discord.SelectOption(**current_option))

        if options and len(options) > 25:
            options = options[:25]

        if not options:
            options = [_discord.SelectOption(label="No options", value="_none")]

        select = ScriptSelect(
            placeholder=placeholder,
            custom_id=custom_id,
            options=options,
            disabled=disabled,
        )
        return select
