ALTER TABLE guild_settings ADD COLUMN appeal_channel_id BIGINT;

-- Ban appeals sent from the button in the ban DM. One appeal per ban case.
CREATE TABLE appeals (
    id          SERIAL PRIMARY KEY,
    guild_id    BIGINT      NOT NULL,
    case_id     INT         NOT NULL,
    user_id     BIGINT      NOT NULL,
    text        TEXT        NOT NULL,
    status      TEXT        NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'accepted', 'denied')),
    decided_by  BIGINT,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    decided_at  TIMESTAMPTZ,
    UNIQUE (guild_id, case_id)
);
