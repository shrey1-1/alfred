ALTER TABLE guild_settings ADD COLUMN modlog_channel_id BIGINT;

-- Every moderation action. case_id counts up per server ("case 12").
CREATE TABLE cases (
    guild_id     BIGINT      NOT NULL,
    case_id      INT         NOT NULL,
    action       TEXT        NOT NULL,
    target_id    BIGINT      NOT NULL,  -- a user, or a channel for purge/lockdown
    moderator_id BIGINT      NOT NULL,
    reason       TEXT,
    expires_at   TIMESTAMPTZ,           -- end of a temporary ban/timeout/jail
    active       BOOLEAN     NOT NULL DEFAULT true,  -- false once expired, lifted or cleared
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (guild_id, case_id)
);
CREATE INDEX cases_target ON cases (guild_id, target_id);
CREATE INDEX cases_expiring ON cases (expires_at) WHERE active AND expires_at IS NOT NULL;
