# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

import sys
import traceback
from typing import TYPE_CHECKING, Dict, List, Optional

import discord
from discord import ChannelType, Interaction, Object, utils
from discord.ui import ChannelSelect, Label, Modal

from bot.slug.compat import COLORS, EMOJIS
from cogs.setup.modules.logging.constants import CATEGORY_EVENTS, CATEGORY_NAMES
from cogs.setup.modules.logging.storage import LoggingDatabaseManager

if TYPE_CHECKING:
    from cogs.setup.modules.logging.views import BaseLoggingView


class EventChannelConfigModal(Modal):
    def __init__(
        self,
        category_key: str,
        selected_sub_events: List[str],
        parent_view: BaseLoggingView,
    ) -> None:
        sub_events_map = CATEGORY_EVENTS.get(category_key, {})
        category_name = CATEGORY_NAMES.get(category_key, category_key.capitalize())

        if "all" in selected_sub_events:
            title_text = f"Config: All {category_name} Events"[:45]
        elif len(selected_sub_events) == 1:
            code = selected_sub_events[0]
            name = sub_events_map.get(code, code)
            title_text = f"Config: {name}"[:45]
        else:
            title_text = f"Config {len(selected_sub_events)} Events"[:45]

        super().__init__(
            title=title_text,
        )

        self.category_key: str = category_key
        self.selected_sub_events: List[str] = selected_sub_events
        self.parent_view: BaseLoggingView = parent_view
        self.selects: Dict[str, ChannelSelect] = {}

        if "all" in selected_sub_events:
            channel_select = ChannelSelect(
                placeholder=f"Select channel for ALL {category_name} events"[:100],
                min_values=1,
                max_values=1,
                channel_types=[ChannelType.text, ChannelType.news],
                required=True,
            )
            self.selects["all"] = channel_select
            label_wrapper = Label(
                text="Channel for All Events"[:45],
                component=channel_select,
            )
            self.add_item(label_wrapper)
        elif len(selected_sub_events) > 1:
            channel_select = ChannelSelect(
                placeholder=f"Select channel for {len(selected_sub_events)} selected events"[:100],
                min_values=1,
                max_values=1,
                channel_types=[ChannelType.text, ChannelType.news],
                required=True,
            )
            self.selects["multi"] = channel_select
            label_wrapper = Label(
                text=f"Channel for {len(selected_sub_events)} Selected Events"[:45],
                component=channel_select,
            )
            self.add_item(label_wrapper)
        else:
            event_code = selected_sub_events[0]
            event_label = sub_events_map.get(event_code, event_code)
            staged_id = getattr(parent_view, "staged_config", {}).get(event_code)

            default_val = [Object(id=int(staged_id))] if staged_id else utils.MISSING

            channel_select = ChannelSelect(
                placeholder=f"Select channel for {event_label}"[:100],
                min_values=1,
                max_values=1,
                channel_types=[ChannelType.text, ChannelType.news],
                default_values=default_val,
                required=True,
            )
            self.selects[event_code] = channel_select

            label_wrapper = Label(
                text=f"Channel for {event_label}"[:45],
                component=channel_select,
            )
            self.add_item(label_wrapper)

    async def on_submit(
        self,
        interaction: Interaction,
    ) -> None:
        try:
            target_ch_id: Optional[int] = None

            if "all" in self.selects:
                all_select = self.selects["all"]
                if all_select.values:
                    selected_item = all_select.values[0]
                    target_ch_id = (
                        selected_item.id if hasattr(selected_item, "id") else int(selected_item)
                    )
                    sub_events_map = CATEGORY_EVENTS.get(self.category_key, {})
                    for event_code in sub_events_map.keys():
                        if hasattr(self.parent_view, "staged_config"):
                            self.parent_view.staged_config[event_code] = target_ch_id
                        else:
                            config_model = await LoggingDatabaseManager.load_guild_config_async(
                                bot=interaction.client,
                                guild_id=interaction.guild.id,
                            )
                            config_model.set_mapping(
                                event_code=event_code,
                                channel_id=target_ch_id,
                            )
                            await LoggingDatabaseManager.save_guild_config_async(
                                bot=interaction.client,
                                config=config_model,
                            )
            elif "multi" in self.selects:
                multi_select = self.selects["multi"]
                if multi_select.values:
                    selected_item = multi_select.values[0]
                    target_ch_id = (
                        selected_item.id if hasattr(selected_item, "id") else int(selected_item)
                    )
                    for event_code in self.selected_sub_events:
                        if hasattr(self.parent_view, "staged_config"):
                            self.parent_view.staged_config[event_code] = target_ch_id
                        else:
                            config_model = await LoggingDatabaseManager.load_guild_config_async(
                                bot=interaction.client,
                                guild_id=interaction.guild.id,
                            )
                            config_model.set_mapping(
                                event_code=event_code,
                                channel_id=target_ch_id,
                            )
                            await LoggingDatabaseManager.save_guild_config_async(
                                bot=interaction.client,
                                config=config_model,
                            )
            else:
                for event_code, channel_select in self.selects.items():
                    if channel_select.values:
                        selected_item = channel_select.values[0]
                        target_ch_id = (
                            selected_item.id if hasattr(selected_item, "id") else int(selected_item)
                        )
                        if hasattr(self.parent_view, "staged_config"):
                            self.parent_view.staged_config[event_code] = target_ch_id
                        else:
                            config_model = await LoggingDatabaseManager.load_guild_config_async(
                                bot=interaction.client,
                                guild_id=interaction.guild.id,
                            )
                            config_model.set_mapping(
                                event_code=event_code,
                                channel_id=target_ch_id,
                            )
                            await LoggingDatabaseManager.save_guild_config_async(
                                bot=interaction.client,
                                config=config_model,
                            )

            if hasattr(self.parent_view, "pending_selected_sub_events"):
                self.parent_view.pending_selected_sub_events = []

            if hasattr(self.parent_view, "build_view"):
                view = await self.parent_view.build_view(
                    interaction=interaction,
                )
                await interaction.response.edit_message(
                    embed=None,
                    view=view,
                )
            else:
                await interaction.response.defer()
        except Exception as err:
            print(
                f"[ERROR] Modal submission failure: {err}",
                file=sys.stderr,
            )
            traceback.print_exc()

    async def on_error(
        self,
        interaction: Interaction,
        error: Exception,
    ) -> None:
        print(
            f"[ERROR] Modal error in {self.__class__.__name__}: {error}",
            file=sys.stderr,
        )
        traceback.print_exception(
            type(error),
            error,
            error.__traceback__,
            file=sys.stderr,
        )
        if isinstance(error, discord.NotFound) and getattr(error, "code", None) == 10062:
            return
        if not interaction.response.is_done():
            try:
                embed = discord.Embed(
                    color=COLORS.WARN,
                    description=f"{EMOJIS.CONTEXT.WARN} {interaction.user.mention}: `{error}`",
                )
                await interaction.response.send_message(
                    embed=embed,
                    ephemeral=True,
                )
            except discord.HTTPException:
                pass
