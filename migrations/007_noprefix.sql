-- Administrators who opted in to running commands without a prefix, per server.
CREATE TABLE noprefix (
    guild_id BIGINT NOT NULL,
    user_id  BIGINT NOT NULL,
    PRIMARY KEY (guild_id, user_id)
);
