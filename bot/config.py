"""Settings from environment variables (Docker Compose loads them from .env)."""

import os
from dataclasses import dataclass


def _int(name: str, default: int | None = None) -> int | None:
    raw = os.environ.get(name, "").strip()
    return int(raw) if raw else default


def _ids(name: str) -> frozenset[int]:
    return frozenset(int(x) for x in os.environ.get(name, "").replace(" ", "").split(",") if x)


@dataclass(frozen=True)
class Config:
    token: str
    client_id: int | None
    owner_ids: frozenset[int]
    error_log_channel_id: int | None
    guild_events_log_channel_id: int | None
    command_webhook_url: str | None
    env: str
    log_level: str
    postgres_dsn: str
    postgres_min_size: int
    postgres_max_size: int
    squall_url: str | None

    @property
    def dev(self) -> bool:
        return self.env != "production"


def load() -> Config:
    token = os.environ.get("DISCORD_TOKEN", "").strip()
    if not token:
        raise RuntimeError("DISCORD_TOKEN is not set (see .env.example)")
    password = os.environ.get("POSTGRES_PASSWORD", "")
    if not password:
        raise RuntimeError("POSTGRES_PASSWORD is not set (see .env.example)")
    e = os.environ.get
    return Config(
        token=token,
        client_id=_int("DISCORD_CLIENT_ID"),
        owner_ids=_ids("OWNER_IDS"),
        error_log_channel_id=_int("ERROR_LOG_CHANNEL_ID"),
        guild_events_log_channel_id=_int("GUILD_EVENTS_LOG_CHANNEL_ID"),
        command_webhook_url=e("COMMAND_WEBHOOK_URL") or None,
        env=e("ENV", "development"),
        log_level=e("LOG_LEVEL", "INFO").upper(),
        postgres_dsn=dsn(),
        postgres_min_size=_int("POSTGRES_MIN_SIZE", 2),
        postgres_max_size=_int("POSTGRES_MAX_SIZE", 10),
        squall_url=(e("SQUALL_URL") or "").rstrip("/") or None,
    )


def dsn() -> str:
    """Build the Postgres DSN without ever logging the password."""
    from urllib.parse import quote

    e = os.environ.get
    user = quote(e("POSTGRES_USER", "alfred"), safe="")
    password = quote(e("POSTGRES_PASSWORD", ""), safe="")
    host = e("POSTGRES_HOST", "localhost")
    port = e("POSTGRES_PORT", "5432")
    db = e("POSTGRES_DB", "alfred")
    return f"postgresql://{user}:{password}@{host}:{port}/{db}"
