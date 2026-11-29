-- Tables for the slug-derived server setup features (cogs/setup).
-- Generated from slug's baseline schema plus every later slug migration that
-- touches these tables, in order (MIT, Copyright (c) 2026 slug). Statements are
-- made idempotent because slug's history re-declares objects its baseline has.

CREATE SCHEMA IF NOT EXISTS backups;
CREATE SCHEMA IF NOT EXISTS boosterrole;
CREATE SCHEMA IF NOT EXISTS customcommands;
CREATE SCHEMA IF NOT EXISTS dashboard;
CREATE SCHEMA IF NOT EXISTS level;
CREATE SCHEMA IF NOT EXISTS statistics;
CREATE SCHEMA IF NOT EXISTS tickets;


-- from slug baseline.sql
CREATE TABLE IF NOT EXISTS public.guild_donor (
    guild_id    BIGINT PRIMARY KEY,
    ts          DOUBLE PRECISION,
    status      TEXT,
    created_at  TIMESTAMP WITH TIME ZONE DEFAULT NOW()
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
CREATE TABLE IF NOT EXISTS public.welcome_settings (
    guild_id   BIGINT      NOT NULL,
    channel_id BIGINT      NOT NULL,
    embed_code TEXT        NOT NULL,
    updated_at TIMESTAMPTZ DEFAULT NOW(),
    PRIMARY KEY (guild_id, channel_id)
);
ALTER TABLE public.welcome_settings DROP COLUMN IF EXISTS is_enabled;
ALTER TABLE public.welcome_settings ALTER COLUMN channel_id SET NOT NULL;
ALTER TABLE public.welcome_settings ALTER COLUMN embed_code SET NOT NULL;
ALTER TABLE public.welcome_settings DROP CONSTRAINT IF EXISTS welcome_settings_pkey;
ALTER TABLE public.welcome_settings ADD PRIMARY KEY (guild_id, channel_id);
ALTER TABLE public.welcome_settings ALTER COLUMN embed_code DROP NOT NULL;
ALTER TABLE public.welcome_settings ADD COLUMN IF NOT EXISTS default_sticker BOOLEAN NOT NULL DEFAULT FALSE;
CREATE TABLE IF NOT EXISTS public.goodbye_settings (
    guild_id BIGINT PRIMARY KEY,
    channel_id BIGINT,
    embed_code TEXT,
    is_enabled BOOLEAN DEFAULT FALSE,
    updated_at TIMESTAMPTZ DEFAULT NOW()
);
CREATE TABLE IF NOT EXISTS public.boost_settings (
    guild_id BIGINT PRIMARY KEY,
    channel_id BIGINT,
    embed_code TEXT,
    is_enabled BOOLEAN DEFAULT FALSE,
    updated_at TIMESTAMPTZ DEFAULT NOW()
);
CREATE TABLE IF NOT EXISTS public.autoresponders (
    id          BIGSERIAL PRIMARY KEY,
    guild_id    BIGINT NOT NULL,
    trigger     TEXT NOT NULL,
    response    TEXT NOT NULL,
    strict      BOOLEAN NOT NULL DEFAULT TRUE,
    delete_after INTEGER,
    reply       BOOLEAN NOT NULL DEFAULT FALSE,
    created_at  TIMESTAMPTZ DEFAULT NOW(),
    UNIQUE (guild_id, trigger)
);
CREATE INDEX IF NOT EXISTS idx_autoresponders_guild ON public.autoresponders (guild_id);
CREATE TABLE IF NOT EXISTS public.autoresponder_permissions (
    id              BIGSERIAL PRIMARY KEY,
    guild_id        BIGINT NOT NULL,
    trigger         TEXT NOT NULL,
    target_id       BIGINT NOT NULL,
    target_type     TEXT NOT NULL CHECK (target_type IN ('user', 'channel', 'role')),
    permission_type TEXT NOT NULL CHECK (permission_type IN ('allow', 'deny')),
    UNIQUE (guild_id, trigger, target_id)
);
CREATE INDEX IF NOT EXISTS idx_autoresponder_perms_guild_trigger ON public.autoresponder_permissions (guild_id, trigger);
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
CREATE TABLE IF NOT EXISTS public.giveaways (
    message_id BIGINT PRIMARY KEY,
    channel_id BIGINT NOT NULL,
    guild_id BIGINT NOT NULL,
    host_id BIGINT NOT NULL,
    winners INTEGER NOT NULL DEFAULT 1,
    prize TEXT NOT NULL,
    starts_at TIMESTAMPTZ,
    started BOOLEAN NOT NULL DEFAULT TRUE,
    ends_at TIMESTAMPTZ NOT NULL,
    ended BOOLEAN NOT NULL DEFAULT FALSE,
    req_role_id BIGINT,
    req_bonus_role_id BIGINT,
    req_messages INTEGER,
    req_level INTEGER,
    req_invites INTEGER,
    req_ignore_role_id BIGINT,
    dm_winners BOOLEAN NOT NULL DEFAULT FALSE,
    use_reaction BOOLEAN NOT NULL DEFAULT FALSE
);
CREATE INDEX IF NOT EXISTS idx_giveaways_ended_ends_at ON public.giveaways (ended, ends_at);
CREATE TABLE IF NOT EXISTS public.giveaway_entrants (
    message_id BIGINT NOT NULL,
    user_id BIGINT NOT NULL,
    PRIMARY KEY (message_id, user_id)
);
CREATE INDEX IF NOT EXISTS idx_giveaway_entrants_message_id ON public.giveaway_entrants (message_id);
CREATE TABLE IF NOT EXISTS public.invite_data (
    guild_id BIGINT,
    user_id BIGINT,
    regular INTEGER NOT NULL DEFAULT 0,
    fake INTEGER NOT NULL DEFAULT 0,
    leaves INTEGER NOT NULL DEFAULT 0,
    bonus INTEGER NOT NULL DEFAULT 0,
    rejoins INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (guild_id, user_id)
);
CREATE TABLE IF NOT EXISTS tickets.topics (
    id              SERIAL PRIMARY KEY,
    guild_id        BIGINT NOT NULL,
    name            TEXT NOT NULL,
    description     TEXT,
    emoji           TEXT,
    channel_name    TEXT,
    channel_topic   TEXT,
    category_id     BIGINT,
    embed_code      TEXT,
    weight          INT NOT NULL DEFAULT 0,
    status          TEXT NOT NULL DEFAULT 'open',
    naming_pattern  TEXT DEFAULT 'ticket-{user}',
    welcome_template TEXT,
    closed_category_id BIGINT,
    claim_effect    TEXT DEFAULT 'none',
    close_permission TEXT DEFAULT 'support',
    delete_permission TEXT DEFAULT 'support',
    admin_role_ids  BIGINT[] DEFAULT '{}',
    show_form_answers BOOLEAN DEFAULT TRUE,
    action_buttons  JSONB,
    hash            TEXT UNIQUE,
    UNIQUE(guild_id, name)
);
CREATE TABLE IF NOT EXISTS tickets.open (
    id                  SERIAL PRIMARY KEY,
    guild_id            BIGINT NOT NULL,
    channel_id          BIGINT NOT NULL UNIQUE,
    user_id             BIGINT NOT NULL,
    topic_id            INT REFERENCES tickets.topics(id) ON DELETE SET NULL,
    claimed_by          BIGINT,
    status              TEXT NOT NULL DEFAULT 'open',
    modal_responses     JSONB,
    opening_message_id  BIGINT,
    last_message_at     TIMESTAMPTZ,
    priority            TEXT,
    opened_at           TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    closed_at           TIMESTAMPTZ
);
ALTER TABLE tickets.open ADD COLUMN IF NOT EXISTS created_at TIMESTAMPTZ DEFAULT NOW();
ALTER TABLE tickets.open ALTER COLUMN created_at SET NOT NULL;
ALTER TABLE tickets.open ADD COLUMN IF NOT EXISTS closer_id BIGINT;
ALTER TABLE tickets.open ADD COLUMN IF NOT EXISTS deleter_id BIGINT;
ALTER TABLE tickets.open ADD COLUMN IF NOT EXISTS deleted_at TIMESTAMPTZ;
ALTER TABLE tickets.open ADD COLUMN IF NOT EXISTS participant_ids BIGINT[] DEFAULT '{}';
ALTER TABLE tickets.open ADD COLUMN IF NOT EXISTS message_count INT DEFAULT 0;
ALTER TABLE tickets.open ADD COLUMN IF NOT EXISTS attachment_count INT DEFAULT 0;
ALTER TABLE tickets.open ADD COLUMN IF NOT EXISTS resolved BOOLEAN;
ALTER TABLE tickets.open ADD COLUMN IF NOT EXISTS transcript_url TEXT;
CREATE TABLE IF NOT EXISTS tickets.panel_configs (
    id          SERIAL PRIMARY KEY,
    guild_id    BIGINT NOT NULL,
    name        TEXT NOT NULL,
    template    TEXT,
    items       JSONB NOT NULL DEFAULT '[]'::jsonb,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS tickets_open_guild_user ON tickets.open(guild_id, user_id);
CREATE INDEX IF NOT EXISTS tickets_open_guild ON tickets.open(guild_id);
CREATE INDEX IF NOT EXISTS tickets_topics_guild ON tickets.topics(guild_id);
ALTER TABLE tickets.topics ADD COLUMN IF NOT EXISTS naming_pattern TEXT DEFAULT 'ticket-{user}';
ALTER TABLE tickets.topics ADD COLUMN IF NOT EXISTS welcome_template TEXT;
ALTER TABLE tickets.topics ADD COLUMN IF NOT EXISTS closed_category_id BIGINT;
ALTER TABLE tickets.topics ADD COLUMN IF NOT EXISTS claim_effect TEXT DEFAULT 'none';
ALTER TABLE tickets.topics ADD COLUMN IF NOT EXISTS close_permission TEXT DEFAULT 'support';
ALTER TABLE tickets.topics ADD COLUMN IF NOT EXISTS delete_permission TEXT DEFAULT 'support';
ALTER TABLE tickets.topics ADD COLUMN IF NOT EXISTS admin_role_ids BIGINT[] DEFAULT '{}';
ALTER TABLE tickets.topics ADD COLUMN IF NOT EXISTS show_form_answers BOOLEAN DEFAULT TRUE;
ALTER TABLE tickets.topics ADD COLUMN IF NOT EXISTS action_buttons JSONB;
ALTER TABLE tickets.topics
ADD COLUMN IF NOT EXISTS naming_pattern TEXT,
ADD COLUMN IF NOT EXISTS closed_category_id BIGINT,
ADD COLUMN IF NOT EXISTS claim_effect TEXT DEFAULT 'none',
ADD COLUMN IF NOT EXISTS close_permission TEXT DEFAULT 'support',
ADD COLUMN IF NOT EXISTS delete_permission TEXT DEFAULT 'support',
ADD COLUMN IF NOT EXISTS action_buttons JSONB,
ADD COLUMN IF NOT EXISTS show_form_answers BOOLEAN NOT NULL DEFAULT TRUE,
ADD COLUMN IF NOT EXISTS admin_role_ids BIGINT[] DEFAULT '{}';
CREATE TABLE IF NOT EXISTS public.autorole (
    guild_id BIGINT NOT NULL,
    role_id  BIGINT NOT NULL,
    type     TEXT NOT NULL CHECK (type IN ('all', 'bots', 'humans')),
    PRIMARY KEY (guild_id, role_id, type)
);
CREATE INDEX IF NOT EXISTS idx_autorole_guild ON public.autorole (guild_id);
CREATE TABLE IF NOT EXISTS public.autoreact (
    id        BIGSERIAL PRIMARY KEY,
    guild_id  BIGINT NOT NULL,
    trigger   TEXT NOT NULL,
    reactions TEXT[] NOT NULL DEFAULT '{}',
    UNIQUE (guild_id, trigger)
);
CREATE INDEX IF NOT EXISTS idx_autoreact_guild ON public.autoreact (guild_id);
CREATE TABLE IF NOT EXISTS public.autoreact_channels (
    guild_id   BIGINT NOT NULL,
    channel_id BIGINT NOT NULL,
    reactions  TEXT[] NOT NULL DEFAULT '{}',
    PRIMARY KEY (guild_id, channel_id)
);
CREATE TABLE IF NOT EXISTS public.autoreact_roles (
    guild_id  BIGINT NOT NULL,
    role_id   BIGINT NOT NULL,
    reactions TEXT[] NOT NULL DEFAULT '{}',
    PRIMARY KEY (guild_id, role_id)
);
CREATE TABLE IF NOT EXISTS public.autoreact_users (
    guild_id BIGINT NOT NULL,
    user_id  BIGINT NOT NULL,
    reactions TEXT[] NOT NULL DEFAULT '{}',
    PRIMARY KEY (guild_id, user_id)
);
CREATE TABLE IF NOT EXISTS public.reaction_roles (
    guild_id   BIGINT NOT NULL,
    channel_id BIGINT NOT NULL,
    message_id BIGINT NOT NULL,
    emoji      TEXT NOT NULL,
    role_id    BIGINT NOT NULL,
    PRIMARY KEY (guild_id, message_id, emoji)
);
CREATE INDEX IF NOT EXISTS idx_reaction_roles_guild ON public.reaction_roles (guild_id);
CREATE TABLE IF NOT EXISTS public.binds (
    guild_id BIGINT NOT NULL,
    category TEXT NOT NULL DEFAULT '',
    name     TEXT NOT NULL,
    role_id  BIGINT NOT NULL,
    PRIMARY KEY (guild_id, category, name)
);
CREATE INDEX IF NOT EXISTS idx_binds_guild ON public.binds (guild_id);
CREATE INDEX IF NOT EXISTS idx_binds_category ON public.binds (guild_id, category);
CREATE TABLE IF NOT EXISTS public.bind_managers (
    guild_id BIGINT PRIMARY KEY,
    role_id  BIGINT NOT NULL
);
CREATE TABLE IF NOT EXISTS public.bind_category_managers (
    guild_id BIGINT NOT NULL,
    category TEXT NOT NULL,
    role_id  BIGINT NOT NULL,
    PRIMARY KEY (guild_id, category)
);
CREATE TABLE IF NOT EXISTS boosterrole.config (
    guild_id      BIGINT  PRIMARY KEY,
    enabled       BOOLEAN NOT NULL DEFAULT FALSE,
    base_role_id  BIGINT,
    role_limit    INTEGER NOT NULL DEFAULT 0,
    share_enabled BOOLEAN NOT NULL DEFAULT FALSE,
    share_limit   INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS boosterrole.roles (
    guild_id BIGINT NOT NULL,
    user_id  BIGINT NOT NULL,
    role_id  BIGINT NOT NULL UNIQUE,
    PRIMARY KEY (guild_id, user_id)
);
CREATE TABLE IF NOT EXISTS boosterrole.allowed_users (
    guild_id BIGINT NOT NULL,
    user_id  BIGINT NOT NULL,
    PRIMARY KEY (guild_id, user_id)
);
CREATE TABLE IF NOT EXISTS boosterrole.award_roles (
    guild_id BIGINT NOT NULL,
    role_id  BIGINT NOT NULL,
    PRIMARY KEY (guild_id, role_id)
);
CREATE TABLE IF NOT EXISTS boosterrole.blacklisted_users (
    guild_id BIGINT NOT NULL,
    user_id  BIGINT NOT NULL,
    reason   TEXT,
    PRIMARY KEY (guild_id, user_id)
);
CREATE TABLE IF NOT EXISTS boosterrole.blacklisted_words (
    guild_id BIGINT NOT NULL,
    word     TEXT   NOT NULL,
    PRIMARY KEY (guild_id, word)
);
CREATE TABLE IF NOT EXISTS boosterrole.shared_members (
    guild_id BIGINT NOT NULL,
    owner_id BIGINT NOT NULL,
    user_id  BIGINT NOT NULL,
    PRIMARY KEY (guild_id, owner_id, user_id)
);
CREATE TABLE IF NOT EXISTS public.aliases (
    guild_id BIGINT NOT NULL,
    alias    TEXT   NOT NULL,
    command  TEXT   NOT NULL,
    PRIMARY KEY (guild_id, alias)
);
CREATE TABLE IF NOT EXISTS public.pagination (
    guild_id BIGINT NOT NULL,
    name     TEXT   NOT NULL,
    PRIMARY KEY (guild_id, name)
);
CREATE TABLE IF NOT EXISTS public.pagination_pages (
    guild_id    BIGINT  NOT NULL,
    name        TEXT    NOT NULL,
    page_number INTEGER NOT NULL,
    embed_code  TEXT    NOT NULL,
    PRIMARY KEY (guild_id, name, page_number),
    FOREIGN KEY (guild_id, name) REFERENCES public.pagination (guild_id, name) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS public.pagination_messages (
    message_id   BIGINT  PRIMARY KEY,
    guild_id     BIGINT  NOT NULL,
    name         TEXT    NOT NULL,
    current_page INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS public.logging (
    guild_id   BIGINT NOT NULL,
    event      TEXT   NOT NULL,
    channel_id BIGINT NOT NULL,
    PRIMARY KEY (guild_id, event)
);
CREATE TABLE IF NOT EXISTS public.logging_ignore (
    guild_id  BIGINT NOT NULL,
    target_id BIGINT NOT NULL,
    PRIMARY KEY (guild_id, target_id)
);
CREATE TABLE IF NOT EXISTS public.starboard_entries (
    guild_id         BIGINT  NOT NULL,
    message_id       BIGINT  NOT NULL,
    emoji            TEXT    NOT NULL,
    star_id          INTEGER NOT NULL DEFAULT 0,
    star_count       INTEGER NOT NULL DEFAULT 0,
    board_message_id BIGINT,
    PRIMARY KEY (guild_id, message_id, emoji)
);
CREATE TABLE IF NOT EXISTS public.button_roles (
    id         SERIAL  PRIMARY KEY,
    guild_id   BIGINT  NOT NULL,
    channel_id BIGINT  NOT NULL,
    message_id BIGINT  NOT NULL,
    label      TEXT    NOT NULL,
    emoji      TEXT,
    role_id    BIGINT  NOT NULL,
    style      TEXT    NOT NULL DEFAULT 'primary',
    code       TEXT    NOT NULL UNIQUE
);
CREATE TABLE IF NOT EXISTS public.button_messages (
    id         SERIAL  PRIMARY KEY,
    guild_id   BIGINT  NOT NULL,
    channel_id BIGINT  NOT NULL,
    message_id BIGINT  NOT NULL,
    label      TEXT    NOT NULL,
    emoji      TEXT,
    style      TEXT    NOT NULL DEFAULT 'primary',
    code       TEXT    NOT NULL UNIQUE,
    embed_code TEXT    NOT NULL
);
CREATE TABLE IF NOT EXISTS public.timers (
    id         SERIAL PRIMARY KEY,
    guild_id   BIGINT      NOT NULL,
    channel_id BIGINT      NOT NULL,
    interval   INTEGER     NOT NULL,
    message    TEXT        NOT NULL,
    next_run   TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS timers_guild_id_idx ON public.timers (guild_id);
CREATE INDEX IF NOT EXISTS timers_next_run_idx ON public.timers (next_run);
CREATE TABLE IF NOT EXISTS public.suggestion_config (
    guild_id   BIGINT  PRIMARY KEY,
    channel_id BIGINT  NOT NULL,
    enabled    BOOLEAN NOT NULL DEFAULT TRUE,
    anonymous    BOOLEAN NOT NULL DEFAULT FALSE,
    create_thread BOOLEAN NOT NULL DEFAULT TRUE
);
CREATE TABLE IF NOT EXISTS public.suggestions (
    id          SERIAL      PRIMARY KEY,
    guild_id    BIGINT      NOT NULL,
    user_id     BIGINT      NOT NULL,
    suggestion  TEXT        NOT NULL,
    status      TEXT        NOT NULL DEFAULT 'pending',
    message_id  BIGINT,
    channel_id  BIGINT,
    thread_id   BIGINT,
    staff_response TEXT,
    upvotes     INTEGER     NOT NULL DEFAULT 0,
    downvotes   INTEGER     NOT NULL DEFAULT 0,
    anonymous   BOOLEAN     NOT NULL DEFAULT FALSE,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS suggestions_guild_idx   ON public.suggestions (guild_id);
CREATE INDEX IF NOT EXISTS suggestions_message_idx ON public.suggestions (message_id);
CREATE TABLE IF NOT EXISTS public.suggestion_votes (
    suggestion_id INTEGER NOT NULL,
    user_id       BIGINT  NOT NULL,
    vote_type     TEXT    NOT NULL,
    PRIMARY KEY (suggestion_id, user_id)
);
CREATE TABLE IF NOT EXISTS public.vanity_config (
    guild_id           BIGINT  PRIMARY KEY,
    target             TEXT,
    enabled            BOOLEAN NOT NULL DEFAULT TRUE,
    channel_id         BIGINT,
    strict             BOOLEAN NOT NULL DEFAULT FALSE,
    message_enabled    BOOLEAN NOT NULL DEFAULT FALSE,
    message            TEXT,
    message_channel_id BIGINT,
    revoke_enabled     BOOLEAN NOT NULL DEFAULT FALSE,
    revoke_message     TEXT,
    revoke_channel_id  BIGINT
);
CREATE TABLE IF NOT EXISTS public.vanity_rewards (
    guild_id BIGINT NOT NULL,
    role_id  BIGINT NOT NULL,
    PRIMARY KEY (guild_id, role_id)
);
CREATE TABLE IF NOT EXISTS public.vanity_members (
    guild_id BIGINT NOT NULL,
    user_id  BIGINT NOT NULL,
    PRIMARY KEY (guild_id, user_id)
);
CREATE TABLE IF NOT EXISTS public.vanity_ignore (
    guild_id BIGINT NOT NULL,
    user_id  BIGINT NOT NULL,
    PRIMARY KEY (guild_id, user_id)
);
CREATE TABLE IF NOT EXISTS public.vanity_ignore_roles (
    guild_id BIGINT NOT NULL,
    role_id  BIGINT NOT NULL,
    PRIMARY KEY (guild_id, role_id)
);
CREATE TABLE IF NOT EXISTS public.stickymessage (
    guild_id        BIGINT NOT NULL,
    channel_id      BIGINT NOT NULL,
    message         TEXT NOT NULL,
    last_message_id BIGINT,
    updated_at      TIMESTAMPTZ DEFAULT NOW(),
    PRIMARY KEY (guild_id, channel_id)
);
CREATE INDEX IF NOT EXISTS idx_stickymessage_guild ON public.stickymessage (guild_id);
CREATE TABLE IF NOT EXISTS public.joindm_settings (
    guild_id   BIGINT PRIMARY KEY,
    embed_code TEXT,
    is_enabled BOOLEAN DEFAULT FALSE,
    updated_at TIMESTAMPTZ DEFAULT NOW()
);
CREATE TABLE IF NOT EXISTS public.guild_disabled_commands (
    guild_id     BIGINT NOT NULL,
    command_name TEXT NOT NULL,
    disabled_by  BIGINT NOT NULL,
    PRIMARY KEY (guild_id, command_name)
);
CREATE TABLE IF NOT EXISTS public.disabled_modules (
    guild_id    BIGINT NOT NULL,
    module_name TEXT NOT NULL,
    PRIMARY KEY (guild_id, module_name)
);
CREATE TABLE IF NOT EXISTS public.restricted_commands (
    guild_id     BIGINT NOT NULL,
    command_name TEXT NOT NULL,
    role_id      BIGINT NOT NULL,
    PRIMARY KEY (guild_id, command_name, role_id)
);
CREATE INDEX IF NOT EXISTS idx_restricted_commands_guild ON public.restricted_commands (guild_id);
CREATE TABLE IF NOT EXISTS public.counters (
    guild_id      BIGINT NOT NULL,
    channel_id    BIGINT NOT NULL,
    counter_type  TEXT NOT NULL,
    name_template TEXT NOT NULL DEFAULT '{count}',
    updated_at    TIMESTAMPTZ DEFAULT NOW(),
    PRIMARY KEY (guild_id, channel_id)
);
CREATE INDEX IF NOT EXISTS idx_counters_guild ON public.counters (guild_id);
CREATE TABLE IF NOT EXISTS public.bump_settings (
    guild_id   BIGINT PRIMARY KEY,
    channel_id BIGINT,
    embed_code TEXT,
    thank_code TEXT,
    role_id    BIGINT,
    updated_at TIMESTAMPTZ DEFAULT NOW()
);
CREATE TABLE IF NOT EXISTS public.tag_config (
    guild_id           BIGINT  PRIMARY KEY,
    enabled            BOOLEAN NOT NULL DEFAULT TRUE,
    channel_id         BIGINT,
    message_enabled    BOOLEAN NOT NULL DEFAULT FALSE,
    message            TEXT,
    message_channel_id BIGINT,
    revoke_enabled     BOOLEAN NOT NULL DEFAULT FALSE,
    revoke_message     TEXT,
    revoke_channel_id  BIGINT
);
CREATE TABLE IF NOT EXISTS public.tag_rewards (
    guild_id BIGINT NOT NULL,
    role_id  BIGINT NOT NULL,
    PRIMARY KEY (guild_id, role_id)
);
CREATE TABLE IF NOT EXISTS public.tag_members (
    guild_id BIGINT NOT NULL,
    user_id  BIGINT NOT NULL,
    PRIMARY KEY (guild_id, user_id)
);
CREATE TABLE IF NOT EXISTS public.tag_ignore (
    guild_id BIGINT NOT NULL,
    user_id  BIGINT NOT NULL,
    PRIMARY KEY (guild_id, user_id)
);
CREATE TABLE IF NOT EXISTS public.tag_ignore_roles (
    guild_id BIGINT NOT NULL,
    role_id  BIGINT NOT NULL,
    PRIMARY KEY (guild_id, role_id)
);
CREATE TABLE IF NOT EXISTS dashboard.embeds (
    id          BIGSERIAL   PRIMARY KEY,
    guild_id    BIGINT      NOT NULL,
    name        TEXT        NOT NULL,
    kind        TEXT        NOT NULL CHECK (kind IN ('embed', 'cv2')),
    payload     JSONB       NOT NULL,
    created_by  BIGINT      NOT NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (guild_id, name)
);
CREATE INDEX IF NOT EXISTS idx_dashboard_embeds_guild
    ON dashboard.embeds (guild_id, updated_at DESC);
CREATE TABLE IF NOT EXISTS backups.backups (
    id           BIGSERIAL PRIMARY KEY,
    short_id     TEXT        NOT NULL UNIQUE,
    guild_id     BIGINT      NOT NULL,
    creator_id   BIGINT      NOT NULL,
    name         TEXT        NOT NULL,
    is_auto      BOOLEAN     NOT NULL DEFAULT FALSE,
    components   TEXT[]      NOT NULL,
    payload      JSONB       NOT NULL,
    size_bytes   INTEGER     NOT NULL,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_backups_guild_user_created
    ON backups.backups (guild_id, creator_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_backups_guild_auto_created
    ON backups.backups (guild_id, is_auto, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_backups_short_id
    ON backups.backups (short_id);
CREATE TABLE IF NOT EXISTS backups.settings (
    guild_id         BIGINT      PRIMARY KEY,
    auto_enabled     BOOLEAN     NOT NULL DEFAULT FALSE,
    auto_components  TEXT[]      NOT NULL DEFAULT ARRAY['roles','channels','categories','overwrites','settings'],
    last_auto_at     TIMESTAMPTZ
);
ALTER TABLE tickets.open
    ADD COLUMN IF NOT EXISTS closed_automatically BOOLEAN     NOT NULL DEFAULT FALSE,
    ADD COLUMN IF NOT EXISTS close_reason         TEXT,
    ADD COLUMN IF NOT EXISTS claim_reason         TEXT,
    ADD COLUMN IF NOT EXISTS reopen_reason        TEXT,
    ADD COLUMN IF NOT EXISTS delete_reason        TEXT,
    ADD COLUMN IF NOT EXISTS move_reason          TEXT,
    ADD COLUMN IF NOT EXISTS reopened_at          TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS claimed_at           TIMESTAMPTZ;
ALTER TABLE tickets.topics
    ADD COLUMN IF NOT EXISTS panel_id                        INTEGER REFERENCES tickets.panel_configs(id) ON DELETE SET NULL,
    ADD COLUMN IF NOT EXISTS disabled                        BOOLEAN NOT NULL DEFAULT FALSE,
    ADD COLUMN IF NOT EXISTS style                           TEXT    DEFAULT 'primary',
    ADD COLUMN IF NOT EXISTS greeting_message                TEXT,
    ADD COLUMN IF NOT EXISTS greeting_dm                     TEXT,
    ADD COLUMN IF NOT EXISTS claim_message                   TEXT,
    ADD COLUMN IF NOT EXISTS move_message                    TEXT,
    ADD COLUMN IF NOT EXISTS close_message                   TEXT,
    ADD COLUMN IF NOT EXISTS close_dm                        TEXT,
    ADD COLUMN IF NOT EXISTS reopen_message                  TEXT,
    ADD COLUMN IF NOT EXISTS reopen_dm                       TEXT,
    ADD COLUMN IF NOT EXISTS inactivity_message              TEXT,
    ADD COLUMN IF NOT EXISTS auto_close_message              TEXT,
    ADD COLUMN IF NOT EXISTS auto_delete_message             TEXT,
    ADD COLUMN IF NOT EXISTS required_roles_message          TEXT,
    ADD COLUMN IF NOT EXISTS inactivity_secs                 INTEGER,
    ADD COLUMN IF NOT EXISTS inactivity_do_once              BOOLEAN NOT NULL DEFAULT FALSE,
    ADD COLUMN IF NOT EXISTS auto_close_secs                 INTEGER,
    ADD COLUMN IF NOT EXISTS auto_close_do_once              BOOLEAN NOT NULL DEFAULT FALSE,
    ADD COLUMN IF NOT EXISTS auto_delete_after_close_secs    INTEGER,
    ADD COLUMN IF NOT EXISTS required_role_ids               BIGINT[] NOT NULL DEFAULT '{}',
    ADD COLUMN IF NOT EXISTS require_all_roles               BOOLEAN NOT NULL DEFAULT FALSE,
    ADD COLUMN IF NOT EXISTS creator_can_close               BOOLEAN NOT NULL DEFAULT TRUE,
    ADD COLUMN IF NOT EXISTS close_on_leave                  BOOLEAN NOT NULL DEFAULT FALSE,
    ADD COLUMN IF NOT EXISTS keep_creator_visible            BOOLEAN NOT NULL DEFAULT FALSE,
    ADD COLUMN IF NOT EXISTS auto_close_starts_auto_delete   BOOLEAN NOT NULL DEFAULT FALSE,
    ADD COLUMN IF NOT EXISTS keep_staff_visible_on_claim     BOOLEAN NOT NULL DEFAULT FALSE,
    ADD COLUMN IF NOT EXISTS staff_can_speak_on_claim        BOOLEAN NOT NULL DEFAULT FALSE,
    ADD COLUMN IF NOT EXISTS allow_claim_takeovers           BOOLEAN NOT NULL DEFAULT FALSE,
    ADD COLUMN IF NOT EXISTS trainee_role_ids                BIGINT[] NOT NULL DEFAULT '{}',
    ADD COLUMN IF NOT EXISTS trainees_can_claim              BOOLEAN NOT NULL DEFAULT FALSE,
    ADD COLUMN IF NOT EXISTS trainees_can_close              BOOLEAN NOT NULL DEFAULT FALSE,
    ADD COLUMN IF NOT EXISTS trainees_can_speak              BOOLEAN NOT NULL DEFAULT FALSE,
    ADD COLUMN IF NOT EXISTS channel_name_format_override    TEXT,
    ADD COLUMN IF NOT EXISTS claim_rename_template           TEXT,
    ADD COLUMN IF NOT EXISTS close_rename_template           TEXT,
    ADD COLUMN IF NOT EXISTS close_category_id               BIGINT,
    ADD COLUMN IF NOT EXISTS claim_reason_popup              BOOLEAN NOT NULL DEFAULT TRUE,
    ADD COLUMN IF NOT EXISTS close_reason_popup              BOOLEAN NOT NULL DEFAULT TRUE,
    ADD COLUMN IF NOT EXISTS reopen_reason_popup             BOOLEAN NOT NULL DEFAULT TRUE,
    ADD COLUMN IF NOT EXISTS delete_reason_popup             BOOLEAN NOT NULL DEFAULT TRUE,
    ADD COLUMN IF NOT EXISTS form_id                         INTEGER,
    ADD COLUMN IF NOT EXISTS claim_category_id               BIGINT;
CREATE TABLE IF NOT EXISTS public.autoreact_cooldowns (
    guild_id bigint NOT NULL,
    ar_id bigint NOT NULL,
    user_id bigint NOT NULL,
    last_fired timestamp with time zone DEFAULT now() NOT NULL
);
CREATE TABLE IF NOT EXISTS public.autoresponder_cooldowns (
    guild_id bigint NOT NULL,
    ar_id bigint NOT NULL,
    user_id bigint NOT NULL,
    last_fired timestamp with time zone DEFAULT now() NOT NULL
);
CREATE TABLE IF NOT EXISTS public.starboard_exceptions (
    board_id bigint NOT NULL,
    kind text NOT NULL,
    target_id bigint NOT NULL,
    CONSTRAINT starboard_exceptions_kind_check CHECK ((kind = ANY (ARRAY['channel'::text, 'role'::text, 'user'::text])))
);
CREATE TABLE IF NOT EXISTS public.starboards (
    id bigint NOT NULL,
    guild_id bigint NOT NULL,
    name text NOT NULL,
    channel_id bigint NOT NULL,
    emojis text[] DEFAULT '{}'::text[] NOT NULL,
    threshold integer DEFAULT 3 NOT NULL,
    enabled boolean DEFAULT true NOT NULL,
    self_star boolean DEFAULT false NOT NULL,
    color integer,
    channel_mode text DEFAULT 'block'::text NOT NULL,
    role_mode text DEFAULT 'block'::text NOT NULL,
    user_mode text DEFAULT 'block'::text NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT starboards_channel_mode_check CHECK ((channel_mode = ANY (ARRAY['allow'::text, 'block'::text]))),
    CONSTRAINT starboards_role_mode_check CHECK ((role_mode = ANY (ARRAY['allow'::text, 'block'::text]))),
    CONSTRAINT starboards_user_mode_check CHECK ((user_mode = ANY (ARRAY['allow'::text, 'block'::text])))
);
CREATE TABLE IF NOT EXISTS tickets.forms (
    id serial PRIMARY KEY,
    guild_id bigint NOT NULL,
    name text NOT NULL,
    title text,
    filtering_enabled boolean DEFAULT false NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);
CREATE TABLE IF NOT EXISTS public.extra_owners (
    guild_id BIGINT PRIMARY KEY,
    user_id  BIGINT NOT NULL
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
CREATE INDEX IF NOT EXISTS idx_streak_members_leaderboard
    ON statistics.streak_members (
        guild_id,
        current_streak DESC
    );

-- from slug 2026_05_01_full_dump.sql
DROP TABLE IF EXISTS public.aliases CASCADE;
CREATE TABLE IF NOT EXISTS public.aliases (
    guild_id bigint NOT NULL,
    alias text NOT NULL,
    command text NOT NULL
);
DO $$ BEGIN ALTER TABLE public.aliases ADD CONSTRAINT aliases_pkey PRIMARY KEY (guild_id, alias); EXCEPTION WHEN duplicate_object OR duplicate_table OR invalid_table_definition THEN NULL; END $$;
DROP TABLE IF EXISTS public.autoreact CASCADE;
CREATE TABLE IF NOT EXISTS public.autoreact (
    id bigint NOT NULL DEFAULT nextval('autoreact_id_seq'::regclass),
    guild_id bigint NOT NULL,
    trigger text NOT NULL,
    reactions TEXT[] NOT NULL DEFAULT '{}'::text[]
);
DO $$ BEGIN ALTER TABLE public.autoreact ADD CONSTRAINT autoreact_guild_id_trigger_key UNIQUE (guild_id, trigger); EXCEPTION WHEN duplicate_object OR duplicate_table OR invalid_table_definition THEN NULL; END $$;
DO $$ BEGIN ALTER TABLE public.autoreact ADD CONSTRAINT autoreact_pkey PRIMARY KEY (id); EXCEPTION WHEN duplicate_object OR duplicate_table OR invalid_table_definition THEN NULL; END $$;
DROP TABLE IF EXISTS public.autoreact_channels CASCADE;
CREATE TABLE IF NOT EXISTS public.autoreact_channels (
    guild_id bigint NOT NULL,
    channel_id bigint NOT NULL,
    reactions TEXT[] NOT NULL DEFAULT '{}'::text[]
);
DO $$ BEGIN ALTER TABLE public.autoreact_channels ADD CONSTRAINT autoreact_channels_pkey PRIMARY KEY (guild_id, channel_id); EXCEPTION WHEN duplicate_object OR duplicate_table OR invalid_table_definition THEN NULL; END $$;
DROP TABLE IF EXISTS public.autoreact_roles CASCADE;
CREATE TABLE IF NOT EXISTS public.autoreact_roles (
    guild_id bigint NOT NULL,
    role_id bigint NOT NULL,
    reactions TEXT[] NOT NULL DEFAULT '{}'::text[]
);
DO $$ BEGIN ALTER TABLE public.autoreact_roles ADD CONSTRAINT autoreact_roles_pkey PRIMARY KEY (guild_id, role_id); EXCEPTION WHEN duplicate_object OR duplicate_table OR invalid_table_definition THEN NULL; END $$;
DROP TABLE IF EXISTS public.autoreact_users CASCADE;
CREATE TABLE IF NOT EXISTS public.autoreact_users (
    guild_id bigint NOT NULL,
    user_id bigint NOT NULL,
    reactions TEXT[] NOT NULL DEFAULT '{}'::text[]
);
DO $$ BEGIN ALTER TABLE public.autoreact_users ADD CONSTRAINT autoreact_users_pkey PRIMARY KEY (guild_id, user_id); EXCEPTION WHEN duplicate_object OR duplicate_table OR invalid_table_definition THEN NULL; END $$;
DROP TABLE IF EXISTS public.autoresponder_permissions CASCADE;
CREATE TABLE IF NOT EXISTS public.autoresponder_permissions (
    id bigint NOT NULL DEFAULT nextval('autoresponder_permissions_id_seq'::regclass),
    guild_id bigint NOT NULL,
    trigger text NOT NULL,
    target_id bigint NOT NULL,
    target_type text NOT NULL,
    permission_type text NOT NULL
);
DO $$ BEGIN ALTER TABLE public.autoresponder_permissions ADD CONSTRAINT autoresponder_permissions_guild_id_trigger_target_id_key UNIQUE (guild_id, trigger, target_id); EXCEPTION WHEN duplicate_object OR duplicate_table OR invalid_table_definition THEN NULL; END $$;
DO $$ BEGIN ALTER TABLE public.autoresponder_permissions ADD CONSTRAINT autoresponder_permissions_permission_type_check CHECK ((permission_type = ANY (ARRAY['allow'::text, 'deny'::text]))); EXCEPTION WHEN duplicate_object OR duplicate_table OR invalid_table_definition THEN NULL; END $$;
DO $$ BEGIN ALTER TABLE public.autoresponder_permissions ADD CONSTRAINT autoresponder_permissions_pkey PRIMARY KEY (id); EXCEPTION WHEN duplicate_object OR duplicate_table OR invalid_table_definition THEN NULL; END $$;
DO $$ BEGIN ALTER TABLE public.autoresponder_permissions ADD CONSTRAINT autoresponder_permissions_target_type_check CHECK ((target_type = ANY (ARRAY['user'::text, 'channel'::text, 'role'::text]))); EXCEPTION WHEN duplicate_object OR duplicate_table OR invalid_table_definition THEN NULL; END $$;
DROP TABLE IF EXISTS public.autoresponders CASCADE;
CREATE TABLE IF NOT EXISTS public.autoresponders (
    id bigint NOT NULL DEFAULT nextval('autoresponders_id_seq'::regclass),
    guild_id bigint NOT NULL,
    trigger text NOT NULL,
    response text NOT NULL,
    strict boolean NOT NULL DEFAULT true,
    delete_after integer,
    reply boolean NOT NULL DEFAULT false,
    created_at timestamp with time zone DEFAULT now()
);
DO $$ BEGIN ALTER TABLE public.autoresponders ADD CONSTRAINT autoresponders_guild_id_trigger_key UNIQUE (guild_id, trigger); EXCEPTION WHEN duplicate_object OR duplicate_table OR invalid_table_definition THEN NULL; END $$;
DO $$ BEGIN ALTER TABLE public.autoresponders ADD CONSTRAINT autoresponders_pkey PRIMARY KEY (id); EXCEPTION WHEN duplicate_object OR duplicate_table OR invalid_table_definition THEN NULL; END $$;
DROP TABLE IF EXISTS public.autorole CASCADE;
CREATE TABLE IF NOT EXISTS public.autorole (
    guild_id bigint NOT NULL,
    role_id bigint NOT NULL,
    type text NOT NULL
);
DO $$ BEGIN ALTER TABLE public.autorole ADD CONSTRAINT autorole_pkey PRIMARY KEY (guild_id, role_id, type); EXCEPTION WHEN duplicate_object OR duplicate_table OR invalid_table_definition THEN NULL; END $$;
DO $$ BEGIN ALTER TABLE public.autorole ADD CONSTRAINT autorole_type_check CHECK ((type = ANY (ARRAY['all'::text, 'bots'::text, 'humans'::text]))); EXCEPTION WHEN duplicate_object OR duplicate_table OR invalid_table_definition THEN NULL; END $$;
DROP TABLE IF EXISTS public.bind_managers CASCADE;
CREATE TABLE IF NOT EXISTS public.bind_managers (
    guild_id bigint NOT NULL,
    role_id bigint NOT NULL
);
DO $$ BEGIN ALTER TABLE public.bind_managers ADD CONSTRAINT bind_managers_pkey PRIMARY KEY (guild_id); EXCEPTION WHEN duplicate_object OR duplicate_table OR invalid_table_definition THEN NULL; END $$;
DROP TABLE IF EXISTS public.binds CASCADE;
CREATE TABLE IF NOT EXISTS public.binds (
    guild_id bigint NOT NULL,
    category text NOT NULL DEFAULT '',
    name text NOT NULL,
    role_id bigint NOT NULL
);
DO $$ BEGIN ALTER TABLE public.binds ADD CONSTRAINT binds_pkey PRIMARY KEY (guild_id, category, name); EXCEPTION WHEN duplicate_object OR duplicate_table OR invalid_table_definition THEN NULL; END $$;
DROP TABLE IF EXISTS public.bind_category_managers CASCADE;
CREATE TABLE IF NOT EXISTS public.bind_category_managers (
    guild_id bigint NOT NULL,
    category text NOT NULL,
    role_id bigint NOT NULL
);
DO $$ BEGIN ALTER TABLE public.bind_category_managers ADD CONSTRAINT bind_category_managers_pkey PRIMARY KEY (guild_id, category); EXCEPTION WHEN duplicate_object OR duplicate_table OR invalid_table_definition THEN NULL; END $$;
DROP TABLE IF EXISTS public.boost_settings CASCADE;
CREATE TABLE IF NOT EXISTS public.boost_settings (
    guild_id bigint NOT NULL,
    channel_id bigint,
    embed_code text,
    is_enabled boolean DEFAULT false,
    updated_at timestamp with time zone DEFAULT now()
);
DO $$ BEGIN ALTER TABLE public.boost_settings ADD CONSTRAINT boost_settings_pkey PRIMARY KEY (guild_id); EXCEPTION WHEN duplicate_object OR duplicate_table OR invalid_table_definition THEN NULL; END $$;
DROP TABLE IF EXISTS public.bump_settings CASCADE;
CREATE TABLE IF NOT EXISTS public.bump_settings (
    guild_id bigint NOT NULL,
    channel_id bigint,
    embed_code text,
    thank_code text,
    role_id bigint,
    updated_at timestamp with time zone DEFAULT now()
);
DO $$ BEGIN ALTER TABLE public.bump_settings ADD CONSTRAINT bump_settings_pkey PRIMARY KEY (guild_id); EXCEPTION WHEN duplicate_object OR duplicate_table OR invalid_table_definition THEN NULL; END $$;
DROP TABLE IF EXISTS public.button_messages CASCADE;
CREATE TABLE IF NOT EXISTS public.button_messages (
    id integer NOT NULL DEFAULT nextval('button_messages_id_seq'::regclass),
    guild_id bigint NOT NULL,
    channel_id bigint NOT NULL,
    message_id bigint NOT NULL,
    label text NOT NULL,
    emoji text,
    style text NOT NULL DEFAULT 'primary'::text,
    code text NOT NULL,
    embed_code text NOT NULL
);
DO $$ BEGIN ALTER TABLE public.button_messages ADD CONSTRAINT button_messages_code_key UNIQUE (code); EXCEPTION WHEN duplicate_object OR duplicate_table OR invalid_table_definition THEN NULL; END $$;
DO $$ BEGIN ALTER TABLE public.button_messages ADD CONSTRAINT button_messages_pkey PRIMARY KEY (id); EXCEPTION WHEN duplicate_object OR duplicate_table OR invalid_table_definition THEN NULL; END $$;
DROP TABLE IF EXISTS public.button_roles CASCADE;
CREATE TABLE IF NOT EXISTS public.button_roles (
    id integer NOT NULL DEFAULT nextval('button_roles_id_seq'::regclass),
    guild_id bigint NOT NULL,
    channel_id bigint NOT NULL,
    message_id bigint NOT NULL,
    label text NOT NULL,
    emoji text,
    role_id bigint NOT NULL,
    style text NOT NULL DEFAULT 'primary'::text,
    code text NOT NULL
);
DO $$ BEGIN ALTER TABLE public.button_roles ADD CONSTRAINT button_roles_code_key UNIQUE (code); EXCEPTION WHEN duplicate_object OR duplicate_table OR invalid_table_definition THEN NULL; END $$;
DO $$ BEGIN ALTER TABLE public.button_roles ADD CONSTRAINT button_roles_pkey PRIMARY KEY (id); EXCEPTION WHEN duplicate_object OR duplicate_table OR invalid_table_definition THEN NULL; END $$;
DROP TABLE IF EXISTS public.counters CASCADE;
CREATE TABLE IF NOT EXISTS public.counters (
    guild_id bigint NOT NULL,
    channel_id bigint NOT NULL,
    counter_type text NOT NULL,
    name_template text NOT NULL DEFAULT '{count}'::text,
    updated_at timestamp with time zone DEFAULT now()
);
DO $$ BEGIN ALTER TABLE public.counters ADD CONSTRAINT counters_pkey PRIMARY KEY (guild_id, channel_id); EXCEPTION WHEN duplicate_object OR duplicate_table OR invalid_table_definition THEN NULL; END $$;
DROP TABLE IF EXISTS public.disabled_modules CASCADE;
CREATE TABLE IF NOT EXISTS public.disabled_modules (
    guild_id bigint NOT NULL,
    module_name text NOT NULL
);
DO $$ BEGIN ALTER TABLE public.disabled_modules ADD CONSTRAINT disabled_modules_pkey PRIMARY KEY (guild_id, module_name); EXCEPTION WHEN duplicate_object OR duplicate_table OR invalid_table_definition THEN NULL; END $$;
DROP TABLE IF EXISTS public.giveaway_entrants CASCADE;
CREATE TABLE IF NOT EXISTS public.giveaway_entrants (
    message_id bigint NOT NULL,
    user_id bigint NOT NULL
);
DO $$ BEGIN ALTER TABLE public.giveaway_entrants ADD CONSTRAINT giveaway_entrants_pkey PRIMARY KEY (message_id, user_id); EXCEPTION WHEN duplicate_object OR duplicate_table OR invalid_table_definition THEN NULL; END $$;
DROP TABLE IF EXISTS public.giveaways CASCADE;
CREATE TABLE IF NOT EXISTS public.giveaways (
    message_id bigint NOT NULL,
    channel_id bigint NOT NULL,
    guild_id bigint NOT NULL,
    host_id bigint NOT NULL,
    winners integer NOT NULL DEFAULT 1,
    prize text NOT NULL,
    starts_at timestamp with time zone,
    started boolean NOT NULL DEFAULT true,
    ends_at timestamp with time zone NOT NULL,
    ended boolean NOT NULL DEFAULT false,
    req_role_id bigint,
    req_bonus_role_id bigint,
    req_messages integer,
    req_level integer,
    req_invites integer,
    req_ignore_role_id bigint,
    dm_winners boolean NOT NULL DEFAULT false
);
DO $$ BEGIN ALTER TABLE public.giveaways ADD CONSTRAINT giveaways_pkey PRIMARY KEY (message_id); EXCEPTION WHEN duplicate_object OR duplicate_table OR invalid_table_definition THEN NULL; END $$;
DROP TABLE IF EXISTS public.goodbye_settings CASCADE;
CREATE TABLE IF NOT EXISTS public.goodbye_settings (
    guild_id bigint NOT NULL,
    channel_id bigint,
    embed_code text,
    is_enabled boolean DEFAULT false,
    updated_at timestamp with time zone DEFAULT now()
);
DO $$ BEGIN ALTER TABLE public.goodbye_settings ADD CONSTRAINT goodbye_settings_pkey PRIMARY KEY (guild_id); EXCEPTION WHEN duplicate_object OR duplicate_table OR invalid_table_definition THEN NULL; END $$;
DROP TABLE IF EXISTS public.guild_donor CASCADE;
CREATE TABLE IF NOT EXISTS public.guild_donor (
    guild_id bigint NOT NULL,
    ts double precision,
    status text,
    created_at timestamp with time zone DEFAULT now()
);
DO $$ BEGIN ALTER TABLE public.guild_donor ADD CONSTRAINT guild_donor_pkey PRIMARY KEY (guild_id); EXCEPTION WHEN duplicate_object OR duplicate_table OR invalid_table_definition THEN NULL; END $$;
DROP TABLE IF EXISTS public.invite_data CASCADE;
CREATE TABLE IF NOT EXISTS public.invite_data (
    guild_id bigint NOT NULL,
    user_id bigint NOT NULL,
    regular integer NOT NULL DEFAULT 0,
    fake integer NOT NULL DEFAULT 0,
    leaves integer NOT NULL DEFAULT 0,
    bonus integer NOT NULL DEFAULT 0,
    rejoins integer NOT NULL DEFAULT 0
);
DO $$ BEGIN ALTER TABLE public.invite_data ADD CONSTRAINT invite_data_pkey PRIMARY KEY (guild_id, user_id); EXCEPTION WHEN duplicate_object OR duplicate_table OR invalid_table_definition THEN NULL; END $$;
DROP TABLE IF EXISTS public.joindm_settings CASCADE;
CREATE TABLE IF NOT EXISTS public.joindm_settings (
    guild_id bigint NOT NULL,
    embed_code text,
    is_enabled boolean DEFAULT false,
    updated_at timestamp with time zone DEFAULT now()
);
DO $$ BEGIN ALTER TABLE public.joindm_settings ADD CONSTRAINT joindm_settings_pkey PRIMARY KEY (guild_id); EXCEPTION WHEN duplicate_object OR duplicate_table OR invalid_table_definition THEN NULL; END $$;
DROP TABLE IF EXISTS public.logging CASCADE;
CREATE TABLE IF NOT EXISTS public.logging (
    guild_id bigint NOT NULL,
    event text NOT NULL,
    channel_id bigint NOT NULL
);
DO $$ BEGIN ALTER TABLE public.logging ADD CONSTRAINT logging_pkey PRIMARY KEY (guild_id, event); EXCEPTION WHEN duplicate_object OR duplicate_table OR invalid_table_definition THEN NULL; END $$;
DROP TABLE IF EXISTS public.logging_ignore CASCADE;
CREATE TABLE IF NOT EXISTS public.logging_ignore (
    guild_id bigint NOT NULL,
    target_id bigint NOT NULL
);
DO $$ BEGIN ALTER TABLE public.logging_ignore ADD CONSTRAINT logging_ignore_pkey PRIMARY KEY (guild_id, target_id); EXCEPTION WHEN duplicate_object OR duplicate_table OR invalid_table_definition THEN NULL; END $$;
DROP TABLE IF EXISTS public.pagination CASCADE;
CREATE TABLE IF NOT EXISTS public.pagination (
    guild_id bigint NOT NULL,
    name text NOT NULL
);
DO $$ BEGIN ALTER TABLE public.pagination ADD CONSTRAINT pagination_pkey PRIMARY KEY (guild_id, name); EXCEPTION WHEN duplicate_object OR duplicate_table OR invalid_table_definition THEN NULL; END $$;
DROP TABLE IF EXISTS public.pagination_messages CASCADE;
CREATE TABLE IF NOT EXISTS public.pagination_messages (
    message_id bigint NOT NULL,
    guild_id bigint NOT NULL,
    name text NOT NULL,
    current_page integer NOT NULL DEFAULT 1
);
DO $$ BEGIN ALTER TABLE public.pagination_messages ADD CONSTRAINT pagination_messages_pkey PRIMARY KEY (message_id); EXCEPTION WHEN duplicate_object OR duplicate_table OR invalid_table_definition THEN NULL; END $$;
DROP TABLE IF EXISTS public.pagination_pages CASCADE;
CREATE TABLE IF NOT EXISTS public.pagination_pages (
    guild_id bigint NOT NULL,
    name text NOT NULL,
    page_number integer NOT NULL,
    embed_code text NOT NULL
);
DO $$ BEGIN ALTER TABLE public.pagination_pages ADD CONSTRAINT pagination_pages_guild_id_name_fkey FOREIGN KEY (guild_id, name) REFERENCES pagination(guild_id, name) ON DELETE CASCADE; EXCEPTION WHEN duplicate_object OR duplicate_table OR invalid_table_definition THEN NULL; END $$;
DO $$ BEGIN ALTER TABLE public.pagination_pages ADD CONSTRAINT pagination_pages_pkey PRIMARY KEY (guild_id, name, page_number); EXCEPTION WHEN duplicate_object OR duplicate_table OR invalid_table_definition THEN NULL; END $$;
DROP TABLE IF EXISTS public.reaction_roles CASCADE;
CREATE TABLE IF NOT EXISTS public.reaction_roles (
    guild_id bigint NOT NULL,
    channel_id bigint NOT NULL,
    message_id bigint NOT NULL,
    emoji text NOT NULL,
    role_id bigint NOT NULL
);
DO $$ BEGIN ALTER TABLE public.reaction_roles ADD CONSTRAINT reaction_roles_pkey PRIMARY KEY (guild_id, message_id, emoji); EXCEPTION WHEN duplicate_object OR duplicate_table OR invalid_table_definition THEN NULL; END $$;

-- from slug 2026_05_02_tag_rebuild.sql
DROP TABLE IF EXISTS public.tag_rewards CASCADE;
CREATE TABLE IF NOT EXISTS public.tag_config (
    guild_id           BIGINT  PRIMARY KEY,
    enabled            BOOLEAN NOT NULL DEFAULT TRUE,
    channel_id         BIGINT,
    message_enabled    BOOLEAN NOT NULL DEFAULT FALSE,
    message            TEXT,
    message_channel_id BIGINT,
    revoke_enabled     BOOLEAN NOT NULL DEFAULT FALSE,
    revoke_message     TEXT,
    revoke_channel_id  BIGINT
);
CREATE TABLE IF NOT EXISTS public.tag_rewards (
    guild_id BIGINT NOT NULL,
    role_id  BIGINT NOT NULL,
    PRIMARY KEY (guild_id, role_id)
);
CREATE TABLE IF NOT EXISTS public.tag_members (
    guild_id BIGINT NOT NULL,
    user_id  BIGINT NOT NULL,
    PRIMARY KEY (guild_id, user_id)
);
CREATE TABLE IF NOT EXISTS public.tag_ignore (
    guild_id BIGINT NOT NULL,
    user_id  BIGINT NOT NULL,
    PRIMARY KEY (guild_id, user_id)
);
CREATE TABLE IF NOT EXISTS public.tag_ignore_roles (
    guild_id BIGINT NOT NULL,
    role_id  BIGINT NOT NULL,
    PRIMARY KEY (guild_id, role_id)
);

-- from slug 2026_05_06_premium_t3.sql
ALTER TABLE public.guild_donor
    ADD COLUMN IF NOT EXISTS accent_color  INTEGER,
    ADD COLUMN IF NOT EXISTS currency_name TEXT;

-- from slug 2026_05_06_premium_tiers.sql
ALTER TABLE public.guild_donor
    ADD COLUMN IF NOT EXISTS sponsor_user_id BIGINT,
    ADD COLUMN IF NOT EXISTS tier            SMALLINT NOT NULL DEFAULT 1,
    ADD COLUMN IF NOT EXISTS slotted_at      TIMESTAMPTZ NOT NULL DEFAULT NOW();
CREATE INDEX IF NOT EXISTS guild_donor_sponsor_idx
    ON public.guild_donor (sponsor_user_id);

-- from slug 2026_05_15_backups.sql
CREATE TABLE IF NOT EXISTS backups.backups (
    id           BIGSERIAL PRIMARY KEY,
    guild_id     BIGINT      NOT NULL,
    creator_id   BIGINT      NOT NULL,
    name         TEXT        NOT NULL,
    is_auto      BOOLEAN     NOT NULL DEFAULT FALSE,
    components   TEXT[]      NOT NULL,
    payload      JSONB       NOT NULL,
    size_bytes   INTEGER     NOT NULL,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_backups_guild_user_created
    ON backups.backups (guild_id, creator_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_backups_guild_auto_created
    ON backups.backups (guild_id, is_auto, created_at DESC);
CREATE TABLE IF NOT EXISTS backups.settings (
    guild_id         BIGINT      PRIMARY KEY,
    auto_enabled     BOOLEAN     NOT NULL DEFAULT FALSE,
    auto_components  TEXT[]      NOT NULL DEFAULT ARRAY['roles','channels','categories','overwrites','settings'],
    last_auto_at     TIMESTAMPTZ
);

-- from slug 2026_05_15_backups_short_id.sql
ALTER TABLE backups.backups
    ADD COLUMN IF NOT EXISTS short_id TEXT;
ALTER TABLE backups.backups
    ALTER COLUMN short_id SET NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS idx_backups_short_id
    ON backups.backups (short_id);

-- from slug 2026_05_15_dashboard_embeds.sql
CREATE TABLE IF NOT EXISTS dashboard.embeds (
    id          BIGSERIAL   PRIMARY KEY,
    guild_id    BIGINT      NOT NULL,
    name        TEXT        NOT NULL,
    kind        TEXT        NOT NULL CHECK (kind IN ('embed', 'cv2')),
    payload     JSONB       NOT NULL,
    created_by  BIGINT      NOT NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (guild_id, name)
);
CREATE INDEX IF NOT EXISTS idx_dashboard_embeds_guild
    ON dashboard.embeds (guild_id, updated_at DESC);

-- from slug 2026_05_16_button_messages_ephemeral.sql
ALTER TABLE public.button_messages
    ADD COLUMN IF NOT EXISTS ephemeral BOOLEAN NOT NULL DEFAULT TRUE;
CREATE INDEX IF NOT EXISTS idx_button_messages_msg ON public.button_messages (guild_id, channel_id, message_id);

-- from slug 2026_05_16_counters_extra.sql
ALTER TABLE public.counters
    ADD COLUMN IF NOT EXISTS name TEXT,
    ADD COLUMN IF NOT EXISTS compact BOOLEAN NOT NULL DEFAULT FALSE;

-- from slug 2026_05_16_giveaway_extras.sql
ALTER TABLE public.giveaways
    ADD COLUMN IF NOT EXISTS name TEXT,
    ADD COLUMN IF NOT EXISTS button_label TEXT,
    ADD COLUMN IF NOT EXISTS button_style TEXT,
    ADD COLUMN IF NOT EXISTS button_emoji TEXT,
    ADD COLUMN IF NOT EXISTS req_role_ids BIGINT[],
    ADD COLUMN IF NOT EXISTS req_ignore_role_ids BIGINT[],
    ADD COLUMN IF NOT EXISTS bonus_role_ids BIGINT[],
    ADD COLUMN IF NOT EXISTS bonus_role_multipliers INT[],
    ADD COLUMN IF NOT EXISTS stack_bonus BOOLEAN NOT NULL DEFAULT TRUE,
    ADD COLUMN IF NOT EXISTS require_all_roles BOOLEAN NOT NULL DEFAULT FALSE,
    ADD COLUMN IF NOT EXISTS req_voice_minutes INT,
    ADD COLUMN IF NOT EXISTS req_account_age_days INT,
    ADD COLUMN IF NOT EXISTS req_server_days INT,
    ADD COLUMN IF NOT EXISTS embed_initial TEXT,
    ADD COLUMN IF NOT EXISTS embed_winners TEXT;

-- from slug 2026_05_16_giveaway_templates_and_embed.sql
ALTER TABLE public.giveaways
    ADD COLUMN IF NOT EXISTS is_template BOOLEAN NOT NULL DEFAULT FALSE,
    ADD COLUMN IF NOT EXISTS embed_footer TEXT,
    ADD COLUMN IF NOT EXISTS embed_thumbnail TEXT,
    ADD COLUMN IF NOT EXISTS embed_author TEXT,
    ADD COLUMN IF NOT EXISTS embed_author_icon TEXT,
    ADD COLUMN IF NOT EXISTS embed_description TEXT;
CREATE INDEX IF NOT EXISTS idx_giveaways_is_template ON public.giveaways (guild_id, is_template);

-- from slug 2026_05_16_responders_overhaul.sql
ALTER TABLE public.autoresponders
    ADD COLUMN IF NOT EXISTS name TEXT,
    ADD COLUMN IF NOT EXISTS enabled BOOLEAN NOT NULL DEFAULT TRUE,
    ADD COLUMN IF NOT EXISTS match_mode TEXT NOT NULL DEFAULT 'exact',
    ADD COLUMN IF NOT EXISTS case_sensitive BOOLEAN NOT NULL DEFAULT FALSE,
    ADD COLUMN IF NOT EXISTS delete_trigger BOOLEAN NOT NULL DEFAULT FALSE,
    ADD COLUMN IF NOT EXISTS mention_author BOOLEAN NOT NULL DEFAULT FALSE,
    ADD COLUMN IF NOT EXISTS cooldown_seconds INTEGER NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS use_embed BOOLEAN NOT NULL DEFAULT FALSE,
    ADD COLUMN IF NOT EXISTS embed_title TEXT,
    ADD COLUMN IF NOT EXISTS embed_description TEXT,
    ADD COLUMN IF NOT EXISTS embed_color INTEGER,
    ADD COLUMN IF NOT EXISTS embed_author TEXT,
    ADD COLUMN IF NOT EXISTS embed_author_icon TEXT,
    ADD COLUMN IF NOT EXISTS embed_footer TEXT,
    ADD COLUMN IF NOT EXISTS embed_footer_icon TEXT,
    ADD COLUMN IF NOT EXISTS embed_thumbnail TEXT,
    ADD COLUMN IF NOT EXISTS embed_image TEXT,
    ADD COLUMN IF NOT EXISTS embed_template TEXT,
    ADD COLUMN IF NOT EXISTS reactions TEXT[] NOT NULL DEFAULT '{}',
    ADD COLUMN IF NOT EXISTS buttons JSONB NOT NULL DEFAULT '[]'::jsonb,
    ADD COLUMN IF NOT EXISTS allowed_channels BIGINT[] NOT NULL DEFAULT '{}',
    ADD COLUMN IF NOT EXISTS ignored_channels BIGINT[] NOT NULL DEFAULT '{}',
    ADD COLUMN IF NOT EXISTS allowed_roles BIGINT[] NOT NULL DEFAULT '{}',
    ADD COLUMN IF NOT EXISTS ignored_roles BIGINT[] NOT NULL DEFAULT '{}',
    ADD COLUMN IF NOT EXISTS require_attachment BOOLEAN NOT NULL DEFAULT FALSE,
    ADD COLUMN IF NOT EXISTS max_uses INTEGER,
    ADD COLUMN IF NOT EXISTS uses_count INTEGER NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW();
CREATE INDEX IF NOT EXISTS idx_autoresponders_guild_enabled ON public.autoresponders (guild_id, enabled);
ALTER TABLE public.autoreact
    ADD COLUMN IF NOT EXISTS name TEXT,
    ADD COLUMN IF NOT EXISTS enabled BOOLEAN NOT NULL DEFAULT TRUE,
    ADD COLUMN IF NOT EXISTS match_mode TEXT NOT NULL DEFAULT 'contains',
    ADD COLUMN IF NOT EXISTS case_sensitive BOOLEAN NOT NULL DEFAULT FALSE,
    ADD COLUMN IF NOT EXISTS cooldown_seconds INTEGER NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS allowed_channels BIGINT[] NOT NULL DEFAULT '{}',
    ADD COLUMN IF NOT EXISTS ignored_channels BIGINT[] NOT NULL DEFAULT '{}',
    ADD COLUMN IF NOT EXISTS allowed_roles BIGINT[] NOT NULL DEFAULT '{}',
    ADD COLUMN IF NOT EXISTS ignored_roles BIGINT[] NOT NULL DEFAULT '{}',
    ADD COLUMN IF NOT EXISTS created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW();
CREATE INDEX IF NOT EXISTS idx_autoreact_guild_enabled ON public.autoreact (guild_id, enabled);
ALTER TABLE public.timers
    ADD COLUMN IF NOT EXISTS name TEXT,
    ADD COLUMN IF NOT EXISTS enabled BOOLEAN NOT NULL DEFAULT TRUE,
    ADD COLUMN IF NOT EXISTS use_embed BOOLEAN NOT NULL DEFAULT FALSE,
    ADD COLUMN IF NOT EXISTS embed_title TEXT,
    ADD COLUMN IF NOT EXISTS embed_description TEXT,
    ADD COLUMN IF NOT EXISTS embed_color INTEGER,
    ADD COLUMN IF NOT EXISTS embed_author TEXT,
    ADD COLUMN IF NOT EXISTS embed_author_icon TEXT,
    ADD COLUMN IF NOT EXISTS embed_footer TEXT,
    ADD COLUMN IF NOT EXISTS embed_footer_icon TEXT,
    ADD COLUMN IF NOT EXISTS embed_thumbnail TEXT,
    ADD COLUMN IF NOT EXISTS embed_image TEXT,
    ADD COLUMN IF NOT EXISTS embed_template TEXT,
    ADD COLUMN IF NOT EXISTS delete_previous BOOLEAN NOT NULL DEFAULT FALSE,
    ADD COLUMN IF NOT EXISTS last_message_id BIGINT,
    ADD COLUMN IF NOT EXISTS start_at TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS end_at TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS max_runs INTEGER,
    ADD COLUMN IF NOT EXISTS run_count INTEGER NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW();
CREATE INDEX IF NOT EXISTS idx_timers_guild_enabled ON public.timers (guild_id, enabled);
ALTER TABLE public.button_messages
    ADD COLUMN IF NOT EXISTS name TEXT,
    ADD COLUMN IF NOT EXISTS enabled BOOLEAN NOT NULL DEFAULT TRUE,
    ADD COLUMN IF NOT EXISTS created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW();
CREATE INDEX IF NOT EXISTS idx_button_messages_guild ON public.button_messages (guild_id);
CREATE TABLE IF NOT EXISTS public.autoresponder_cooldowns (
    guild_id    BIGINT NOT NULL,
    ar_id       BIGINT NOT NULL,
    user_id     BIGINT NOT NULL,
    last_fired  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (guild_id, ar_id, user_id)
);
CREATE INDEX IF NOT EXISTS idx_ar_cooldowns_last_fired ON public.autoresponder_cooldowns (last_fired);
CREATE TABLE IF NOT EXISTS public.autoreact_cooldowns (
    guild_id    BIGINT NOT NULL,
    ar_id       BIGINT NOT NULL,
    user_id     BIGINT NOT NULL,
    last_fired  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (guild_id, ar_id, user_id)
);
CREATE INDEX IF NOT EXISTS idx_areact_cooldowns_last_fired ON public.autoreact_cooldowns (last_fired);

-- from slug 2026_05_16_starboards_v2.sql
CREATE TABLE IF NOT EXISTS public.starboards (
    id          BIGSERIAL PRIMARY KEY,
    guild_id    BIGINT  NOT NULL,
    name        TEXT    NOT NULL,
    channel_id  BIGINT  NOT NULL,
    emojis      TEXT[]  NOT NULL DEFAULT '{}',
    threshold   INTEGER NOT NULL DEFAULT 3,
    enabled     BOOLEAN NOT NULL DEFAULT TRUE,
    self_star   BOOLEAN NOT NULL DEFAULT FALSE,
    color       INTEGER,
    channel_mode TEXT NOT NULL DEFAULT 'block' CHECK (channel_mode IN ('allow', 'block')),
    role_mode    TEXT NOT NULL DEFAULT 'block' CHECK (role_mode IN ('allow', 'block')),
    user_mode    TEXT NOT NULL DEFAULT 'block' CHECK (user_mode IN ('allow', 'block')),
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_starboards_guild ON public.starboards (guild_id);
CREATE INDEX IF NOT EXISTS idx_starboards_emojis ON public.starboards USING GIN (emojis);
CREATE TABLE IF NOT EXISTS public.starboard_exceptions (
    board_id  BIGINT NOT NULL REFERENCES public.starboards(id) ON DELETE CASCADE,
    kind      TEXT   NOT NULL CHECK (kind IN ('channel', 'role', 'user')),
    target_id BIGINT NOT NULL,
    PRIMARY KEY (board_id, kind, target_id)
);
CREATE INDEX IF NOT EXISTS idx_starboard_exceptions_board ON public.starboard_exceptions (board_id);
ALTER TABLE public.starboard_entries
    ADD COLUMN IF NOT EXISTS board_id BIGINT;
CREATE INDEX IF NOT EXISTS idx_starboard_entries_board ON public.starboard_entries (board_id);

-- from slug 2026_05_22_tickets_open_transcript.sql
ALTER TABLE tickets.open ADD COLUMN IF NOT EXISTS transcript_url text;

-- from slug 2026_05_22_tickets_phase1.sql
ALTER TABLE tickets.panel_configs
    ADD COLUMN IF NOT EXISTS channel_id         bigint,
    ADD COLUMN IF NOT EXISTS message_id         bigint,
    ADD COLUMN IF NOT EXISTS mode               text    NOT NULL DEFAULT 'button',
    ADD COLUMN IF NOT EXISTS claims_enabled     boolean NOT NULL DEFAULT false,
    ADD COLUMN IF NOT EXISTS delete_delay_secs  integer NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS max_open           integer,
    ADD COLUMN IF NOT EXISTS auto_pin           boolean NOT NULL DEFAULT true,
    ADD COLUMN IF NOT EXISTS default_category_id  bigint,
    ADD COLUMN IF NOT EXISTS overflow_category_id bigint,
    ADD COLUMN IF NOT EXISTS channel_name_format  text NOT NULL DEFAULT 'username',
    ADD COLUMN IF NOT EXISTS case_padding          integer NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS dropdown_placeholder  text,
    ADD COLUMN IF NOT EXISTS panel_message         text,
    ADD COLUMN IF NOT EXISTS log_channel_id        bigint,
    ADD COLUMN IF NOT EXISTS log_message           text,
    ADD COLUMN IF NOT EXISTS auto_delete_after_close_secs integer;
ALTER TABLE tickets.topics
    ADD COLUMN IF NOT EXISTS panel_id          integer REFERENCES tickets.panel_configs(id) ON DELETE SET NULL,
    ADD COLUMN IF NOT EXISTS disabled          boolean NOT NULL DEFAULT false,
    ADD COLUMN IF NOT EXISTS style             text    DEFAULT 'primary',
    ADD COLUMN IF NOT EXISTS greeting_message  text,
    ADD COLUMN IF NOT EXISTS greeting_dm       text,
    ADD COLUMN IF NOT EXISTS claim_message     text,
    ADD COLUMN IF NOT EXISTS move_message      text,
    ADD COLUMN IF NOT EXISTS close_message     text,
    ADD COLUMN IF NOT EXISTS close_dm          text,
    ADD COLUMN IF NOT EXISTS reopen_message    text,
    ADD COLUMN IF NOT EXISTS reopen_dm         text,
    ADD COLUMN IF NOT EXISTS inactivity_message      text,
    ADD COLUMN IF NOT EXISTS auto_close_message      text,
    ADD COLUMN IF NOT EXISTS auto_delete_message     text,
    ADD COLUMN IF NOT EXISTS required_roles_message  text,
    ADD COLUMN IF NOT EXISTS inactivity_secs        integer,
    ADD COLUMN IF NOT EXISTS inactivity_do_once     boolean NOT NULL DEFAULT false,
    ADD COLUMN IF NOT EXISTS auto_close_secs        integer,
    ADD COLUMN IF NOT EXISTS auto_close_do_once     boolean NOT NULL DEFAULT false,
    ADD COLUMN IF NOT EXISTS auto_delete_after_close_secs integer,
    ADD COLUMN IF NOT EXISTS required_role_ids       bigint[] NOT NULL DEFAULT '{}',
    ADD COLUMN IF NOT EXISTS require_all_roles        boolean NOT NULL DEFAULT false,
    ADD COLUMN IF NOT EXISTS creator_can_close        boolean NOT NULL DEFAULT true,
    ADD COLUMN IF NOT EXISTS close_on_leave           boolean NOT NULL DEFAULT false,
    ADD COLUMN IF NOT EXISTS keep_creator_visible     boolean NOT NULL DEFAULT false,
    ADD COLUMN IF NOT EXISTS auto_close_starts_auto_delete boolean NOT NULL DEFAULT false,
    ADD COLUMN IF NOT EXISTS keep_staff_visible_on_claim  boolean NOT NULL DEFAULT false,
    ADD COLUMN IF NOT EXISTS staff_can_speak_on_claim     boolean NOT NULL DEFAULT false,
    ADD COLUMN IF NOT EXISTS allow_claim_takeovers        boolean NOT NULL DEFAULT false,
    ADD COLUMN IF NOT EXISTS trainee_role_ids    bigint[] NOT NULL DEFAULT '{}',
    ADD COLUMN IF NOT EXISTS trainees_can_claim  boolean NOT NULL DEFAULT false,
    ADD COLUMN IF NOT EXISTS trainees_can_close  boolean NOT NULL DEFAULT false,
    ADD COLUMN IF NOT EXISTS trainees_can_speak  boolean NOT NULL DEFAULT false,
    ADD COLUMN IF NOT EXISTS channel_name_format_override text,
    ADD COLUMN IF NOT EXISTS claim_rename_template         text,
    ADD COLUMN IF NOT EXISTS close_rename_template         text,
    ADD COLUMN IF NOT EXISTS close_category_id             bigint,
    ADD COLUMN IF NOT EXISTS claim_reason_popup   boolean NOT NULL DEFAULT true,
    ADD COLUMN IF NOT EXISTS close_reason_popup   boolean NOT NULL DEFAULT true,
    ADD COLUMN IF NOT EXISTS reopen_reason_popup  boolean NOT NULL DEFAULT true,
    ADD COLUMN IF NOT EXISTS delete_reason_popup  boolean NOT NULL DEFAULT true;
CREATE TABLE IF NOT EXISTS tickets.forms (
    id         serial  PRIMARY KEY,
    guild_id   bigint  NOT NULL,
    name       text    NOT NULL,
    title      text,
    filtering_enabled boolean NOT NULL DEFAULT false,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_forms_guild ON tickets.forms (guild_id);
ALTER TABLE tickets.topics
    ADD COLUMN IF NOT EXISTS form_id integer REFERENCES tickets.forms(id) ON DELETE SET NULL;
ALTER TABLE tickets.open ADD COLUMN IF NOT EXISTS auto_closed boolean NOT NULL DEFAULT false;
ALTER TABLE tickets.open ADD COLUMN IF NOT EXISTS last_inactivity_notice_at timestamptz;

-- from slug 2026_05_22_tickets_settings.sql
ALTER TABLE tickets.topics
    ADD COLUMN IF NOT EXISTS claim_category_id bigint;
ALTER TABLE tickets.panel_configs
    ADD COLUMN IF NOT EXISTS topic_ids bigint[] NOT NULL DEFAULT '{}';

-- from slug 2026_05_23_bind_categories.sql
ALTER TABLE public.binds ADD COLUMN IF NOT EXISTS category TEXT NOT NULL DEFAULT '';
ALTER TABLE public.binds DROP CONSTRAINT IF EXISTS binds_pkey;
DO $$ BEGIN ALTER TABLE public.binds ADD CONSTRAINT binds_pkey PRIMARY KEY (guild_id, category, name); EXCEPTION WHEN duplicate_object OR duplicate_table OR invalid_table_definition THEN NULL; END $$;
CREATE INDEX IF NOT EXISTS idx_binds_category ON public.binds (guild_id, category);
CREATE TABLE IF NOT EXISTS public.bind_category_managers (
    guild_id BIGINT NOT NULL,
    category TEXT NOT NULL,
    role_id  BIGINT NOT NULL,
    PRIMARY KEY (guild_id, category)
);

-- from slug 2026_05_23_restricted_commands.sql
CREATE TABLE IF NOT EXISTS public.restricted_commands (
    guild_id     BIGINT NOT NULL,
    command_name TEXT NOT NULL,
    role_id      BIGINT NOT NULL,
    PRIMARY KEY (guild_id, command_name, role_id)
);
CREATE INDEX IF NOT EXISTS idx_restricted_commands_guild ON public.restricted_commands (guild_id);

-- from slug 2026_05_28_tickets_missing_columns.sql
ALTER TABLE tickets.open
    ADD COLUMN IF NOT EXISTS closed_automatically BOOLEAN     NOT NULL DEFAULT FALSE,
    ADD COLUMN IF NOT EXISTS close_reason         TEXT,
    ADD COLUMN IF NOT EXISTS claim_reason         TEXT,
    ADD COLUMN IF NOT EXISTS reopen_reason        TEXT,
    ADD COLUMN IF NOT EXISTS delete_reason        TEXT,
    ADD COLUMN IF NOT EXISTS move_reason          TEXT,
    ADD COLUMN IF NOT EXISTS reopened_at          TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS claimed_at           TIMESTAMPTZ;
ALTER TABLE tickets.topics
    ADD COLUMN IF NOT EXISTS panel_id                        INTEGER REFERENCES tickets.panel_configs(id) ON DELETE SET NULL,
    ADD COLUMN IF NOT EXISTS disabled                        BOOLEAN NOT NULL DEFAULT FALSE,
    ADD COLUMN IF NOT EXISTS style                           TEXT    DEFAULT 'primary',
    ADD COLUMN IF NOT EXISTS greeting_message                TEXT,
    ADD COLUMN IF NOT EXISTS greeting_dm                     TEXT,
    ADD COLUMN IF NOT EXISTS claim_message                   TEXT,
    ADD COLUMN IF NOT EXISTS move_message                    TEXT,
    ADD COLUMN IF NOT EXISTS close_message                   TEXT,
    ADD COLUMN IF NOT EXISTS close_dm                        TEXT,
    ADD COLUMN IF NOT EXISTS reopen_message                  TEXT,
    ADD COLUMN IF NOT EXISTS reopen_dm                       TEXT,
    ADD COLUMN IF NOT EXISTS inactivity_message              TEXT,
    ADD COLUMN IF NOT EXISTS auto_close_message              TEXT,
    ADD COLUMN IF NOT EXISTS auto_delete_message             TEXT,
    ADD COLUMN IF NOT EXISTS required_roles_message          TEXT,
    ADD COLUMN IF NOT EXISTS inactivity_secs                 INTEGER,
    ADD COLUMN IF NOT EXISTS inactivity_do_once              BOOLEAN NOT NULL DEFAULT FALSE,
    ADD COLUMN IF NOT EXISTS auto_close_secs                 INTEGER,
    ADD COLUMN IF NOT EXISTS auto_close_do_once              BOOLEAN NOT NULL DEFAULT FALSE,
    ADD COLUMN IF NOT EXISTS auto_delete_after_close_secs    INTEGER,
    ADD COLUMN IF NOT EXISTS required_role_ids               BIGINT[] NOT NULL DEFAULT '{}',
    ADD COLUMN IF NOT EXISTS require_all_roles               BOOLEAN NOT NULL DEFAULT FALSE,
    ADD COLUMN IF NOT EXISTS creator_can_close               BOOLEAN NOT NULL DEFAULT TRUE,
    ADD COLUMN IF NOT EXISTS close_on_leave                  BOOLEAN NOT NULL DEFAULT FALSE,
    ADD COLUMN IF NOT EXISTS keep_creator_visible            BOOLEAN NOT NULL DEFAULT FALSE,
    ADD COLUMN IF NOT EXISTS auto_close_starts_auto_delete   BOOLEAN NOT NULL DEFAULT FALSE,
    ADD COLUMN IF NOT EXISTS keep_staff_visible_on_claim     BOOLEAN NOT NULL DEFAULT FALSE,
    ADD COLUMN IF NOT EXISTS staff_can_speak_on_claim        BOOLEAN NOT NULL DEFAULT FALSE,
    ADD COLUMN IF NOT EXISTS allow_claim_takeovers           BOOLEAN NOT NULL DEFAULT FALSE,
    ADD COLUMN IF NOT EXISTS trainee_role_ids                BIGINT[] NOT NULL DEFAULT '{}',
    ADD COLUMN IF NOT EXISTS trainees_can_claim              BOOLEAN NOT NULL DEFAULT FALSE,
    ADD COLUMN IF NOT EXISTS trainees_can_close              BOOLEAN NOT NULL DEFAULT FALSE,
    ADD COLUMN IF NOT EXISTS trainees_can_speak              BOOLEAN NOT NULL DEFAULT FALSE,
    ADD COLUMN IF NOT EXISTS channel_name_format_override    TEXT,
    ADD COLUMN IF NOT EXISTS claim_rename_template           TEXT,
    ADD COLUMN IF NOT EXISTS close_rename_template           TEXT,
    ADD COLUMN IF NOT EXISTS close_category_id               BIGINT,
    ADD COLUMN IF NOT EXISTS claim_reason_popup              BOOLEAN NOT NULL DEFAULT TRUE,
    ADD COLUMN IF NOT EXISTS close_reason_popup              BOOLEAN NOT NULL DEFAULT TRUE,
    ADD COLUMN IF NOT EXISTS reopen_reason_popup             BOOLEAN NOT NULL DEFAULT TRUE,
    ADD COLUMN IF NOT EXISTS delete_reason_popup             BOOLEAN NOT NULL DEFAULT TRUE,
    ADD COLUMN IF NOT EXISTS form_id                         INTEGER REFERENCES tickets.forms(id) ON DELETE SET NULL,
    ADD COLUMN IF NOT EXISTS claim_category_id               BIGINT;

-- from slug 2026_05_28_tickets_topic_hash.sql
ALTER TABLE tickets.topics
    ADD COLUMN IF NOT EXISTS hash TEXT;
ALTER TABLE tickets.topics
    ALTER COLUMN hash SET NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS idx_tickets_topics_hash
    ON tickets.topics (hash);

-- from slug 2026_05_31_tickets_behavior.sql
ALTER TABLE tickets.forms
    ADD COLUMN IF NOT EXISTS enabled BOOLEAN NOT NULL DEFAULT TRUE;

-- from slug 2026_06_22_welcome_default_sticker.sql
ALTER TABLE public.welcome_settings ALTER COLUMN embed_code DROP NOT NULL;
ALTER TABLE public.welcome_settings ADD COLUMN IF NOT EXISTS default_sticker BOOLEAN NOT NULL DEFAULT FALSE;

-- from slug 2026_07_20_voice_leveling_and_rank_cards.sql
ALTER TABLE level.config
    ADD COLUMN IF NOT EXISTS rank_card_template_id BIGINT;

-- from slug 2026_07_21_voice_xp_merge.sql
ALTER TABLE level.member
    ADD COLUMN IF NOT EXISTS voice_xp INTEGER NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS voice_level INTEGER NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS voice_total_xp INTEGER NOT NULL DEFAULT 0;

-- from slug 2026_07_24_giveaway_reaction_based.sql
ALTER TABLE public.giveaways
    ADD COLUMN IF NOT EXISTS use_reaction BOOLEAN NOT NULL DEFAULT FALSE;

-- from slug 2026_08_11_bind_logs.sql
CREATE TABLE IF NOT EXISTS public.bind_logs (
    guild_id BIGINT PRIMARY KEY,
    channel_id BIGINT NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- from slug 2026_08_20_customcommands.sql
CREATE TABLE IF NOT EXISTS customcommands.commands (
    id            SERIAL PRIMARY KEY,
    guild_id      BIGINT NOT NULL,
    name          TEXT NOT NULL,
    args_schema   JSONB NOT NULL DEFAULT '[]',
    script        TEXT NOT NULL,
    restrictions  JSONB NOT NULL DEFAULT '{}',
    cooldown_secs INTEGER,
    enabled       BOOLEAN NOT NULL DEFAULT TRUE,
    created_by    BIGINT NOT NULL,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (guild_id, name)
);
CREATE TABLE IF NOT EXISTS customcommands.history (
    id           SERIAL PRIMARY KEY,
    command_id   INTEGER NOT NULL REFERENCES customcommands.commands(id) ON DELETE CASCADE,
    script       TEXT NOT NULL,
    args_schema  JSONB NOT NULL DEFAULT '[]',
    restrictions JSONB NOT NULL DEFAULT '{}',
    saved_by     BIGINT NOT NULL,
    saved_at     TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_customcommands_history_command ON customcommands.history (command_id);

-- from slug 2026_08_20_customcommands_data.sql
CREATE TABLE IF NOT EXISTS customcommands.data (
    guild_id   BIGINT NOT NULL,
    namespace  TEXT NOT NULL,
    key        TEXT NOT NULL,
    value      TEXT NOT NULL DEFAULT '',
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (guild_id, namespace, key)
);

-- from slug 2026_08_20_pagination_created_at.sql
ALTER TABLE public.pagination ADD COLUMN IF NOT EXISTS created_at TIMESTAMPTZ NOT NULL DEFAULT NOW();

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

-- from slug 2026_08_24_streak_embed_code.sql
ALTER TABLE statistics.streak_configs ADD COLUMN IF NOT EXISTS embed_code TEXT;

-- from slug 2026_08_27_suggestions_anonymous.sql
ALTER TABLE public.suggestion_config ADD COLUMN IF NOT EXISTS anonymous BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE public.suggestions ADD COLUMN IF NOT EXISTS anonymous BOOLEAN NOT NULL DEFAULT FALSE;

-- from slug 2026_09_24_suggestions_threads.sql
ALTER TABLE public.suggestion_config ADD COLUMN IF NOT EXISTS create_thread BOOLEAN NOT NULL DEFAULT TRUE;

-- from slug 2026_11_03_autoresponder_dm.sql
ALTER TABLE public.autoresponders
    ADD COLUMN IF NOT EXISTS dm BOOLEAN NOT NULL DEFAULT FALSE;
