-- Tables for Phase 7: music, VoiceMaster and TTS.
-- Generated from slug's baseline schema plus every later slug migration that
-- touches these tables, in order (MIT, Copyright (c) 2026 slug). Statements are
-- made idempotent because slug's history re-declares objects its baseline has.

CREATE SCHEMA IF NOT EXISTS statistics;
CREATE SCHEMA IF NOT EXISTS voicemaster;


-- from slug baseline.sql
CREATE TABLE IF NOT EXISTS public.music_source (
    user_id   BIGINT PRIMARY KEY,
    source    TEXT NOT NULL DEFAULT 'spotify'
);
CREATE TABLE IF NOT EXISTS public.guild_247 (
    guild_id  BIGINT PRIMARY KEY,
    enabled   BOOLEAN NOT NULL DEFAULT FALSE,
    enabled_by BIGINT,
    enabled_at TIMESTAMPTZ DEFAULT NOW()
);
CREATE TABLE IF NOT EXISTS public.user_playlists (
    id          BIGSERIAL PRIMARY KEY,
    user_id     BIGINT NOT NULL,
    name        TEXT NOT NULL,
    created_at  TIMESTAMPTZ DEFAULT NOW(),
    UNIQUE (user_id, name)
);
CREATE INDEX IF NOT EXISTS idx_user_playlists_user ON public.user_playlists (user_id);
CREATE TABLE IF NOT EXISTS public.playlist_tracks (
    id          BIGSERIAL PRIMARY KEY,
    playlist_id BIGINT NOT NULL REFERENCES public.user_playlists(id) ON DELETE CASCADE,
    title       TEXT NOT NULL,
    uri         TEXT NOT NULL,
    author      TEXT,
    duration_ms BIGINT NOT NULL DEFAULT 0,
    added_at    TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_playlist_tracks_playlist ON public.playlist_tracks (playlist_id);
CREATE TABLE IF NOT EXISTS public.user_liked_songs (
    id          BIGSERIAL PRIMARY KEY,
    user_id     BIGINT NOT NULL,
    title       TEXT NOT NULL,
    uri         TEXT NOT NULL,
    author      TEXT,
    duration_ms BIGINT NOT NULL DEFAULT 0,
    added_at    TIMESTAMPTZ DEFAULT NOW(),
    UNIQUE (user_id, uri)
);
CREATE INDEX IF NOT EXISTS idx_user_liked_songs_user ON public.user_liked_songs (user_id);
CREATE TABLE IF NOT EXISTS statistics.music_plays (
    id          BIGSERIAL   PRIMARY KEY,
    user_id     BIGINT      NOT NULL,
    guild_id    BIGINT,
    title       TEXT        NOT NULL,
    uri         TEXT        NOT NULL,
    author      TEXT,
    duration_ms BIGINT      NOT NULL DEFAULT 0,
    played_at   TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS music_plays_user_idx ON statistics.music_plays (user_id, played_at DESC);
CREATE INDEX IF NOT EXISTS music_plays_user_uri_idx ON statistics.music_plays (user_id, uri);
CREATE TABLE IF NOT EXISTS voicemaster.configuration (
    guild_id BIGINT PRIMARY KEY,
    category_id BIGINT,
    interface_id BIGINT,
    interface_template TEXT,
    channel_id BIGINT,
    role_id BIGINT,
    region TEXT,
    bitrate INTEGER
);
CREATE TABLE IF NOT EXISTS voicemaster.channels (
    guild_id BIGINT,
    channel_id BIGINT PRIMARY KEY,
    owner_id BIGINT NOT NULL
);
CREATE TABLE IF NOT EXISTS public.tts_settings (
    guild_id   BIGINT  PRIMARY KEY,
    channel_id BIGINT,
    voice_id   TEXT,
    rate       INTEGER NOT NULL DEFAULT 100,
    autojoin   BOOLEAN NOT NULL DEFAULT FALSE
);
CREATE TABLE IF NOT EXISTS public.music_panels (
    guild_id   BIGINT PRIMARY KEY,
    channel_id BIGINT NOT NULL,
    message_id BIGINT NOT NULL,
    level      TEXT NOT NULL DEFAULT 'advanced',
    created_by BIGINT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
ALTER TABLE voicemaster.channels
    ADD COLUMN IF NOT EXISTS owner_left_at     TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS claim_grace_until TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS claimed_by        BIGINT,
    ADD COLUMN IF NOT EXISTS waiting_room_id   BIGINT;
CREATE SEQUENCE IF NOT EXISTS voicemaster.generators_id_seq AS integer START WITH 1 INCREMENT BY 1 CACHE 1;
CREATE TABLE IF NOT EXISTS voicemaster.generators (
    id            INTEGER NOT NULL DEFAULT nextval('voicemaster.generators_id_seq'::regclass),
    guild_id      BIGINT NOT NULL,
    channel_id    BIGINT NOT NULL,
    variant       TEXT NOT NULL DEFAULT 'custom',
    user_limit    INTEGER NOT NULL DEFAULT 0,
    category_id   BIGINT,
    name_template TEXT,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT generators_pkey PRIMARY KEY (id),
    CONSTRAINT generators_channel_id_key UNIQUE (channel_id)
);
ALTER SEQUENCE voicemaster.generators_id_seq OWNED BY voicemaster.generators.id;
CREATE INDEX IF NOT EXISTS generators_guild_idx ON voicemaster.generators USING btree (guild_id);
CREATE TABLE IF NOT EXISTS voicemaster.interface_tokens (
    token TEXT PRIMARY KEY,
    guild_id BIGINT NOT NULL,
    template_name TEXT NOT NULL,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    expires_at TIMESTAMPTZ NOT NULL
);
CREATE TABLE IF NOT EXISTS voicemaster.interface_templates (
    guild_id BIGINT NOT NULL,
    name TEXT NOT NULL,
    layout JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    PRIMARY KEY (guild_id, name)
);
CREATE SEQUENCE IF NOT EXISTS public.playlist_tracks_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;
CREATE SEQUENCE IF NOT EXISTS public.user_liked_songs_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;
CREATE SEQUENCE IF NOT EXISTS public.user_playlists_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

-- from slug 2026_05_04_tts.sql
CREATE TABLE IF NOT EXISTS public.tts_settings (
    guild_id   BIGINT  PRIMARY KEY,
    channel_id BIGINT,
    voice_id   TEXT,
    rate       INTEGER NOT NULL DEFAULT 100,
    autojoin   BOOLEAN NOT NULL DEFAULT FALSE
);

-- from slug 2026_05_16_voicemaster_extras.sql
ALTER TABLE voicemaster.configuration
    ADD COLUMN IF NOT EXISTS name_template TEXT,
    ADD COLUMN IF NOT EXISTS interface_embed TEXT;

-- from slug 2026_05_31_voicemaster_features.sql
ALTER TABLE voicemaster.channels
    ADD COLUMN IF NOT EXISTS owner_left_at TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS claim_grace_until TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS claimed_by BIGINT,
    ADD COLUMN IF NOT EXISTS waiting_room_id BIGINT;
CREATE TABLE IF NOT EXISTS voicemaster.generators (
    id SERIAL PRIMARY KEY,
    guild_id BIGINT NOT NULL,
    channel_id BIGINT NOT NULL UNIQUE,
    variant TEXT NOT NULL DEFAULT 'custom',
    user_limit INTEGER NOT NULL DEFAULT 0,
    category_id BIGINT,
    name_template TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS generators_guild_idx ON voicemaster.generators (guild_id);
CREATE TABLE IF NOT EXISTS voicemaster.invite_prefs (
    user_id BIGINT PRIMARY KEY,
    block_all BOOLEAN NOT NULL DEFAULT FALSE
);
CREATE TABLE IF NOT EXISTS voicemaster.invite_blocks (
    user_id BIGINT NOT NULL,
    blocked_id BIGINT NOT NULL,
    PRIMARY KEY (user_id, blocked_id)
);

-- from slug 2026_06_04_music_panels.sql
CREATE TABLE IF NOT EXISTS public.music_panels (
    guild_id   BIGINT PRIMARY KEY,
    channel_id BIGINT NOT NULL,
    message_id BIGINT NOT NULL,
    level      TEXT NOT NULL DEFAULT 'advanced',
    created_by BIGINT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- from slug 2026_06_06_voicemaster_generations.sql
ALTER TABLE voicemaster.channels
    ADD COLUMN IF NOT EXISTS owner_left_at timestamptz,
    ADD COLUMN IF NOT EXISTS claim_grace_until timestamptz,
    ADD COLUMN IF NOT EXISTS claimed_by bigint,
    ADD COLUMN IF NOT EXISTS waiting_room_id bigint;
CREATE SEQUENCE IF NOT EXISTS voicemaster.generators_id_seq AS integer START WITH 1 INCREMENT BY 1 CACHE 1;
CREATE TABLE IF NOT EXISTS voicemaster.generators (
    id integer NOT NULL DEFAULT nextval('voicemaster.generators_id_seq'::regclass),
    guild_id bigint NOT NULL,
    channel_id bigint NOT NULL,
    variant text NOT NULL DEFAULT 'custom',
    user_limit integer NOT NULL DEFAULT 0,
    category_id bigint,
    name_template text,
    created_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT generators_pkey PRIMARY KEY (id),
    CONSTRAINT generators_channel_id_key UNIQUE (channel_id)
);
ALTER SEQUENCE voicemaster.generators_id_seq OWNED BY voicemaster.generators.id;
CREATE INDEX IF NOT EXISTS generators_guild_idx ON voicemaster.generators USING btree (guild_id);

-- from slug 2026_07_12_user_embeds_music_plays.sql
CREATE TABLE IF NOT EXISTS statistics.music_plays (
    id          BIGSERIAL   PRIMARY KEY,
    user_id     BIGINT      NOT NULL,
    guild_id    BIGINT,
    title       TEXT        NOT NULL,
    uri         TEXT        NOT NULL,
    author      TEXT,
    duration_ms BIGINT      NOT NULL DEFAULT 0,
    played_at   TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS music_plays_user_idx ON statistics.music_plays (user_id, played_at DESC);
CREATE INDEX IF NOT EXISTS music_plays_user_uri_idx ON statistics.music_plays (user_id, uri);

-- from slug 2026_08_04_voicemaster_interface.sql
CREATE TABLE IF NOT EXISTS voicemaster.interface_tokens (
    token TEXT PRIMARY KEY,
    guild_id BIGINT NOT NULL,
    template_name TEXT NOT NULL,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    expires_at TIMESTAMPTZ NOT NULL
);
CREATE TABLE IF NOT EXISTS voicemaster.interface_templates (
    guild_id BIGINT NOT NULL,
    name TEXT NOT NULL,
    layout JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    PRIMARY KEY (guild_id, name)
);
ALTER TABLE voicemaster.configuration ADD COLUMN IF NOT EXISTS interface_template TEXT;

-- from slug 2026_08_08_voicemaster_channel_logs.sql
CREATE TABLE IF NOT EXISTS voicemaster.channel_logs (
    id BIGSERIAL PRIMARY KEY,
    guild_id BIGINT NOT NULL,
    channel_id BIGINT NOT NULL,
    user_id BIGINT NOT NULL,
    action TEXT NOT NULL,
    detail TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_vm_channel_logs_channel
    ON voicemaster.channel_logs (channel_id, created_at DESC);
