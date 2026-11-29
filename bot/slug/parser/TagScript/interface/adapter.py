# Copied from slug (https://github.com/slug-discord/slug), MIT License, Copyright (c) 2026 slug.
from __future__ import annotations

from typing import (
    TYPE_CHECKING,
    Optional,
)

if TYPE_CHECKING:
    from ..interpreter import Context


class Adapter:
    def __repr__(self):
        return f"<{type(self).__qualname__} at {hex(id(self))}>"

    def get_value(self, ctx: Context) -> Optional[str]:
        raise NotImplementedError
