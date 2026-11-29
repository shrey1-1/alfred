-- Roles a member had when they left, for `role restore` (kept 24 hours, like slug).
CREATE TABLE role_restore (
    guild_id BIGINT      NOT NULL,
    user_id  BIGINT      NOT NULL,
    roles    BIGINT[]    NOT NULL,
    saved_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (guild_id, user_id)
);
