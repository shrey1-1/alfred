# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
import os
import random
from typing import List, Dict, Any, Tuple
from abc import ABC, abstractmethod


class BaseAIClient(ABC):
    """Abstract base class for all AI providers."""

    def __init__(self, model_request_id: str):
        self.model_request_id = model_request_id

    @abstractmethod
    async def generate(
        self, messages: List[Dict[str, Any]], timeout: int = 60
    ) -> Tuple[str, List[Dict[str, Any]]]:
        """Generate a response from the AI model. Returns (content, tool_calls)."""
        pass


class MistralClient(BaseAIClient):
    """Client for Native Mistral Agents using httpx."""

    async def generate(
        self, messages: List[Dict[str, Any]], timeout: int = 60
    ) -> Tuple[str, List[Dict[str, Any]]]:
        import httpx

        api_keys = os.getenv("MISTRAL_API_KEY", "").split(",")
        api_keys = [k.strip() for k in api_keys if k.strip()]
        if not api_keys:
            raise ValueError("No MISTRAL_API_KEY provided")

        random.shuffle(api_keys)
        last_exc = None

        system_text = ""
        filtered_messages = []
        for m in messages:
            if m.get("role") == "system":
                content = m.get("content", "")
                if isinstance(content, list):
                    system_text += "\n" + " ".join(
                        [part["text"] for part in content if part.get("type") == "text"]
                    )
                else:
                    system_text += "\n" + str(content)
                continue

            new_m = m.copy()
            if isinstance(m.get("content"), list):
                text_parts = []
                other_parts = []
                for part in m["content"]:
                    if part.get("type") == "text":
                        text_parts.append(part.get("text", ""))
                    else:
                        other_parts.append(part)
                new_m["content"] = [{"type": "text", "text": " ".join(text_parts)}, *other_parts]
            else:
                new_m["content"] = str(m.get("content", ""))
            filtered_messages.append(new_m)

        if system_text.strip() and filtered_messages:
            first_content = filtered_messages[0]["content"]
            prefix = f"[SYSTEM INSTRUCTIONS]\n{system_text.strip()}\n\n[USER MESSAGE]\n"
            if isinstance(first_content, list):
                first_content[0]["text"] = prefix + first_content[0]["text"]
            else:
                filtered_messages[0]["content"] = prefix + first_content

        for key in api_keys:
            try:
                async with httpx.AsyncClient() as http_client:
                    _r = await http_client.post(
                        "https://api.mistral.ai/v1/agents/completions",
                        headers={"Authorization": f"Bearer {key}"},
                        json={"agent_id": self.model_request_id, "messages": filtered_messages},
                        timeout=float(timeout),
                    )
                    _r.raise_for_status()
                    _data = _r.json()
                    msg_obj = _data["choices"][0]["message"]
                    content = msg_obj.get("content") or ""
                    tool_calls = msg_obj.get("tool_calls", [])
                    return content.strip(), tool_calls
            except Exception as e:
                last_exc = e
                continue

        raise last_exc or Exception("Mistral provider failed.")


class MistralVisionClient(BaseAIClient):
    """Plain /v1/chat/completions call — the slug-agent agent endpoint ignores image_url content entirely regardless of payload shape (verified against the live API), so callers needing real image understanding must use this instead."""

    async def generate(
        self, messages: List[Dict[str, Any]], timeout: int = 60
    ) -> Tuple[str, List[Dict[str, Any]]]:
        import httpx

        api_keys = os.getenv("MISTRAL_API_KEY", "").split(",")
        api_keys = [k.strip() for k in api_keys if k.strip()]
        if not api_keys:
            raise ValueError("No MISTRAL_API_KEY provided")

        random.shuffle(api_keys)
        last_exc = None

        for key in api_keys:
            try:
                async with httpx.AsyncClient() as http_client:
                    _r = await http_client.post(
                        "https://api.mistral.ai/v1/chat/completions",
                        headers={"Authorization": f"Bearer {key}"},
                        json={"model": self.model_request_id, "messages": messages},
                        timeout=float(timeout),
                    )
                    _r.raise_for_status()
                    _data = _r.json()
                    msg_obj = _data["choices"][0]["message"]
                    content = msg_obj.get("content") or ""
                    tool_calls = msg_obj.get("tool_calls", [])
                    return content.strip(), tool_calls
            except Exception as e:
                last_exc = e
                continue

        raise last_exc or Exception("Mistral vision provider failed.")


class NavyClient(BaseAIClient):
    """Client for OpenAI-compatible Navy APIs."""

    async def generate(
        self, messages: List[Dict[str, Any]], timeout: int = 60
    ) -> Tuple[str, List[Dict[str, Any]]]:
        import httpx

        api_keys = os.getenv("NAVY_API_KEYS", os.getenv("NAVY_API_KEY", "")).split(",")
        api_keys = [k.strip() for k in api_keys if k.strip()]
        if not api_keys:
            raise ValueError("No NAVY_API_KEYS provided")

        random.shuffle(api_keys)
        last_exc = None

        for key in api_keys:
            try:
                async with httpx.AsyncClient() as http_client:
                    _r = await http_client.post(
                        "https://api.navy/v1/chat/completions",
                        headers={"Authorization": f"Bearer {key}"},
                        json={"model": self.model_request_id, "messages": messages},
                        timeout=float(timeout),
                    )
                    _r.raise_for_status()
                    _data = _r.json()
                    msg_obj = _data["choices"][0]["message"]
                    content = msg_obj.get("content") or ""
                    tool_calls = msg_obj.get("tool_calls", [])
                    return content.strip(), tool_calls
            except Exception as e:
                last_exc = e
                continue

        raise last_exc or Exception("Navy provider failed.")


class AIProviderFactory:
    """Factory to instantiate the correct AI client based on the provider string."""

    @staticmethod
    def get_client(provider: str, model_request_id: str) -> BaseAIClient:
        if provider == "mistral":
            return MistralClient(model_request_id)
        return NavyClient(model_request_id)
