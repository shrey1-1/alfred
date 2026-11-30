-- Tables for leveling and stats (cogs/setup/modules/level, cogs/stats).
-- Generated from slug's baseline schema plus every later slug migration that
-- touches these tables, in order (MIT, Copyright (c) 2026 slug). Statements are
-- made idempotent because slug's history re-declares objects its baseline has.

CREATE SCHEMA IF NOT EXISTS level;
CREATE SCHEMA IF NOT EXISTS statistics;


-- from slug baseline.sql
CREATE TABLE IF NOT EXISTS public.channels (
    channel_id BIGINT PRIMARY KEY,
    guild_id BIGINT NOT NULL,
    name TEXT NOT NULL,
    updated_at TIMESTAMPTZ DEFAULT NOW()
);
CREATE TABLE IF NOT EXISTS public.members (
    user_id BIGINT PRIMARY KEY,
    global_name TEXT,
    updated_at TIMESTAMPTZ DEFAULT NOW()
);
CREATE TABLE IF NOT EXISTS statistics.daily (
    guild_id BIGINT NOT NULL,
    date DATE NOT NULL,
    messages_sent BIGINT NOT NULL DEFAULT 0,
    voice_seconds BIGINT NOT NULL DEFAULT 0,
    reactions_sent BIGINT NOT NULL DEFAULT 0,
    PRIMARY KEY (guild_id, date)
);
CREATE TABLE IF NOT EXISTS statistics.daily_channels (
    guild_id BIGINT NOT NULL,
    channel_id BIGINT NOT NULL,
    date DATE NOT NULL,
    messages_sent BIGINT NOT NULL DEFAULT 0,
    reactions_sent BIGINT NOT NULL DEFAULT 0,
    PRIMARY KEY (guild_id, channel_id, date)
);
CREATE TABLE IF NOT EXISTS statistics.member_activity (
    guild_id BIGINT NOT NULL,
    user_id BIGINT NOT NULL,
    date DATE NOT NULL,
    messages_sent BIGINT NOT NULL DEFAULT 0,
    voice_seconds BIGINT NOT NULL DEFAULT 0,
    last_active TIMESTAMPTZ,
    PRIMARY KEY (guild_id, user_id, date)
);
CREATE TABLE IF NOT EXISTS statistics.voice_sessions (
    id BIGSERIAL PRIMARY KEY,
    guild_id BIGINT NOT NULL,
    channel_id BIGINT NOT NULL,
    user_id BIGINT NOT NULL,
    join_time TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    leave_time TIMESTAMPTZ,
    duration_seconds INTEGER,
    last_flushed_at TIMESTAMPTZ DEFAULT NOW()
);
CREATE TABLE IF NOT EXISTS statistics.joins (
    guild_id BIGINT NOT NULL,
    user_id BIGINT NOT NULL,
    date DATE NOT NULL,
    PRIMARY KEY (guild_id, user_id, date)
);
CREATE TABLE IF NOT EXISTS statistics.daily_joins (
    guild_id BIGINT NOT NULL,
    date DATE NOT NULL,
    joins INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (guild_id, date)
);
CREATE TABLE IF NOT EXISTS level.config (
    guild_id                BIGINT PRIMARY KEY,
    status                  BOOLEAN         NOT NULL DEFAULT FALSE,
    notification_channel_id BIGINT,
    cooldown                INTEGER         NOT NULL DEFAULT 60,
    xp_min                  INTEGER         NOT NULL DEFAULT 15,
    xp_max                  INTEGER         NOT NULL DEFAULT 25,
    xp_multiplier           NUMERIC(5, 2)   NOT NULL DEFAULT 1.0,
    formula_multiplier      NUMERIC(5, 2)   NOT NULL DEFAULT 1.0,
    booster_multiplier      NUMERIC(5, 2)   NOT NULL DEFAULT 1.0,
    stack_roles             BOOLEAN         NOT NULL DEFAULT FALSE,
    ignore_commands         BOOLEAN         NOT NULL DEFAULT FALSE,
    top_role_id             BIGINT,
    top_role_enabled        BOOLEAN         NOT NULL DEFAULT FALSE,
    embed_code              TEXT,
    rank_card_template_id   BIGINT,
    updated_at              TIMESTAMPTZ     NOT NULL DEFAULT NOW()
);
CREATE TABLE IF NOT EXISTS level.member (
    guild_id   BIGINT  NOT NULL,
    user_id    BIGINT  NOT NULL,
    xp         INTEGER NOT NULL DEFAULT 0,
    level      INTEGER NOT NULL DEFAULT 0,
    total_xp   INTEGER NOT NULL DEFAULT 0,
    voice_xp   INTEGER NOT NULL DEFAULT 0,
    voice_level INTEGER NOT NULL DEFAULT 0,
    voice_total_xp INTEGER NOT NULL DEFAULT 0,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (guild_id, user_id)
);
CREATE TABLE IF NOT EXISTS level.role (
    guild_id   BIGINT  NOT NULL,
    role_id    BIGINT  NOT NULL,
    level      INTEGER NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (guild_id, role_id)
);
CREATE TABLE IF NOT EXISTS level.voice_role (
    guild_id   BIGINT  NOT NULL,
    role_id    BIGINT  NOT NULL,
    level      INTEGER NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (guild_id, role_id)
);
CREATE TABLE IF NOT EXISTS level.role_multiplier (
    guild_id   BIGINT        NOT NULL,
    role_id    BIGINT        NOT NULL,
    multiplier NUMERIC(5, 2) NOT NULL DEFAULT 1.0,
    PRIMARY KEY (guild_id, role_id)
);
CREATE TABLE IF NOT EXISTS level.ignore (
    guild_id    BIGINT NOT NULL,
    target_id   BIGINT NOT NULL,
    target_type TEXT   NOT NULL CHECK (target_type IN ('channel', 'role', 'user')),
    PRIMARY KEY (guild_id, target_id)
);
CREATE TABLE IF NOT EXISTS statistics.ignored_roles (
    guild_id bigint NOT NULL,
    role_id bigint NOT NULL,
    PRIMARY KEY (guild_id, role_id)
);
CREATE TABLE IF NOT EXISTS statistics.ignored_users (
    guild_id bigint NOT NULL,
    user_id bigint NOT NULL,
    PRIMARY KEY (guild_id, user_id)
);
CREATE TABLE IF NOT EXISTS statistics.member_channel_activity (
    guild_id bigint NOT NULL,
    channel_id bigint NOT NULL,
    user_id bigint NOT NULL,
    date date NOT NULL,
    messages_sent integer DEFAULT 0 NOT NULL
);
CREATE TABLE IF NOT EXISTS statistics.status_snapshots (
    guild_id bigint NOT NULL,
    snapshot_time timestamp with time zone DEFAULT now() NOT NULL,
    online_count integer DEFAULT 0 NOT NULL,
    dnd_count integer DEFAULT 0 NOT NULL,
    idle_count integer DEFAULT 0 NOT NULL,
    offline_count integer DEFAULT 0 NOT NULL
);
CREATE TABLE IF NOT EXISTS statistics.streak_configs (
    guild_id BIGINT PRIMARY KEY,
    enabled BOOLEAN NOT NULL DEFAULT FALSE,
    daily_threshold INTEGER NOT NULL DEFAULT 1
        CHECK (daily_threshold BETWEEN 1 AND 100),
    unlock_requirement INTEGER NOT NULL DEFAULT 0
        CHECK (unlock_requirement BETWEEN 0 AND 10000),
    announcement_channel_id BIGINT,
    message_mode TEXT NOT NULL DEFAULT 'current'
        CHECK (message_mode IN ('current', 'dm', 'channel', 'none')),
    CHECK (
        unlock_requirement = 0
        OR unlock_requirement > daily_threshold
    )
);
CREATE TABLE IF NOT EXISTS statistics.streak_members (
    guild_id BIGINT NOT NULL,
    user_id BIGINT NOT NULL,
    current_streak INTEGER NOT NULL DEFAULT 0,
    longest_streak INTEGER NOT NULL DEFAULT 0,
    total_messages INTEGER NOT NULL DEFAULT 0,
    daily_messages INTEGER NOT NULL DEFAULT 0,
    daily_date DATE NOT NULL DEFAULT CURRENT_DATE,
    last_qualified DATE,
    restores INTEGER NOT NULL DEFAULT 0,
    last_claim_month DATE,
    unlocked BOOLEAN NOT NULL DEFAULT FALSE,
    PRIMARY KEY (guild_id, user_id)
);
CREATE TABLE IF NOT EXISTS statistics.streak_rewards (
    guild_id BIGINT NOT NULL,
    days INTEGER NOT NULL CHECK (days > 0),
    role_id BIGINT NOT NULL,
    PRIMARY KEY (guild_id, days)
);
CREATE INDEX IF NOT EXISTS idx_streak_members_leaderboard
    ON statistics.streak_members (
        guild_id,
        current_streak DESC
    );
