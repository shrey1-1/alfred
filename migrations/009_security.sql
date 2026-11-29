-- Tables for the slug-derived security features (cogs/security).
-- Generated from slug's baseline schema plus every later slug migration that
-- touches these tables, in order (MIT, Copyright (c) 2026 slug). Statements are
-- made idempotent because slug's history re-declares objects its baseline has.

CREATE SCHEMA IF NOT EXISTS antinuke;
CREATE SCHEMA IF NOT EXISTS antiraid;
CREATE SCHEMA IF NOT EXISTS mod;


-- from slug baseline.sql
CREATE TABLE IF NOT EXISTS mod.tempquarantine (
    guild_id     BIGINT NOT NULL,
    user_id      BIGINT NOT NULL,
    moderator_id BIGINT NOT NULL,
    reason       TEXT NOT NULL DEFAULT 'No reason provided',
    expires_at   TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (guild_id, user_id)
);
CREATE INDEX IF NOT EXISTS idx_tempquarantine_expires ON mod.tempquarantine (expires_at);
CREATE TABLE IF NOT EXISTS antinuke.config (
    guild_id         BIGINT PRIMARY KEY,
    enabled          BOOLEAN NOT NULL DEFAULT FALSE,
    owner_id         BIGINT,
    punishment       TEXT NOT NULL DEFAULT 'ban',
    duration         INT NOT NULL DEFAULT 5,
    log_channel      BIGINT,
    rolelock_enabled BOOLEAN NOT NULL DEFAULT TRUE,
    created_at       TIMESTAMPTZ DEFAULT NOW()
);
CREATE TABLE IF NOT EXISTS antinuke.admins (
    guild_id BIGINT NOT NULL,
    user_id  BIGINT NOT NULL,
    PRIMARY KEY (guild_id, user_id)
);
CREATE INDEX IF NOT EXISTS idx_antinuke_admins_guild ON antinuke.admins (guild_id);
CREATE TABLE IF NOT EXISTS antinuke.staff_roles (
    guild_id BIGINT NOT NULL,
    role_id  BIGINT NOT NULL,
    PRIMARY KEY (guild_id, role_id)
);
CREATE INDEX IF NOT EXISTS idx_antinuke_staff_guild ON antinuke.staff_roles (guild_id);
CREATE TABLE IF NOT EXISTS antinuke.whitelist (
    guild_id  BIGINT NOT NULL,
    target_id BIGINT NOT NULL,
    type      TEXT NOT NULL DEFAULT 'user',
    PRIMARY KEY (guild_id, target_id)
);
CREATE INDEX IF NOT EXISTS idx_antinuke_wl_guild ON antinuke.whitelist (guild_id);
CREATE TABLE IF NOT EXISTS antinuke.modules (
    guild_id   BIGINT NOT NULL,
    module     TEXT NOT NULL,
    enabled    BOOLEAN NOT NULL DEFAULT FALSE,
    threshold  INT NOT NULL DEFAULT 3,
    punishment TEXT,
    PRIMARY KEY (guild_id, module)
);
CREATE INDEX IF NOT EXISTS idx_antinuke_modules_guild ON antinuke.modules (guild_id);
CREATE TABLE IF NOT EXISTS antinuke.role_locks (
    guild_id BIGINT NOT NULL,
    role_id  BIGINT NOT NULL,
    PRIMARY KEY (guild_id, role_id)
);
CREATE INDEX IF NOT EXISTS idx_antinuke_rolocks_guild ON antinuke.role_locks (guild_id);
CREATE TABLE IF NOT EXISTS antinuke.punished (
    guild_id    BIGINT NOT NULL,
    user_id     BIGINT NOT NULL,
    roles       BIGINT[] NOT NULL DEFAULT '{}',
    punished_at TIMESTAMPTZ DEFAULT NOW(),
    PRIMARY KEY (guild_id, user_id)
);
CREATE TABLE IF NOT EXISTS antiraid.config (
    guild_id BIGINT  PRIMARY KEY,
    enabled  BOOLEAN NOT NULL DEFAULT FALSE
);
CREATE TABLE IF NOT EXISTS antiraid.modules (
    guild_id   BIGINT  NOT NULL,
    module     TEXT    NOT NULL,
    enabled    BOOLEAN NOT NULL DEFAULT FALSE,
    threshold  INT     NOT NULL DEFAULT 5,
    action     TEXT    NOT NULL DEFAULT 'kick',
    lock_guild BOOLEAN NOT NULL DEFAULT FALSE,
    punish     BOOLEAN NOT NULL DEFAULT TRUE,
    PRIMARY KEY (guild_id, module)
);
CREATE TABLE IF NOT EXISTS public.filter_config (
    guild_id        BIGINT  NOT NULL,
    module          TEXT    NOT NULL,
    enabled         BOOLEAN NOT NULL DEFAULT FALSE,
    log_channel     BIGINT,
    threshold       INTEGER NOT NULL DEFAULT 5,
    window_seconds  INTEGER NOT NULL DEFAULT 5,
    punishment      TEXT    NOT NULL DEFAULT 'delete',
    punish_duration INTEGER,
    PRIMARY KEY (guild_id, module)
);
CREATE TABLE IF NOT EXISTS public.filter_exempt (
    guild_id BIGINT NOT NULL,
    module   TEXT   NOT NULL,
    role_id  BIGINT NOT NULL,
    PRIMARY KEY (guild_id, module, role_id)
);
CREATE TABLE IF NOT EXISTS public.filter_words (
    id       SERIAL  PRIMARY KEY,
    guild_id BIGINT  NOT NULL,
    word     TEXT    NOT NULL,
    is_regex BOOLEAN NOT NULL DEFAULT FALSE,
    UNIQUE   (guild_id, word)
);
CREATE TABLE IF NOT EXISTS public.filter_link_whitelist (
    guild_id BIGINT NOT NULL,
    url      TEXT   NOT NULL,
    PRIMARY KEY (guild_id, url)
);
CREATE TABLE IF NOT EXISTS public.filter_snipe (
    guild_id BIGINT  NOT NULL,
    type     TEXT    NOT NULL,
    enabled  BOOLEAN NOT NULL DEFAULT TRUE,
    PRIMARY KEY (guild_id, type)
);
ALTER TABLE public.filter_snipe ADD COLUMN IF NOT EXISTS enabled BOOLEAN NOT NULL DEFAULT TRUE;
ALTER TABLE public.filter_snipe ALTER COLUMN type DROP DEFAULT;
ALTER TABLE public.filter_snipe DROP CONSTRAINT IF EXISTS filter_snipe_pkey;
ALTER TABLE public.filter_snipe ADD PRIMARY KEY (guild_id, type);
CREATE TABLE IF NOT EXISTS antinuke.guardian_master (
    guild_id                  BIGINT      PRIMARY KEY,
    password_hash             TEXT        NOT NULL,
    set_by_user_id            BIGINT      NOT NULL,
    set_at                    TIMESTAMPTZ DEFAULT NOW(),
    enabled                   BOOLEAN     DEFAULT TRUE,
    triggers                  TEXT[]      DEFAULT ARRAY[
        'role_admin_grant',
        'role_dangerous_perm_grant',
        'member_admin_role_grant',
        'locked_role_grant'
    ],
    challenge_window_seconds  INT         DEFAULT 60,
    max_failed_attempts       INT         DEFAULT 3,
    temp_disabled_until       TIMESTAMPTZ
);
CREATE TABLE IF NOT EXISTS antinuke.guardian_user (
    guild_id                 BIGINT       NOT NULL,
    user_id                  BIGINT       NOT NULL,
    password_hash            TEXT,
    totp_ciphertext          BYTEA,
    totp_nonce               BYTEA,
    totp_verified            BOOLEAN      DEFAULT FALSE,
    pending_totp_ciphertext  BYTEA,
    pending_totp_nonce       BYTEA,
    pending_totp_expires_at  TIMESTAMPTZ,
    recovery_codes_hashed    TEXT[]       DEFAULT ARRAY[]::TEXT[],
    enrolled_at              TIMESTAMPTZ  DEFAULT NOW(),
    last_confirm_at          TIMESTAMPTZ,
    PRIMARY KEY (guild_id, user_id)
);
CREATE TABLE IF NOT EXISTS antinuke.guardian_locked_role (
    guild_id   BIGINT      NOT NULL,
    role_id    BIGINT      NOT NULL,
    locked_by  BIGINT      NOT NULL,
    locked_at  TIMESTAMPTZ DEFAULT NOW(),
    PRIMARY KEY (guild_id, role_id)
);
CREATE TABLE IF NOT EXISTS antinuke.guardian_trusted (
    guild_id   BIGINT      NOT NULL,
    user_id    BIGINT      NOT NULL,
    added_by   BIGINT      NOT NULL,
    added_at   TIMESTAMPTZ DEFAULT NOW(),
    PRIMARY KEY (guild_id, user_id)
);
CREATE TABLE IF NOT EXISTS antinuke.guardian_pending (
    challenge_id     TEXT        PRIMARY KEY,
    guild_id         BIGINT      NOT NULL,
    actor_id         BIGINT      NOT NULL,
    action_type      TEXT        NOT NULL,
    target_id        BIGINT,
    revert_state     JSONB       NOT NULL,
    expires_at       TIMESTAMPTZ NOT NULL,
    resolved         BOOLEAN     DEFAULT FALSE,
    resolution       TEXT,
    failed_attempts  INT         DEFAULT 0,
    created_at       TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_guardian_pending_active
    ON antinuke.guardian_pending (guild_id, expires_at) WHERE NOT resolved;
CREATE INDEX IF NOT EXISTS idx_guardian_pending_actor_active
    ON antinuke.guardian_pending (guild_id, actor_id) WHERE NOT resolved;
CREATE TABLE IF NOT EXISTS antinuke.guardian_audit (
    id              BIGSERIAL   PRIMARY KEY,
    guild_id        BIGINT      NOT NULL,
    actor_id        BIGINT,
    challenge_id    TEXT,
    event           TEXT        NOT NULL,
    detail          JSONB,
    at              TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_guardian_audit_guild
    ON antinuke.guardian_audit (guild_id, at DESC);
ALTER TABLE antinuke.guardian_master
    ADD COLUMN IF NOT EXISTS require_enroll_approval BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE antinuke.guardian_user
    ADD COLUMN IF NOT EXISTS approved BOOLEAN NOT NULL DEFAULT TRUE,
    ADD COLUMN IF NOT EXISTS approved_at TIMESTAMP WITH TIME ZONE,
    ADD COLUMN IF NOT EXISTS approved_by BIGINT;
CREATE INDEX IF NOT EXISTS idx_guardian_user_pending
    ON antinuke.guardian_user (guild_id)
 WHERE approved = FALSE;
CREATE TABLE IF NOT EXISTS antinuke.module_whitelist (
    guild_id    BIGINT NOT NULL,
    target_id   BIGINT NOT NULL,
    module      TEXT   NOT NULL,
    type        TEXT   NOT NULL DEFAULT 'user',
    PRIMARY KEY (guild_id, target_id, module)
);
CREATE INDEX IF NOT EXISTS idx_antinuke_module_wl_guild
    ON antinuke.module_whitelist (guild_id, module);
CREATE TABLE IF NOT EXISTS public.verification_config (
    guild_id           BIGINT PRIMARY KEY,
    enabled            BOOLEAN NOT NULL DEFAULT FALSE,
    mode               TEXT    NOT NULL DEFAULT 'button',
    member_role_id     BIGINT,
    quarantine_role_id BIGINT,
    log_channel_id     BIGINT
);
CREATE TABLE IF NOT EXISTS public.quarantine_config (
    guild_id BIGINT PRIMARY KEY,
    role_id  BIGINT NOT NULL
);
CREATE TABLE IF NOT EXISTS public.quarantined_members (
    guild_id       BIGINT      NOT NULL,
    user_id        BIGINT      NOT NULL,
    moderator_id   BIGINT,
    reason         TEXT,
    quarantined_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    saved_roles    BIGINT[]    NOT NULL DEFAULT '{}',
    PRIMARY KEY (guild_id, user_id)
);
CREATE TABLE IF NOT EXISTS antiraid.join_filters (
    guild_id BIGINT NOT NULL,
    type     TEXT   NOT NULL,
    enabled  BOOLEAN NOT NULL DEFAULT FALSE,
    action   TEXT    NOT NULL DEFAULT 'kick',
    patterns JSONB   NOT NULL DEFAULT '[]',
    PRIMARY KEY (guild_id, type)
);
CREATE TABLE IF NOT EXISTS antinuke.panic_config (
    guild_id               BIGINT  PRIMARY KEY,
    enabled                BOOLEAN NOT NULL DEFAULT FALSE,
    announcement_channel_id BIGINT,
    auto_trigger           BOOLEAN NOT NULL DEFAULT TRUE
);
CREATE TABLE IF NOT EXISTS public.filter_heat_config (
    guild_id    BIGINT  PRIMARY KEY,
    enabled     BOOLEAN NOT NULL DEFAULT FALSE,
    max_heat    INTEGER NOT NULL DEFAULT 100,
    decay_rate  INTEGER NOT NULL DEFAULT 10,
    strikes_cap INTEGER NOT NULL DEFAULT 3
);
CREATE TABLE IF NOT EXISTS public.honeypot_config (
    guild_id BIGINT PRIMARY KEY,
    channel_id BIGINT,
    message_id BIGINT,
    action_type VARCHAR(10) DEFAULT 'mute',
    role_id BIGINT,
    caught_count INT DEFAULT 0
);

-- from slug 002_add_temp_actions.sql
CREATE TABLE IF NOT EXISTS mod.tempquarantine (
    guild_id BIGINT NOT NULL,
    user_id BIGINT NOT NULL,
    moderator_id BIGINT NOT NULL,
    reason TEXT NOT NULL,
    expires_at TIMESTAMP WITH TIME ZONE NOT NULL,
    PRIMARY KEY (guild_id, user_id)
);

-- from slug 2026_05_05_filter_window.sql
ALTER TABLE public.filter_config
    ADD COLUMN IF NOT EXISTS window_seconds INTEGER NOT NULL DEFAULT 5;

-- from slug 2026_05_09_guardian.sql
CREATE TABLE IF NOT EXISTS antinuke.guardian_master (
    guild_id                  BIGINT      PRIMARY KEY,
    password_hash             TEXT        NOT NULL,
    set_by_user_id            BIGINT      NOT NULL,
    set_at                    TIMESTAMPTZ DEFAULT NOW(),
    enabled                   BOOLEAN     DEFAULT TRUE,
    triggers                  TEXT[]      DEFAULT ARRAY[
        'role_admin_grant',
        'role_dangerous_perm_grant',
        'member_admin_role_grant',
        'locked_role_grant'
    ],
    challenge_window_seconds  INT         DEFAULT 60,
    max_failed_attempts       INT         DEFAULT 3,
    temp_disabled_until       TIMESTAMPTZ
);
CREATE TABLE IF NOT EXISTS antinuke.guardian_user (
    guild_id                 BIGINT       NOT NULL,
    user_id                  BIGINT       NOT NULL,
    password_hash            TEXT,
    totp_ciphertext          BYTEA,
    totp_nonce               BYTEA,
    totp_verified            BOOLEAN      DEFAULT FALSE,
    pending_totp_ciphertext  BYTEA,
    pending_totp_nonce       BYTEA,
    pending_totp_expires_at  TIMESTAMPTZ,
    recovery_codes_hashed    TEXT[]       DEFAULT ARRAY[]::TEXT[],
    enrolled_at              TIMESTAMPTZ  DEFAULT NOW(),
    last_confirm_at          TIMESTAMPTZ,
    PRIMARY KEY (guild_id, user_id)
);
CREATE TABLE IF NOT EXISTS antinuke.guardian_locked_role (
    guild_id   BIGINT      NOT NULL,
    role_id    BIGINT      NOT NULL,
    locked_by  BIGINT      NOT NULL,
    locked_at  TIMESTAMPTZ DEFAULT NOW(),
    PRIMARY KEY (guild_id, role_id)
);
CREATE TABLE IF NOT EXISTS antinuke.guardian_trusted (
    guild_id   BIGINT      NOT NULL,
    user_id    BIGINT      NOT NULL,
    added_by   BIGINT      NOT NULL,
    added_at   TIMESTAMPTZ DEFAULT NOW(),
    PRIMARY KEY (guild_id, user_id)
);
CREATE TABLE IF NOT EXISTS antinuke.guardian_pending (
    challenge_id     TEXT        PRIMARY KEY,
    guild_id         BIGINT      NOT NULL,
    actor_id         BIGINT      NOT NULL,
    action_type      TEXT        NOT NULL,
    target_id        BIGINT,
    revert_state     JSONB       NOT NULL,
    expires_at       TIMESTAMPTZ NOT NULL,
    resolved         BOOLEAN     DEFAULT FALSE,
    resolution       TEXT,
    failed_attempts  INT         DEFAULT 0,
    created_at       TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_guardian_pending_active
    ON antinuke.guardian_pending (guild_id, expires_at) WHERE NOT resolved;
CREATE INDEX IF NOT EXISTS idx_guardian_pending_actor_active
    ON antinuke.guardian_pending (guild_id, actor_id) WHERE NOT resolved;
CREATE TABLE IF NOT EXISTS antinuke.guardian_audit (
    id              BIGSERIAL   PRIMARY KEY,
    guild_id        BIGINT      NOT NULL,
    actor_id        BIGINT,
    challenge_id    TEXT,
    event           TEXT        NOT NULL,
    detail          JSONB,
    at              TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_guardian_audit_guild
    ON antinuke.guardian_audit (guild_id, at DESC);

-- from slug 2026_05_09_guardian_approval.sql
ALTER TABLE antinuke.guardian_master
    ADD COLUMN IF NOT EXISTS require_enroll_approval BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE antinuke.guardian_user
    ADD COLUMN IF NOT EXISTS approved BOOLEAN NOT NULL DEFAULT TRUE,
    ADD COLUMN IF NOT EXISTS approved_at TIMESTAMP WITH TIME ZONE,
    ADD COLUMN IF NOT EXISTS approved_by BIGINT;
CREATE INDEX IF NOT EXISTS idx_guardian_user_pending
    ON antinuke.guardian_user (guild_id)
 WHERE approved = FALSE;

-- from slug 2026_05_28_antinuke_module_wl.sql
CREATE TABLE IF NOT EXISTS antinuke.module_whitelist (
    guild_id    BIGINT NOT NULL,
    target_id   BIGINT NOT NULL,
    module      TEXT   NOT NULL,
    type        TEXT   NOT NULL DEFAULT 'user',
    PRIMARY KEY (guild_id, target_id, module)
);
CREATE INDEX IF NOT EXISTS idx_antinuke_module_wl_guild
    ON antinuke.module_whitelist (guild_id, module);

-- from slug 2026_06_22_antinuke_panic_config.sql
CREATE TABLE IF NOT EXISTS antinuke.panic_config (
    guild_id               BIGINT  PRIMARY KEY,
    enabled                BOOLEAN NOT NULL DEFAULT FALSE,
    announcement_channel_id BIGINT,
    auto_trigger           BOOLEAN NOT NULL DEFAULT TRUE
);

-- from slug 2026_07_17_honeypot.sql
CREATE TABLE IF NOT EXISTS public.honeypot_config (
    guild_id BIGINT PRIMARY KEY,
    channel_id BIGINT,
    message_id BIGINT,
    action_type VARCHAR(10) DEFAULT 'mute',
    role_id BIGINT,
    caught_count INT DEFAULT 0
);

-- from slug 2026_07_25_warn_expiry_automod_punish.sql
ALTER TABLE public.filter_config
    ADD COLUMN IF NOT EXISTS punishment      TEXT    NOT NULL DEFAULT 'delete',
    ADD COLUMN IF NOT EXISTS punish_duration INTEGER;

-- from slug 2026_08_11_role_snapshots.sql
CREATE TABLE IF NOT EXISTS antinuke.role_snapshots (
    guild_id BIGINT PRIMARY KEY,
    enabled BOOLEAN NOT NULL DEFAULT FALSE,
    positions JSONB NOT NULL DEFAULT '{}'::jsonb,
    log_channel_id BIGINT,
    saved_by BIGINT,
    saved_at TIMESTAMPTZ,
    toggled_by BIGINT,
    toggled_at TIMESTAMPTZ
);
