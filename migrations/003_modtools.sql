-- Tables for the slug-derived server tools (cogs/modtools).
-- Definitions copied from slug's schema (MIT, Copyright (c) 2026 slug).

CREATE SCHEMA IF NOT EXISTS mod;

ALTER TABLE guild_settings
    ADD COLUMN lock_role_id    BIGINT,
    ADD COLUMN lock_ignore_ids BIGINT[] NOT NULL DEFAULT '{}';

CREATE TABLE IF NOT EXISTS mod.jail_config (
    guild_id       BIGINT PRIMARY KEY,
    role_id        BIGINT,
    channel_id     BIGINT,
    log_channel_id BIGINT,
    category_id    BIGINT,
    dm_message     TEXT,
    channel_message TEXT
);

CREATE TABLE IF NOT EXISTS mod.jail_managers (
    guild_id BIGINT NOT NULL,
    entity_id BIGINT NOT NULL,
    type TEXT NOT NULL, -- 'user' or 'role'
    PRIMARY KEY (guild_id, entity_id, type)
);

CREATE TABLE IF NOT EXISTS mod.jail_roles (
    guild_id BIGINT  NOT NULL,
    user_id  BIGINT  NOT NULL,
    roles    BIGINT[] NOT NULL DEFAULT '{}',
    PRIMARY KEY (guild_id, user_id)
);

CREATE TABLE IF NOT EXISTS mod.tempjail (
    guild_id     BIGINT NOT NULL,
    user_id      BIGINT NOT NULL,
    moderator_id BIGINT NOT NULL,
    reason       TEXT NOT NULL DEFAULT 'No reason provided',
    expires_at   TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (guild_id, user_id)
);

CREATE TABLE IF NOT EXISTS mod.chatban_config (
    guild_id BIGINT PRIMARY KEY,
    role_id BIGINT,
    log_channel_id BIGINT
);

CREATE TABLE IF NOT EXISTS mod.chatban_managers (
    guild_id BIGINT NOT NULL,
    entity_id BIGINT NOT NULL,
    type TEXT NOT NULL, -- 'user' or 'role'
    PRIMARY KEY (guild_id, entity_id, type)
);

CREATE TABLE IF NOT EXISTS mod.chat_bans (
    guild_id  BIGINT NOT NULL,
    target_id BIGINT NOT NULL,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    PRIMARY KEY (guild_id, target_id)
);

CREATE TABLE IF NOT EXISTS mod.vcban_config (
    guild_id BIGINT PRIMARY KEY,
    role_id BIGINT,
    log_channel_id BIGINT
);

CREATE TABLE IF NOT EXISTS mod.vcban_managers (
    guild_id BIGINT NOT NULL,
    entity_id BIGINT NOT NULL,
    type TEXT NOT NULL, -- 'user' or 'role'
    PRIMARY KEY (guild_id, entity_id, type)
);

CREATE TABLE IF NOT EXISTS mod.vc_bans (
    guild_id   BIGINT NOT NULL,
    target_id  BIGINT NOT NULL,
    PRIMARY KEY (guild_id, target_id)
);

CREATE TABLE IF NOT EXISTS mod.tempvcmute (
    guild_id     BIGINT NOT NULL,
    user_id      BIGINT NOT NULL,
    moderator_id BIGINT NOT NULL,
    reason       TEXT NOT NULL DEFAULT 'No reason provided',
    expires_at   TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (guild_id, user_id)
);

CREATE TABLE IF NOT EXISTS mod.immune (
    guild_id BIGINT NOT NULL,
    entity_id BIGINT NOT NULL,
    role_id BIGINT,
    type TEXT NOT NULL CHECK (type IN ('user', 'role')),
    PRIMARY KEY (guild_id, entity_id, type)
);

CREATE TABLE IF NOT EXISTS public.forcenick (
    guild_id BIGINT NOT NULL,
    user_id BIGINT NOT NULL,
    nickname TEXT NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (guild_id, user_id)
);

CREATE TABLE IF NOT EXISTS public.extra_owners (
    guild_id BIGINT PRIMARY KEY,
    user_id  BIGINT NOT NULL
);

CREATE TABLE IF NOT EXISTS public.thread (
    guild_id   BIGINT NOT NULL,
    thread_id  BIGINT NOT NULL,
    PRIMARY KEY (guild_id, thread_id)
);

CREATE TABLE IF NOT EXISTS mod.temprole (
    guild_id     BIGINT NOT NULL,
    user_id      BIGINT NOT NULL,
    role_id      BIGINT NOT NULL,
    moderator_id BIGINT NOT NULL,
    reason       TEXT NOT NULL DEFAULT 'No reason provided',
    expires_at   TIMESTAMPTZ,
    PRIMARY KEY (guild_id, user_id, role_id)
);
CREATE INDEX IF NOT EXISTS idx_temprole_expires ON mod.temprole (expires_at);