CREATE TABLE IF NOT EXISTS level.voice_config (
    guild_id                BIGINT PRIMARY KEY,
    enabled                 BOOLEAN         NOT NULL DEFAULT FALSE,
    interval_seconds        INTEGER         NOT NULL DEFAULT 60
        CHECK (interval_seconds BETWEEN 10 AND 3600),
    xp_per_interval         INTEGER         NOT NULL DEFAULT 5
        CHECK (xp_per_interval BETWEEN 0 AND 1000),
    xp_multiplier           NUMERIC(5, 2)   NOT NULL DEFAULT 1.0
        CHECK (xp_multiplier BETWEEN 0 AND 100),
    bonus_xp                INTEGER         NOT NULL DEFAULT 0
        CHECK (bonus_xp BETWEEN 0 AND 1000),
    min_members             INTEGER         NOT NULL DEFAULT 2
        CHECK (min_members BETWEEN 1 AND 99),
    min_session_seconds     INTEGER         NOT NULL DEFAULT 0
        CHECK (min_session_seconds BETWEEN 0 AND 86400),
    cooldown_seconds        INTEGER         NOT NULL DEFAULT 0
        CHECK (cooldown_seconds BETWEEN 0 AND 86400),
    notification_channel_id BIGINT,
    ignore_muted            BOOLEAN         NOT NULL DEFAULT FALSE,
    ignore_deafened         BOOLEAN         NOT NULL DEFAULT FALSE,
    ignore_self_mute        BOOLEAN         NOT NULL DEFAULT FALSE,
    ignore_self_deaf        BOOLEAN         NOT NULL DEFAULT TRUE,
    ignore_afk_channel      BOOLEAN         NOT NULL DEFAULT TRUE,
    ignore_streaming        BOOLEAN         NOT NULL DEFAULT FALSE,
    require_microphone      BOOLEAN         NOT NULL DEFAULT TRUE,
    require_camera          BOOLEAN         NOT NULL DEFAULT FALSE,
    merge_xp                BOOLEAN         NOT NULL DEFAULT FALSE,
    stack_roles             BOOLEAN         NOT NULL DEFAULT TRUE,
    embed_code              TEXT,
    updated_at              TIMESTAMPTZ     NOT NULL DEFAULT NOW()
);
CREATE TABLE IF NOT EXISTS level.voice_active (
    guild_id      BIGINT      NOT NULL,
    user_id       BIGINT      NOT NULL,
    channel_id    BIGINT,
    joined_at     TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    last_tick_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    last_award_at TIMESTAMPTZ,
    PRIMARY KEY (guild_id, user_id)
);
CREATE INDEX IF NOT EXISTS idx_level_voice_active_tick
    ON level.voice_active (
        guild_id,
        last_tick_at
    );
