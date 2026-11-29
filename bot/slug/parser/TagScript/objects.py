# Copied from slug (https://github.com/slug-discord/slug), MIT License, Copyright (c) 2026 slug.
from typing import TYPE_CHECKING, Dict, List, Optional, Any
import discord

if TYPE_CHECKING:
    pass


class EmbedAction:
    def __init__(self, type: str, data: Dict[str, Any]):
        self.type = type
        self.data = data

    def to_dict(self) -> Dict[str, Any]:
        return {"type": self.type, "data": self.data}

    @classmethod
    def from_string(cls, action_str: str) -> Optional[Dict[str, Any]]:
        idx = action_str.find("{")
        if idx == -1:
            parts = [p.strip() for p in action_str.split("&&")]
            if not parts:
                return None
            first_part = parts[0]
            if ":" in first_part:
                action_prefix, action_target = first_part.split(":", 1)
                normalized_type = action_prefix.strip().replace(":", ".")
                target = action_target.strip()
                return {"type": normalized_type, "data": {"target": target, "args": parts[1:]}}
            return None

        act_type = action_str[:idx].strip()
        inner_content = action_str[idx + 1 : -1].strip()
        data = cls._parse_nested_dict(inner_content)

        return {"type": act_type, "data": data}

    @staticmethod
    def _parse_nested_dict(content: str) -> Dict[str, Any]:
        data = {}
        current_key = None
        buffer = []
        brace_count = 0

        i = 0
        while i < len(content):
            if content[i] == "{" and brace_count == 0:
                block_is_value = False
                if current_key:
                    val = "".join(buffer).strip()
                    if not val:
                        block_is_value = True
                    else:
                        processed_val = EmbedAction._process_value(val)
                        EmbedAction._add_to_data(data, current_key, processed_val)
                        current_key = None
                        buffer = []

                i += 1
                block_start = i
                inner_brace = 1
                while i < len(content) and inner_brace > 0:
                    if content[i] == "{":
                        inner_brace += 1
                    elif content[i] == "}":
                        inner_brace -= 1
                    i += 1

                if inner_brace == 0:
                    block_content = content[block_start : i - 1]
                    if block_is_value:
                        if current_key == "container":
                            nested_val = block_content
                        else:
                            nested_val = EmbedAction._parse_nested_dict(block_content)
                        EmbedAction._add_to_data(data, current_key, nested_val)
                        current_key = None
                        buffer = []
                    else:
                        if ":" in block_content:
                            b_key, b_val = block_content.split(":", 1)
                            processed_val = EmbedAction._process_value(b_val.strip())
                            EmbedAction._add_to_data(data, b_key.strip(), processed_val)
                continue

            char = content[i]

            if char == "{":
                brace_count += 1
                buffer.append(char)
            elif char == "}":
                brace_count -= 1
                buffer.append(char)
            elif char == ":" and brace_count == 0 and current_key is None:
                current_key = "".join(buffer).strip()
                buffer = []
            elif char == "&" and brace_count == 0:
                if i + 1 < len(content) and content[i + 1] == "&":
                    if current_key:
                        val = "".join(buffer).strip()
                        processed_val = EmbedAction._process_value(val)
                        EmbedAction._add_to_data(data, current_key, processed_val)
                    current_key = None
                    buffer = []
                    i += 1
                else:
                    buffer.append(char)
            else:
                buffer.append(char)
            i += 1

        if current_key:
            val = "".join(buffer).strip()
            processed_val = EmbedAction._process_value(val)
            EmbedAction._add_to_data(data, current_key, processed_val)

        elif not data and buffer:
            val = "".join(buffer).strip()
            if val:
                data["content"] = val

        return data

    @staticmethod
    def _add_to_data(data, key, val):
        if key in data:
            if isinstance(data[key], list):
                data[key].append(val)
            else:
                data[key] = [data[key], val]
        else:
            data[key] = val

    @staticmethod
    def _process_value(val: str) -> Any:
        val = val.strip()
        if val.endswith("$v"):
            val = val[:-2].strip()
        if val.startswith("{") and val.endswith("}"):
            return EmbedAction._parse_nested_dict(val[1:-1])
        return val


class EmbedResponse:
    def __init__(self):
        self.content: Optional[str] = None
        self.embeds: List[discord.Embed] = []
        self.view: Optional[discord.ui.View] = None
        self.layout_view: Optional[discord.ui.LayoutView] = None
        self.actions: Dict[str, dict] = {}
        self.extra_actions: List[Dict[str, Any]] = []
        self.attachments: List[str] = []
        self.reactions: List[str] = []
        self.thread_name: Optional[str] = None

    @property
    def embed(self) -> Optional[discord.Embed]:
        return self.embeds[0] if self.embeds else None

    @embed.setter
    def embed(self, value):
        if value is None:
            return
        if not self.embeds:
            self.embeds.append(value)
        else:
            self.embeds[0] = value
