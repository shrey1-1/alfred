# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, Optional

from cogs.setup.listeners.logging import invalidate_log_cache


@dataclass
class GuildLoggingConfigModel:
    guild_id: int
    mappings: Dict[str, int] = field(default_factory=dict)

    def set_mapping(
        self,
        event_code: str,
        channel_id: int,
    ) -> None:
        self.mappings[event_code] = channel_id

    def remove_mapping(
        self,
        event_code: str,
    ) -> Optional[int]:
        return self.mappings.pop(event_code, None)

    def clear(self) -> None:
        self.mappings.clear()


class LoggingDatabaseManager:
    @classmethod
    async def load_guild_config_async(
        cls,
        bot: Any,
        guild_id: int,
    ) -> GuildLoggingConfigModel:
        rows = await bot.db.fetch(
            "SELECT event, channel_id FROM public.logging WHERE guild_id = $1",
            guild_id,
        )
        mappings = {str(r["event"]): int(r["channel_id"]) for r in rows}
        return GuildLoggingConfigModel(
            guild_id=guild_id,
            mappings=mappings,
        )

    @classmethod
    async def save_guild_config_async(
        cls,
        bot: Any,
        config: GuildLoggingConfigModel,
    ) -> None:
        for event_code, channel_id in config.mappings.items():
            await bot.db.execute(
                """
                INSERT INTO public.logging (guild_id, event, channel_id)
                VALUES ($1, $2, $3)
                ON CONFLICT (guild_id, event) DO UPDATE SET channel_id = $3
                """,
                config.guild_id,
                event_code,
                channel_id,
            )
        invalidate_log_cache(config.guild_id)

    @classmethod
    async def reset_guild_config_async(
        cls,
        bot: Any,
        guild_id: int,
    ) -> None:
        await bot.db.execute(
            "DELETE FROM public.logging WHERE guild_id = $1",
            guild_id,
        )
        invalidate_log_cache(guild_id)
