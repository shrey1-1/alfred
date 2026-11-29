# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

from pydantic import BaseModel, ConfigDict


class CogBaseModel(BaseModel):
    """Base for cog-level data models — validates from db rows and allows arbitrary types."""

    model_config = ConfigDict(
        arbitrary_types_allowed=True,
        from_attributes=True,
        populate_by_name=True,
    )
