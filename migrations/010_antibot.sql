-- Tables for anti-bot and bot-only channels (cogs/setup).
-- Generated from slug's baseline schema plus every later slug migration that
-- touches these tables, in order (MIT, Copyright (c) 2026 slug). Statements are
-- made idempotent because slug's history re-declares objects its baseline has.



-- from slug baseline.sql
CREATE TABLE IF NOT EXISTS public.botonly_channels (
    guild_id   BIGINT NOT NULL,
    channel_id BIGINT NOT NULL,
    PRIMARY KEY (guild_id, channel_id)
);
CREATE TABLE IF NOT EXISTS public.antibot_channels (
    guild_id bigint NOT NULL,
    channel_id bigint NOT NULL
);
CREATE TABLE IF NOT EXISTS public.antibot_whitelist (
    guild_id bigint NOT NULL,
    bot_id bigint NOT NULL
);

-- from slug 2026_06_02_antibot.sql
CREATE TABLE IF NOT EXISTS public.antibot_channels (
    guild_id   BIGINT NOT NULL,
    channel_id BIGINT NOT NULL,
    PRIMARY KEY (guild_id, channel_id)
);
CREATE INDEX IF NOT EXISTS antibot_channels_guild_idx
    ON public.antibot_channels (guild_id);
CREATE TABLE IF NOT EXISTS public.antibot_whitelist (
    guild_id BIGINT NOT NULL,
    bot_id   BIGINT NOT NULL,
    PRIMARY KEY (guild_id, bot_id)
);
