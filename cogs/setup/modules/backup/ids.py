# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

import secrets
import string


_ALPHABET = string.ascii_letters + string.digits
_SHORT_ID_LEN = 12


def make_short_id() -> str:
    return "".join(secrets.choice(_ALPHABET) for _ in range(_SHORT_ID_LEN))


def looks_like_short_id(
    value: str,
) -> bool:
    if len(value) != _SHORT_ID_LEN:
        return False
    return all(c in _ALPHABET for c in value)
