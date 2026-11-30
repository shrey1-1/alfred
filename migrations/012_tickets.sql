-- Tables for tickets and applications (cogs/setup).
-- Generated from slug's baseline schema plus every later slug migration that
-- touches these tables, in order (MIT, Copyright (c) 2026 slug). Statements are
-- made idempotent because slug's history re-declares objects its baseline has.

CREATE SCHEMA IF NOT EXISTS applications;
CREATE SCHEMA IF NOT EXISTS tickets;


-- from slug baseline.sql
CREATE TABLE IF NOT EXISTS applications.forms (
    id                SERIAL      PRIMARY KEY,
    guild_id          BIGINT      NOT NULL,
    name              TEXT        NOT NULL,
    title             TEXT,
    description       TEXT,
    review_channel_id BIGINT,
    log_channel_id    BIGINT,
    role_id           BIGINT,
    resubmit_mode     TEXT        NOT NULL DEFAULT 'unlimited',
    enabled           BOOLEAN     NOT NULL DEFAULT TRUE,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (guild_id, name)
);
CREATE INDEX IF NOT EXISTS application_forms_guild_idx ON applications.forms (guild_id);
CREATE TABLE IF NOT EXISTS applications.fields (
    id         SERIAL  PRIMARY KEY,
    form_id    INTEGER NOT NULL REFERENCES applications.forms (id) ON DELETE CASCADE,
    label      TEXT    NOT NULL,
    key        TEXT    NOT NULL,
    field_type TEXT    NOT NULL DEFAULT 'short_text',
    required   BOOLEAN NOT NULL DEFAULT FALSE,
    "position" INTEGER NOT NULL DEFAULT 0,
    config     JSONB   NOT NULL DEFAULT '{}'::jsonb
);
CREATE INDEX IF NOT EXISTS application_fields_form_idx ON applications.fields (form_id);
CREATE TABLE IF NOT EXISTS applications.submissions (
    id          SERIAL      PRIMARY KEY,
    form_id     INTEGER     NOT NULL REFERENCES applications.forms (id) ON DELETE CASCADE,
    guild_id    BIGINT      NOT NULL,
    user_id     BIGINT      NOT NULL,
    responses   JSONB       NOT NULL DEFAULT '[]'::jsonb,
    status      TEXT        NOT NULL DEFAULT 'pending',
    reviewer_id BIGINT,
    message_id  BIGINT,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    decided_at  TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS application_submissions_form_idx ON applications.submissions (form_id);
CREATE INDEX IF NOT EXISTS application_submissions_user_idx ON applications.submissions (guild_id, user_id);
CREATE INDEX IF NOT EXISTS application_submissions_status_idx ON applications.submissions (status);
CREATE TABLE IF NOT EXISTS tickets.config (
    guild_id            BIGINT PRIMARY KEY,
    enabled             BOOLEAN NOT NULL DEFAULT FALSE,
    category_id         BIGINT,
    closed_category_id  BIGINT,
    log_channel_id      BIGINT,
    support_role_ids    BIGINT[] NOT NULL DEFAULT '{}',
    ticket_count        INT NOT NULL DEFAULT 0,
    counting_enabled    BOOLEAN NOT NULL DEFAULT TRUE,
    limit_per_user      INT NOT NULL DEFAULT 1,
    claiming_enabled    BOOLEAN NOT NULL DEFAULT FALSE,
    claiming_public     BOOLEAN NOT NULL DEFAULT TRUE,
    owner_role_id       BIGINT,
    inactivity_hours    INT,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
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
CREATE TABLE IF NOT EXISTS tickets.topic_modals (
    id          SERIAL PRIMARY KEY,
    topic_id    INT NOT NULL REFERENCES tickets.topics(id) ON DELETE CASCADE,
    name        TEXT NOT NULL,
    description TEXT,
    field_type  TEXT NOT NULL DEFAULT 'short_text',
    options     JSONB,
    enabled     BOOLEAN NOT NULL DEFAULT TRUE,
    UNIQUE(topic_id, name)
);
CREATE TABLE IF NOT EXISTS tickets.topic_support_roles (
    topic_id    INT NOT NULL REFERENCES tickets.topics(id) ON DELETE CASCADE,
    role_id     BIGINT NOT NULL,
    PRIMARY KEY (topic_id, role_id)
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
CREATE TABLE IF NOT EXISTS tickets.blacklist (
    guild_id    BIGINT NOT NULL,
    user_id     BIGINT NOT NULL,
    reason      TEXT,
    added_by    BIGINT NOT NULL,
    added_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (guild_id, user_id)
);
CREATE TABLE IF NOT EXISTS tickets.admins (
    guild_id    BIGINT NOT NULL,
    user_id     BIGINT NOT NULL,
    PRIMARY KEY (guild_id, user_id)
);
CREATE TABLE IF NOT EXISTS tickets.panels (
    id          SERIAL PRIMARY KEY,
    guild_id    BIGINT NOT NULL,
    channel_id  BIGINT NOT NULL,
    message_id  BIGINT,
    code        TEXT NOT NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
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
ALTER TABLE tickets.panels ADD COLUMN IF NOT EXISTS items JSONB;
ALTER TABLE tickets.topics
ADD COLUMN IF NOT EXISTS naming_pattern TEXT,
ADD COLUMN IF NOT EXISTS closed_category_id BIGINT,
ADD COLUMN IF NOT EXISTS claim_effect TEXT DEFAULT 'none',
ADD COLUMN IF NOT EXISTS close_permission TEXT DEFAULT 'support',
ADD COLUMN IF NOT EXISTS delete_permission TEXT DEFAULT 'support',
ADD COLUMN IF NOT EXISTS action_buttons JSONB,
ADD COLUMN IF NOT EXISTS show_form_answers BOOLEAN NOT NULL DEFAULT TRUE,
ADD COLUMN IF NOT EXISTS admin_role_ids BIGINT[] DEFAULT '{}';
ALTER TABLE tickets.panels ADD COLUMN IF NOT EXISTS max_open SMALLINT;
ALTER TABLE tickets.panels ADD COLUMN IF NOT EXISTS claiming_enabled BOOLEAN;
ALTER TABLE tickets.panels ADD COLUMN IF NOT EXISTS pin_controls BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE tickets.panels ADD COLUMN IF NOT EXISTS category_id BIGINT;
ALTER TABLE tickets.topic_modals ADD COLUMN IF NOT EXISTS field_type TEXT NOT NULL DEFAULT 'short_text';
ALTER TABLE tickets.topic_modals ADD COLUMN IF NOT EXISTS options JSONB;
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
CREATE TABLE IF NOT EXISTS tickets.ratings (
    channel_id  BIGINT PRIMARY KEY,
    guild_id    BIGINT NOT NULL,
    user_id     BIGINT NOT NULL,
    stars       SMALLINT NOT NULL CHECK (stars BETWEEN 1 AND 5),
    reason      TEXT,
    rated_at    TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE TABLE IF NOT EXISTS tickets.forms (
    id serial PRIMARY KEY,
    guild_id bigint NOT NULL,
    name text NOT NULL,
    title text,
    filtering_enabled boolean DEFAULT false NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);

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
CREATE TABLE IF NOT EXISTS tickets.form_fields (
    id        serial  PRIMARY KEY,
    form_id   integer NOT NULL REFERENCES tickets.forms(id) ON DELETE CASCADE,
    label     text    NOT NULL,
    key       text    NOT NULL,
    field_type text   NOT NULL DEFAULT 'short_text',
    required  boolean NOT NULL DEFAULT false,
    position  integer NOT NULL DEFAULT 0,
    config    jsonb   NOT NULL DEFAULT '{}'::jsonb
);
CREATE INDEX IF NOT EXISTS idx_form_fields_form ON tickets.form_fields (form_id);
ALTER TABLE tickets.topics
    ADD COLUMN IF NOT EXISTS form_id integer REFERENCES tickets.forms(id) ON DELETE SET NULL;
CREATE TABLE IF NOT EXISTS tickets.profiles (
    id                    serial  PRIMARY KEY,
    guild_id              bigint  NOT NULL,
    user_id               bigint  NOT NULL,
    enabled               boolean NOT NULL DEFAULT true,
    claim_category_id     bigint,
    claim_rename_template text,
    claim_message         text,
    created_at            timestamptz NOT NULL DEFAULT now(),
    UNIQUE(guild_id, user_id)
);
CREATE INDEX IF NOT EXISTS idx_profiles_guild ON tickets.profiles (guild_id);
ALTER TABLE tickets.config
    ADD COLUMN IF NOT EXISTS profiles_enabled boolean NOT NULL DEFAULT true;
ALTER TABLE tickets.open ADD COLUMN IF NOT EXISTS auto_closed boolean NOT NULL DEFAULT false;
ALTER TABLE tickets.open ADD COLUMN IF NOT EXISTS last_inactivity_notice_at timestamptz;

-- from slug 2026_05_22_tickets_settings.sql
ALTER TABLE tickets.config
    ADD COLUMN IF NOT EXISTS max_total_tickets_enabled  boolean  NOT NULL DEFAULT false,
    ADD COLUMN IF NOT EXISTS max_total_tickets           integer           DEFAULT 5,
    ADD COLUMN IF NOT EXISTS max_per_topic_tickets_enabled boolean NOT NULL DEFAULT true,
    ADD COLUMN IF NOT EXISTS max_per_topic_tickets       integer  NOT NULL DEFAULT 1,
    ADD COLUMN IF NOT EXISTS counter_mode                text     NOT NULL DEFAULT 'global',
    ADD COLUMN IF NOT EXISTS rating_enabled              boolean  NOT NULL DEFAULT false,
    ADD COLUMN IF NOT EXISTS rating_text_feedback        boolean  NOT NULL DEFAULT false,
    ADD COLUMN IF NOT EXISTS rating_log_channel_id       bigint,
    ADD COLUMN IF NOT EXISTS dm_on_delete                boolean  NOT NULL DEFAULT false,
    ADD COLUMN IF NOT EXISTS delete_reason               text     NOT NULL DEFAULT 'none',
    ADD COLUMN IF NOT EXISTS delete_log_template         text,
    ADD COLUMN IF NOT EXISTS delete_dm_template          text,
    ADD COLUMN IF NOT EXISTS close_template              text,
    ADD COLUMN IF NOT EXISTS claim_template              text,
    ADD COLUMN IF NOT EXISTS unclaim_template            text,
    ADD COLUMN IF NOT EXISTS reopen_template             text,
    ADD COLUMN IF NOT EXISTS inactivity_notify_creator_template text,
    ADD COLUMN IF NOT EXISTS inactivity_notify_support_template text,
    ADD COLUMN IF NOT EXISTS inactivity_notify_admin_template   text,
    ADD COLUMN IF NOT EXISTS inactivity_notify_all_template     text,
    ADD COLUMN IF NOT EXISTS inactivity_close_template   text,
    ADD COLUMN IF NOT EXISTS leave_close_template        text,
    ADD COLUMN IF NOT EXISTS leave_behavior              text     NOT NULL DEFAULT 'do_nothing',
    ADD COLUMN IF NOT EXISTS rejoin_reopen               boolean  NOT NULL DEFAULT false;
ALTER TABLE tickets.topics
    ADD COLUMN IF NOT EXISTS claim_category_id bigint;
ALTER TABLE tickets.panel_configs
    ADD COLUMN IF NOT EXISTS topic_ids bigint[] NOT NULL DEFAULT '{}';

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
ALTER TABLE tickets.config
    ADD COLUMN IF NOT EXISTS delete_delay_secs INTEGER NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS cooldown_secs INTEGER NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS auto_pin BOOLEAN NOT NULL DEFAULT TRUE,
    ADD COLUMN IF NOT EXISTS staff_limit_bypass BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE tickets.forms
    ADD COLUMN IF NOT EXISTS enabled BOOLEAN NOT NULL DEFAULT TRUE;

-- from slug 2026_07_11_applications.sql
CREATE TABLE IF NOT EXISTS applications.forms (
    id                SERIAL      PRIMARY KEY,
    guild_id          BIGINT      NOT NULL,
    name              TEXT        NOT NULL,
    title             TEXT,
    description       TEXT,
    review_channel_id BIGINT,
    log_channel_id    BIGINT,
    role_id           BIGINT,
    resubmit_mode     TEXT        NOT NULL DEFAULT 'unlimited',
    enabled           BOOLEAN     NOT NULL DEFAULT TRUE,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (guild_id, name)
);
CREATE INDEX IF NOT EXISTS application_forms_guild_idx ON applications.forms (guild_id);
ALTER TABLE applications.forms ADD COLUMN IF NOT EXISTS panel_label       TEXT;
ALTER TABLE applications.forms ADD COLUMN IF NOT EXISTS panel_emoji       TEXT;
ALTER TABLE applications.forms ADD COLUMN IF NOT EXISTS panel_description TEXT;
CREATE TABLE IF NOT EXISTS applications.fields (
    id         SERIAL  PRIMARY KEY,
    form_id    INTEGER NOT NULL REFERENCES applications.forms (id) ON DELETE CASCADE,
    label      TEXT    NOT NULL,
    key        TEXT    NOT NULL,
    field_type TEXT    NOT NULL DEFAULT 'short_text',
    required   BOOLEAN NOT NULL DEFAULT FALSE,
    "position" INTEGER NOT NULL DEFAULT 0,
    config     JSONB   NOT NULL DEFAULT '{}'::jsonb
);
CREATE INDEX IF NOT EXISTS application_fields_form_idx ON applications.fields (form_id);
CREATE TABLE IF NOT EXISTS applications.submissions (
    id          SERIAL      PRIMARY KEY,
    form_id     INTEGER     NOT NULL REFERENCES applications.forms (id) ON DELETE CASCADE,
    guild_id    BIGINT      NOT NULL,
    user_id     BIGINT      NOT NULL,
    responses   JSONB       NOT NULL DEFAULT '[]'::jsonb,
    status      TEXT        NOT NULL DEFAULT 'pending',
    reviewer_id BIGINT,
    message_id  BIGINT,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    decided_at  TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS application_submissions_form_idx ON applications.submissions (form_id);
CREATE INDEX IF NOT EXISTS application_submissions_user_idx ON applications.submissions (guild_id, user_id);
CREATE INDEX IF NOT EXISTS application_submissions_status_idx ON applications.submissions (status);
CREATE TABLE IF NOT EXISTS applications.panel_config (
    guild_id BIGINT PRIMARY KEY,
    message  TEXT
);
