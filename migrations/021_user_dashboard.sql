-- /user dashboard (cogs/profile). History in these tables starts when this
-- migration is applied (schema_migrations.applied_at); the dashboard shows
-- earlier days as "no data", not zero.

-- Messages per member per UTC hour: peak hours and the hourly heatmap.
CREATE TABLE IF NOT EXISTS statistics.member_hourly (
    guild_id      BIGINT   NOT NULL,
    user_id       BIGINT   NOT NULL,
    date          DATE     NOT NULL,
    hour          SMALLINT NOT NULL CHECK (hour BETWEEN 0 AND 23),
    messages_sent INTEGER  NOT NULL DEFAULT 0,
    PRIMARY KEY (guild_id, user_id, date, hour)
);

-- Each member's XP at the end of each day they earned any: the XP-over-time chart.
CREATE TABLE IF NOT EXISTS level.history (
    guild_id       BIGINT  NOT NULL,
    user_id        BIGINT  NOT NULL,
    date           DATE    NOT NULL,
    total_xp       INTEGER NOT NULL,
    voice_total_xp INTEGER NOT NULL,
    PRIMARY KEY (guild_id, user_id, date)
);

-- /user customize and /user privacy; one row per user, used in every server.
CREATE TABLE IF NOT EXISTS public.user_profile (
    user_id    BIGINT PRIMARY KEY,
    accent     INTEGER CHECK (accent BETWEEN 0 AND 16777215), -- NULL: taken from the avatar
    title      TEXT CHECK (char_length(title) <= 40),
    bio        TEXT CHECK (char_length(bio) <= 120),
    private    BOOLEAN NOT NULL DEFAULT FALSE, -- only the member sees their dashboard
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
