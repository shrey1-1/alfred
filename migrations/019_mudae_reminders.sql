-- remind mudae (cogs/mudae): who wants Mudae pings and where, plus each pending timer.
CREATE TABLE IF NOT EXISTS public.mudae_subs (
    guild_id BIGINT NOT NULL,
    user_id BIGINT NOT NULL,
    channel_id BIGINT NOT NULL,
    PRIMARY KEY (guild_id, user_id)
);
CREATE TABLE IF NOT EXISTS public.mudae_timers (
    guild_id BIGINT NOT NULL,
    user_id BIGINT NOT NULL,
    kind TEXT NOT NULL,
    due_at TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (guild_id, user_id, kind),
    FOREIGN KEY (guild_id, user_id) REFERENCES public.mudae_subs ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS mudae_timers_due ON public.mudae_timers (due_at);
