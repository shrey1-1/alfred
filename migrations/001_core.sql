-- Per-server settings. Phase 0 stores the prefix; later phases add columns
-- or their own tables in new migration files. Never edit an applied migration.
CREATE TABLE guild_settings (
    guild_id   BIGINT PRIMARY KEY,
    prefix     TEXT CHECK (prefix IS NULL OR char_length(prefix) BETWEEN 1 AND 10),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
