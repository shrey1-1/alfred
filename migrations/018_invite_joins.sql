-- Which invite each member joined through (cogs/setup/listeners/logging.py), for the
-- invites command. One row per member per guild; a rejoin overwrites it.
CREATE TABLE IF NOT EXISTS public.invite_joins (
    guild_id BIGINT NOT NULL,
    member_id BIGINT NOT NULL,
    inviter_id BIGINT,
    code TEXT,
    joined_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (guild_id, member_id)
);
CREATE INDEX IF NOT EXISTS invite_joins_inviter ON public.invite_joins (guild_id, inviter_id);