CREATE TABLE IF NOT EXISTS level.voice_ignore (
    guild_id    BIGINT NOT NULL,
    target_id   BIGINT NOT NULL,
    target_type TEXT   NOT NULL CHECK (target_type IN ('channel', 'category', 'role', 'user')),
    mode        TEXT   NOT NULL DEFAULT 'ignore' CHECK (mode IN ('ignore', 'whitelist')),
    PRIMARY KEY (guild_id, target_id, mode)
);
CREATE TABLE IF NOT EXISTS level.voice_multiplier (
    guild_id    BIGINT        NOT NULL,
    target_id   BIGINT        NOT NULL,
    target_type TEXT          NOT NULL CHECK (target_type IN ('role', 'channel')),
    multiplier  NUMERIC(5, 2) NOT NULL DEFAULT 1.0 CHECK (multiplier BETWEEN 0 AND 100),
    PRIMARY KEY (guild_id, target_id)
);
CREATE TABLE IF NOT EXISTS level.member_card (
    guild_id    BIGINT NOT NULL,
    user_id     BIGINT NOT NULL,
    template_id BIGINT,
    PRIMARY KEY (guild_id, user_id)
);
CREATE TABLE IF NOT EXISTS statistics.daily_leaves (
    guild_id BIGINT NOT NULL,
    date DATE NOT NULL,
    leaves INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (guild_id, date)
);
CREATE TABLE IF NOT EXISTS statistics.hourly (
    guild_id BIGINT NOT NULL,
    date DATE NOT NULL,
    hour SMALLINT NOT NULL,
    messages_sent INTEGER NOT NULL DEFAULT 0,
    voice_seconds INTEGER NOT NULL DEFAULT 0,
    joins INTEGER NOT NULL DEFAULT 0,
    leaves INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (guild_id, date, hour)
);
CREATE TABLE IF NOT EXISTS statistics.hourly_channels (
    guild_id BIGINT NOT NULL,
    channel_id BIGINT NOT NULL,
    date DATE NOT NULL,
    hour SMALLINT NOT NULL,
    messages_sent INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (guild_id, channel_id, date, hour)
);

-- from slug 2026_05_14_statistics_guild_names.sql
CREATE TABLE IF NOT EXISTS statistics.guild_names (
    guild_id   BIGINT PRIMARY KEY,
    name       TEXT NOT NULL,
    icon       TEXT,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- from slug 2026_05_14_stats_optout.sql
CREATE TABLE IF NOT EXISTS statistics.guild_optout (
    guild_id    BIGINT PRIMARY KEY,
    opted_out_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- from slug 2026_05_30_stats_ignored_channels.sql
CREATE TABLE IF NOT EXISTS statistics.ignored_channels (
    guild_id    BIGINT NOT NULL,
    channel_id  BIGINT NOT NULL,
    PRIMARY KEY (guild_id, channel_id)
);

-- from slug 2026_07_20_voice_leveling_and_rank_cards.sql
ALTER TABLE level.voice_config
    ADD COLUMN IF NOT EXISTS min_members             INTEGER      NOT NULL DEFAULT 2,
    ADD COLUMN IF NOT EXISTS xp_multiplier           NUMERIC(5, 2) NOT NULL DEFAULT 1.0,
    ADD COLUMN IF NOT EXISTS bonus_xp                INTEGER      NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS min_session_seconds     INTEGER      NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS cooldown_seconds        INTEGER      NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS notification_channel_id BIGINT,
    ADD COLUMN IF NOT EXISTS ignore_self_mute        BOOLEAN      NOT NULL DEFAULT FALSE,
    ADD COLUMN IF NOT EXISTS ignore_self_deaf        BOOLEAN      NOT NULL DEFAULT TRUE,
    ADD COLUMN IF NOT EXISTS require_microphone      BOOLEAN      NOT NULL DEFAULT TRUE,
    ADD COLUMN IF NOT EXISTS require_camera          BOOLEAN      NOT NULL DEFAULT FALSE;
ALTER TABLE level.voice_active
    ADD COLUMN IF NOT EXISTS joined_at     TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    ADD COLUMN IF NOT EXISTS last_award_at TIMESTAMPTZ;
CREATE TABLE IF NOT EXISTS level.voice_ignore (
    guild_id    BIGINT NOT NULL,
    target_id   BIGINT NOT NULL,
    target_type TEXT   NOT NULL CHECK (target_type IN ('channel', 'category', 'role', 'user')),
    mode        TEXT   NOT NULL DEFAULT 'ignore' CHECK (mode IN ('ignore', 'whitelist')),
    PRIMARY KEY (guild_id, target_id, mode)
);
CREATE TABLE IF NOT EXISTS level.voice_multiplier (
    guild_id    BIGINT        NOT NULL,
    target_id   BIGINT        NOT NULL,
    target_type TEXT          NOT NULL CHECK (target_type IN ('role', 'channel')),
    multiplier  NUMERIC(5, 2) NOT NULL DEFAULT 1.0 CHECK (multiplier BETWEEN 0 AND 100),
    PRIMARY KEY (guild_id, target_id)
);
ALTER TABLE level.config
    ADD COLUMN IF NOT EXISTS rank_card_template_id BIGINT;
CREATE TABLE IF NOT EXISTS level.member_card (
    guild_id    BIGINT NOT NULL,
    user_id     BIGINT NOT NULL,
    template_id BIGINT,
    PRIMARY KEY (guild_id, user_id)
);

-- from slug 2026_07_21_voice_config_missing_columns.sql
ALTER TABLE level.voice_config
    ADD COLUMN IF NOT EXISTS ignore_afk_channel BOOLEAN NOT NULL DEFAULT TRUE,
    ADD COLUMN IF NOT EXISTS ignore_streaming   BOOLEAN NOT NULL DEFAULT FALSE;

-- from slug 2026_07_21_voice_xp_merge.sql
ALTER TABLE level.voice_config
    ADD COLUMN IF NOT EXISTS merge_xp BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE level.member
    ADD COLUMN IF NOT EXISTS voice_xp INTEGER NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS voice_level INTEGER NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS voice_total_xp INTEGER NOT NULL DEFAULT 0;

-- from slug 2026_07_23_stats_ignored_users_roles.sql
CREATE TABLE IF NOT EXISTS statistics.ignored_roles (
    guild_id BIGINT NOT NULL,
    role_id BIGINT NOT NULL,
    PRIMARY KEY (guild_id, role_id)
);
CREATE TABLE IF NOT EXISTS statistics.ignored_users (
    guild_id BIGINT NOT NULL,
    user_id BIGINT NOT NULL,
    PRIMARY KEY (guild_id, user_id)
);

-- from slug 2026_07_24_voice_levelup_embed.sql
ALTER TABLE level.voice_config
    ADD COLUMN IF NOT EXISTS embed_code TEXT;

-- from slug 2026_07_24_voice_reward_roles.sql
CREATE TABLE IF NOT EXISTS level.voice_role (
    guild_id   BIGINT  NOT NULL,
    role_id    BIGINT  NOT NULL,
    level      INTEGER NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (guild_id, role_id)
);
ALTER TABLE level.voice_config
    ADD COLUMN IF NOT EXISTS stack_roles BOOLEAN NOT NULL DEFAULT TRUE;

-- from slug 2026_07_25_voice_flush.sql
ALTER TABLE statistics.voice_sessions
ADD COLUMN IF NOT EXISTS last_flushed_at TIMESTAMPTZ DEFAULT NOW();

-- from slug 2026_08_04_uploader_and_daily_leaves.sql
CREATE TABLE IF NOT EXISTS statistics.daily_leaves (
    guild_id BIGINT NOT NULL,
    date DATE NOT NULL,
    leaves INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (guild_id, date)
);

-- from slug 2026_08_21_stats_breakdown.sql
ALTER TABLE statistics.member_activity
    ADD COLUMN IF NOT EXISTS messages_text          INTEGER NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS messages_sticker        INTEGER NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS messages_gif            INTEGER NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS messages_emoji          INTEGER NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS voice_muted_seconds     INTEGER NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS voice_deafened_seconds  INTEGER NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS voice_afk_seconds       INTEGER NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS voice_locked_seconds    INTEGER NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS voice_unlocked_seconds  INTEGER NOT NULL DEFAULT 0;
ALTER TABLE statistics.voice_sessions
    ADD COLUMN IF NOT EXISTS is_muted    BOOLEAN NOT NULL DEFAULT FALSE,
    ADD COLUMN IF NOT EXISTS is_deafened BOOLEAN NOT NULL DEFAULT FALSE,
    ADD COLUMN IF NOT EXISTS is_afk      BOOLEAN NOT NULL DEFAULT FALSE,
    ADD COLUMN IF NOT EXISTS is_locked   BOOLEAN NOT NULL DEFAULT FALSE;

-- from slug 2026_08_24_level_reward_sticky.sql
ALTER TABLE level.role ADD COLUMN IF NOT EXISTS sticky BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE level.voice_role ADD COLUMN IF NOT EXISTS sticky BOOLEAN NOT NULL DEFAULT FALSE;

-- from slug 2026_08_24_streak_embed_code.sql
ALTER TABLE statistics.streak_configs ADD COLUMN IF NOT EXISTS embed_code TEXT;
ALTER TABLE statistics.streak_configs ADD COLUMN IF NOT EXISTS embed_code TEXT;

-- Added by hand: slug never gave these two tables keys. member_channel_activity is
-- written with ON CONFLICT (guild_id, channel_id, user_id, date), which fails without
-- this key; status_snapshots takes one row per server per snapshot.
DO $$ BEGIN
    ALTER TABLE statistics.member_channel_activity
        ADD PRIMARY KEY (guild_id, channel_id, user_id, date);
EXCEPTION WHEN invalid_table_definition THEN NULL; END $$;
DO $$ BEGIN
    ALTER TABLE statistics.status_snapshots ADD PRIMARY KEY (guild_id, snapshot_time);
EXCEPTION WHEN invalid_table_definition THEN NULL; END $$;
