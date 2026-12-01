-- Tables for economy, games, family and roleplay (cogs/economy, cogs/games, cogs/social).
-- Generated from slug's baseline schema plus every later slug migration that
-- touches these tables, in order (MIT, Copyright (c) 2026 slug). Statements are
-- made idempotent because slug's history re-declares objects its baseline has.

CREATE SCHEMA IF NOT EXISTS economy;
CREATE SCHEMA IF NOT EXISTS family;
CREATE SCHEMA IF NOT EXISTS giveaway;


-- from slug baseline.sql
CREATE TABLE IF NOT EXISTS economy.users (
    user_id         BIGINT PRIMARY KEY,
    wallet          BIGINT NOT NULL DEFAULT 1000,
    bank            BIGINT NOT NULL DEFAULT 0,
    bank_max        BIGINT NOT NULL DEFAULT 25000,
    shards          BIGINT NOT NULL DEFAULT 0,
    essence         BIGINT NOT NULL DEFAULT 0,
    xp              BIGINT NOT NULL DEFAULT 0,
    job             TEXT,
    pending_salary  BIGINT NOT NULL DEFAULT 0,
    daily_streak    INTEGER NOT NULL DEFAULT 0,
    last_daily      TIMESTAMPTZ,
    last_weekly     TIMESTAMPTZ,
    last_month      TIMESTAMPTZ,
    selected_title  TEXT,
    last_vote       TIMESTAMPTZ,
    last_vote_claim TIMESTAMPTZ,
    vote_keys       INT NOT NULL DEFAULT 0,
    last_earn_at    TIMESTAMPTZ,
    streak_count    INT NOT NULL DEFAULT 0,
    last_robbed_at  TIMESTAMPTZ,
    jailed_until    TIMESTAMPTZ,
    bail_amount     BIGINT NOT NULL DEFAULT 0,
    jail_reason     TEXT,
    created_at      TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_users_jailed ON economy.users (jailed_until) WHERE jailed_until IS NOT NULL;
CREATE TABLE IF NOT EXISTS economy.cooldowns (
    user_id  BIGINT NOT NULL,
    command  TEXT NOT NULL,
    used_at  DOUBLE PRECISION NOT NULL,
    PRIMARY KEY (user_id, command)
);
CREATE TABLE IF NOT EXISTS economy.inventory (
    user_id  BIGINT NOT NULL,
    item_id  TEXT NOT NULL,
    quantity INTEGER NOT NULL DEFAULT 1,
    PRIMARY KEY (user_id, item_id)
);
CREATE TABLE IF NOT EXISTS economy.active_boosts (
    id          BIGSERIAL PRIMARY KEY,
    user_id     BIGINT NOT NULL,
    boost_type  TEXT NOT NULL,
    boost_value DOUBLE PRECISION NOT NULL DEFAULT 1.0,
    expires_at  TIMESTAMPTZ NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_boosts_user ON economy.active_boosts (user_id);
CREATE TABLE IF NOT EXISTS economy.transactions (
    id          BIGSERIAL PRIMARY KEY,
    user_id     BIGINT NOT NULL,
    type        TEXT NOT NULL,
    amount      BIGINT NOT NULL,
    currency    TEXT NOT NULL DEFAULT 'aura',
    description TEXT,
    created_at  TIMESTAMPTZ DEFAULT NOW()
);
ALTER TABLE economy.transactions ADD COLUMN IF NOT EXISTS counterparty_id BIGINT;
ALTER TABLE economy.transactions ADD COLUMN IF NOT EXISTS fee BIGINT NOT NULL DEFAULT 0;
CREATE INDEX IF NOT EXISTS idx_tx_user ON economy.transactions (user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_tx_pair ON economy.transactions (user_id, counterparty_id, created_at DESC);
CREATE TABLE IF NOT EXISTS economy.guild_shares (
    guild_id        BIGINT PRIMARY KEY,
    share_name      TEXT,
    base_price      DOUBLE PRECISION NOT NULL DEFAULT 100.0,
    total_bought    BIGINT NOT NULL DEFAULT 0,
    total_sold      BIGINT NOT NULL DEFAULT 0,
    dividend_rate   DOUBLE PRECISION NOT NULL DEFAULT 0.001,
    listed          BOOLEAN NOT NULL DEFAULT FALSE,
    listed_at       TIMESTAMPTZ,
    description     TEXT
);
CREATE TABLE IF NOT EXISTS economy.user_shares (
    user_id     BIGINT NOT NULL,
    guild_id    BIGINT NOT NULL,
    shares      BIGINT NOT NULL DEFAULT 0,
    avg_price   DOUBLE PRECISION NOT NULL DEFAULT 0,
    bought_at   TIMESTAMPTZ DEFAULT NOW(),
    PRIMARY KEY (user_id, guild_id)
);
CREATE TABLE IF NOT EXISTS economy.share_history (
    id          BIGSERIAL PRIMARY KEY,
    guild_id    BIGINT NOT NULL,
    price       DOUBLE PRECISION NOT NULL,
    recorded_at TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_share_hist ON economy.share_history (guild_id, recorded_at DESC);
CREATE TABLE IF NOT EXISTS economy.share_trades (
    id          BIGSERIAL PRIMARY KEY,
    user_id     BIGINT NOT NULL,
    guild_id    BIGINT NOT NULL,
    action      TEXT NOT NULL,
    shares      BIGINT NOT NULL,
    price       DOUBLE PRECISION NOT NULL,
    total       BIGINT NOT NULL,
    traded_at   TIMESTAMPTZ DEFAULT NOW()
);
CREATE TABLE IF NOT EXISTS economy.bank_connections (
    id          BIGSERIAL PRIMARY KEY,
    user_id     BIGINT NOT NULL,
    friend_id   BIGINT NOT NULL,
    status      TEXT NOT NULL DEFAULT 'pending',
    created_at  TIMESTAMPTZ DEFAULT NOW(),
    UNIQUE (user_id, friend_id)
);
CREATE TABLE IF NOT EXISTS economy.user_quests (
    user_id      BIGINT NOT NULL,
    quest_id     TEXT NOT NULL,
    progress     INTEGER NOT NULL DEFAULT 0,
    completed    BOOLEAN NOT NULL DEFAULT FALSE,
    assigned_at  TIMESTAMPTZ DEFAULT NOW(),
    completed_at TIMESTAMPTZ,
    PRIMARY KEY (user_id, quest_id)
);
CREATE TABLE IF NOT EXISTS economy.labs (
    user_id         BIGINT PRIMARY KEY,
    ampoules        BIGINT NOT NULL DEFAULT 0,
    upgrade_level   INTEGER NOT NULL DEFAULT 1,
    energy          BIGINT NOT NULL DEFAULT 0,
    overclock_energy BIGINT NOT NULL DEFAULT 0,
    lab_parts       BIGINT NOT NULL DEFAULT 0,
    overdrive_until TIMESTAMPTZ,
    last_collected  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE TABLE IF NOT EXISTS economy.investments (
    id          BIGSERIAL PRIMARY KEY,
    user_id     BIGINT NOT NULL,
    name        TEXT NOT NULL,
    cost        BIGINT NOT NULL,
    earnings    BIGINT NOT NULL,
    end_time    TIMESTAMPTZ NOT NULL,
    claimed     BOOLEAN NOT NULL DEFAULT FALSE,
    created_at  TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_investments_user ON economy.investments (user_id);
CREATE TABLE IF NOT EXISTS economy.businesses (
    id              BIGSERIAL PRIMARY KEY,
    user_id         BIGINT NOT NULL,
    business_id     TEXT NOT NULL,
    last_collected  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (user_id, business_id)
);
CREATE INDEX IF NOT EXISTS idx_businesses_user ON economy.businesses (user_id);
CREATE TABLE IF NOT EXISTS economy.vote_reminders (
    user_id     BIGINT PRIMARY KEY,
    enabled     BOOLEAN NOT NULL DEFAULT TRUE,
    last_sent   TIMESTAMPTZ
);
CREATE TABLE IF NOT EXISTS economy.lotteries (
    id            BIGSERIAL PRIMARY KEY,
    name          TEXT   NOT NULL,
    initiator_id  BIGINT NOT NULL,
    channel_id    BIGINT,
    message_id    BIGINT,
    started_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    ends_at       TIMESTAMPTZ NOT NULL,
    ended         BOOLEAN     NOT NULL DEFAULT FALSE,
    winner_id     BIGINT,
    jackpot_total BIGINT      NOT NULL DEFAULT 0,
    is_global     BOOLEAN     NOT NULL DEFAULT FALSE,
    auto_cycle    BOOLEAN     NOT NULL DEFAULT FALSE
);
CREATE INDEX IF NOT EXISTS idx_lotteries_active ON economy.lotteries (ended, ends_at);
CREATE TABLE IF NOT EXISTS economy.lottery_tiers (
    lottery_id BIGINT NOT NULL REFERENCES economy.lotteries(id) ON DELETE CASCADE,
    tier_id    INT    NOT NULL,
    name       TEXT   NOT NULL,
    base_price BIGINT NOT NULL,
    PRIMARY KEY (lottery_id, tier_id)
);
CREATE TABLE IF NOT EXISTS economy.lottery_tickets (
    id                  BIGSERIAL PRIMARY KEY,
    lottery_id          BIGINT  NOT NULL REFERENCES economy.lotteries(id) ON DELETE CASCADE,
    user_id             BIGINT  NOT NULL,
    tier_id             INT     NOT NULL,
    quantity            INT     NOT NULL,
    paid                BIGINT  NOT NULL,
    purchased_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    refunded_at         TIMESTAMPTZ,
    refund_window_until TIMESTAMPTZ NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_lt_lottery_user ON economy.lottery_tickets (lottery_id, user_id);
CREATE INDEX IF NOT EXISTS idx_lt_active ON economy.lottery_tickets (lottery_id) WHERE refunded_at IS NULL;
CREATE TABLE IF NOT EXISTS public.roleplay_counts (
    guild_id  BIGINT NOT NULL,
    action    TEXT   NOT NULL,
    author_id BIGINT NOT NULL,
    target_id BIGINT NOT NULL,
    count     INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (guild_id, action, author_id, target_id)
);
CREATE TABLE IF NOT EXISTS economy.apex_quest_rerolls (
    user_id  BIGINT NOT NULL,
    day      DATE   NOT NULL,
    count    INT    NOT NULL DEFAULT 0,
    PRIMARY KEY (user_id, day)
);
CREATE INDEX IF NOT EXISTS idx_apex_quest_rerolls_user ON economy.apex_quest_rerolls (user_id);
CREATE TABLE IF NOT EXISTS family.profile (
    user_id bigint PRIMARY KEY,
    gender  text CHECK (gender IN ('male', 'female'))
);

-- from slug 2026_05_02_roleplay_counts.sql
CREATE TABLE IF NOT EXISTS public.roleplay_counts (
    guild_id  BIGINT NOT NULL,
    action    TEXT   NOT NULL,
    author_id BIGINT NOT NULL,
    target_id BIGINT NOT NULL,
    count     INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (guild_id, action, author_id, target_id)
);

-- from slug 2026_05_03_earn_overhaul.sql
ALTER TABLE economy.users ADD COLUMN IF NOT EXISTS pending_salary  BIGINT      NOT NULL DEFAULT 0;
ALTER TABLE economy.users ADD COLUMN IF NOT EXISTS last_earn_at    TIMESTAMPTZ;
ALTER TABLE economy.users ADD COLUMN IF NOT EXISTS streak_count    INT         NOT NULL DEFAULT 0;
ALTER TABLE economy.users ADD COLUMN IF NOT EXISTS last_robbed_at  TIMESTAMPTZ;
ALTER TABLE economy.users ADD COLUMN IF NOT EXISTS jailed_until    TIMESTAMPTZ;
ALTER TABLE economy.users ADD COLUMN IF NOT EXISTS bail_amount     BIGINT      NOT NULL DEFAULT 0;
ALTER TABLE economy.users ADD COLUMN IF NOT EXISTS jail_reason     TEXT;
CREATE INDEX IF NOT EXISTS idx_users_jailed ON economy.users (jailed_until) WHERE jailed_until IS NOT NULL;

-- from slug 2026_05_03_lottery.sql
CREATE TABLE IF NOT EXISTS economy.lotteries (
    id            BIGSERIAL PRIMARY KEY,
    name          TEXT   NOT NULL,
    initiator_id  BIGINT NOT NULL,
    channel_id    BIGINT,
    message_id    BIGINT,
    started_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    ends_at       TIMESTAMPTZ NOT NULL,
    ended         BOOLEAN     NOT NULL DEFAULT FALSE,
    winner_id     BIGINT,
    jackpot_total BIGINT      NOT NULL DEFAULT 0,
    is_global     BOOLEAN     NOT NULL DEFAULT FALSE,
    auto_cycle    BOOLEAN     NOT NULL DEFAULT FALSE
);
CREATE INDEX IF NOT EXISTS idx_lotteries_active ON economy.lotteries (ended, ends_at);
CREATE TABLE IF NOT EXISTS economy.lottery_tiers (
    lottery_id BIGINT NOT NULL REFERENCES economy.lotteries(id) ON DELETE CASCADE,
    tier_id    INT    NOT NULL,
    name       TEXT   NOT NULL,
    base_price BIGINT NOT NULL,
    PRIMARY KEY (lottery_id, tier_id)
);
CREATE TABLE IF NOT EXISTS economy.lottery_tickets (
    id                  BIGSERIAL PRIMARY KEY,
    lottery_id          BIGINT  NOT NULL REFERENCES economy.lotteries(id) ON DELETE CASCADE,
    user_id             BIGINT  NOT NULL,
    tier_id             INT     NOT NULL,
    quantity            INT     NOT NULL,
    paid                BIGINT  NOT NULL,
    purchased_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    refunded_at         TIMESTAMPTZ,
    refund_window_until TIMESTAMPTZ NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_lt_lottery_user ON economy.lottery_tickets (lottery_id, user_id);
CREATE INDEX IF NOT EXISTS idx_lt_active ON economy.lottery_tickets (lottery_id) WHERE refunded_at IS NULL;
ALTER TABLE economy.transactions ADD COLUMN IF NOT EXISTS counterparty_id BIGINT;
ALTER TABLE economy.transactions ADD COLUMN IF NOT EXISTS fee BIGINT NOT NULL DEFAULT 0;
CREATE INDEX IF NOT EXISTS idx_tx_pair ON economy.transactions (user_id, counterparty_id, created_at DESC);

-- from slug 2026_05_03_tier2.sql
ALTER TABLE economy.users ADD COLUMN IF NOT EXISTS job_shifts    INT NOT NULL DEFAULT 0;
ALTER TABLE economy.users ADD COLUMN IF NOT EXISTS wanted_level  INT NOT NULL DEFAULT 0;
ALTER TABLE economy.users ADD COLUMN IF NOT EXISTS last_clean_at TIMESTAMPTZ;
CREATE TABLE IF NOT EXISTS economy.achievements (
    user_id        BIGINT      NOT NULL,
    achievement_id TEXT        NOT NULL,
    unlocked_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (user_id, achievement_id)
);
CREATE INDEX IF NOT EXISTS idx_achievements_user ON economy.achievements (user_id);
CREATE TABLE IF NOT EXISTS economy.user_counters (
    user_id BIGINT NOT NULL,
    key     TEXT   NOT NULL,
    value   BIGINT NOT NULL DEFAULT 0,
    PRIMARY KEY (user_id, key)
);
CREATE TABLE IF NOT EXISTS economy.heists (
    id           BIGSERIAL PRIMARY KEY,
    crime_type   TEXT        NOT NULL,
    leader_id    BIGINT      NOT NULL,
    channel_id   BIGINT      NOT NULL,
    message_id   BIGINT,
    starts_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    ends_at      TIMESTAMPTZ NOT NULL,
    completed    BOOLEAN     NOT NULL DEFAULT FALSE,
    succeeded    BOOLEAN,
    payout_total BIGINT      NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS economy.heist_members (
    heist_id BIGINT NOT NULL REFERENCES economy.heists(id) ON DELETE CASCADE,
    user_id  BIGINT NOT NULL,
    joined_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (heist_id, user_id)
);

-- from slug 2026_05_04_companies.sql
CREATE TABLE IF NOT EXISTS economy.companies (
    id              BIGSERIAL PRIMARY KEY,
    name            TEXT NOT NULL,
    ceo_id          BIGINT NOT NULL,
    founded_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    stage           INT NOT NULL DEFAULT 1,
    reputation      BIGINT NOT NULL DEFAULT 0,
    vault           BIGINT NOT NULL DEFAULT 0,
    vote_count      INT NOT NULL DEFAULT 0,
    total_votes     INT NOT NULL DEFAULT 0,
    last_vote_reset TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    public_join     BOOLEAN NOT NULL DEFAULT FALSE,
    description     TEXT
);
CREATE INDEX IF NOT EXISTS idx_companies_ceo ON economy.companies (ceo_id);
CREATE UNIQUE INDEX IF NOT EXISTS idx_companies_name_lower_uniq ON economy.companies (LOWER(name));
CREATE TABLE IF NOT EXISTS economy.company_members (
    company_id   BIGINT NOT NULL REFERENCES economy.companies(id) ON DELETE CASCADE,
    user_id      BIGINT NOT NULL,
    role         TEXT NOT NULL DEFAULT 'member',
    joined_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    contributed  BIGINT NOT NULL DEFAULT 0,
    last_voted   TIMESTAMPTZ,
    PRIMARY KEY (company_id, user_id)
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_company_members_user ON economy.company_members (user_id);
CREATE TABLE IF NOT EXISTS economy.company_invites (
    id            BIGSERIAL PRIMARY KEY,
    company_id    BIGINT NOT NULL REFERENCES economy.companies(id) ON DELETE CASCADE,
    user_id       BIGINT NOT NULL,
    invited_by    BIGINT NOT NULL,
    sent_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    expires_at    TIMESTAMPTZ NOT NULL DEFAULT NOW() + INTERVAL '7 days',
    UNIQUE (company_id, user_id)
);
CREATE INDEX IF NOT EXISTS idx_company_invites_user ON economy.company_invites (user_id);
CREATE INDEX IF NOT EXISTS idx_company_invites_expiry ON economy.company_invites (expires_at);

-- from slug 2026_05_04_companies_consent.sql
ALTER TABLE economy.companies
    ADD COLUMN IF NOT EXISTS extra_slots INT NOT NULL DEFAULT 0;

-- from slug 2026_05_04_economy_overhaul.sql
CREATE TABLE IF NOT EXISTS economy.guild_settings (
    guild_id          BIGINT PRIMARY KEY,
    economy_channel   BIGINT,
    booster_role      BIGINT,
    booster_multi     REAL NOT NULL DEFAULT 1.25,
    pray_buff_pct     REAL NOT NULL DEFAULT 0.05,
    pray_buff_cap     REAL NOT NULL DEFAULT 0.35,
    pray_self_factor  REAL NOT NULL DEFAULT 0.5,
    pray_duration     INT  NOT NULL DEFAULT 3600,
    rep_xp            INT  NOT NULL DEFAULT 50,
    rep_cash          INT  NOT NULL DEFAULT 250,
    enabled           BOOLEAN NOT NULL DEFAULT TRUE,
    updated_at        TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE TABLE IF NOT EXISTS economy.reps (
    id           BIGSERIAL PRIMARY KEY,
    giver_id     BIGINT NOT NULL,
    receiver_id  BIGINT NOT NULL,
    given_at     TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_reps_receiver ON economy.reps (receiver_id);
CREATE INDEX IF NOT EXISTS idx_reps_giver_when ON economy.reps (giver_id, given_at DESC);
CREATE TABLE IF NOT EXISTS economy.blessings (
    user_id     BIGINT PRIMARY KEY,
    expires_at  TIMESTAMPTZ NOT NULL,
    multiplier  REAL NOT NULL DEFAULT 0.05,
    granted_by  BIGINT
);
CREATE TABLE IF NOT EXISTS economy.pray_streaks (
    user_id     BIGINT PRIMARY KEY,
    streak      INT NOT NULL DEFAULT 0,
    last_pray   TIMESTAMPTZ
);
CREATE TABLE IF NOT EXISTS economy.business_managers (
    owner_id        BIGINT NOT NULL,
    business_id     TEXT NOT NULL,
    manager_id      BIGINT NOT NULL,
    commission_pct  INT NOT NULL DEFAULT 10,
    hired_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (owner_id, business_id, manager_id)
);
CREATE INDEX IF NOT EXISTS idx_bizmgr_manager ON economy.business_managers (manager_id);
CREATE TABLE IF NOT EXISTS economy.business_tiers (
    user_id     BIGINT NOT NULL,
    business_id TEXT NOT NULL,
    tier        INT NOT NULL DEFAULT 1,
    PRIMARY KEY (user_id, business_id)
);
CREATE TABLE IF NOT EXISTS economy.business_events (
    id              BIGSERIAL PRIMARY KEY,
    user_id         BIGINT NOT NULL,
    business_id     TEXT NOT NULL,
    event_type      TEXT NOT NULL,
    multiplier      REAL NOT NULL,
    message         TEXT,
    expires_at      TIMESTAMPTZ NOT NULL,
    consumed        BOOLEAN NOT NULL DEFAULT FALSE,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_bizevt_user ON economy.business_events (user_id, business_id) WHERE NOT consumed;
ALTER TABLE economy.investments
    ADD COLUMN IF NOT EXISTS risk_tier      TEXT NOT NULL DEFAULT 'medium',
    ADD COLUMN IF NOT EXISTS payout_factor  REAL NOT NULL DEFAULT 1.0,
    ADD COLUMN IF NOT EXISTS hot_pick       BOOLEAN NOT NULL DEFAULT FALSE;
CREATE TABLE IF NOT EXISTS economy.hot_pick (
    id              SMALLINT PRIMARY KEY DEFAULT 1,
    investment_key  TEXT,
    rotated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CHECK (id = 1)
);

-- from slug 2026_05_04_quests_overhaul.sql
CREATE TABLE IF NOT EXISTS economy.user_quest_slots (
    user_id     BIGINT NOT NULL,
    slot        TEXT NOT NULL,
    quest_id    TEXT NOT NULL,
    progress    BIGINT NOT NULL DEFAULT 0,
    completed   BOOLEAN NOT NULL DEFAULT FALSE,
    rolled_at   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    expires_at  TIMESTAMPTZ NOT NULL,
    claimed_at  TIMESTAMPTZ,
    PRIMARY KEY (user_id, slot, quest_id)
);
CREATE INDEX IF NOT EXISTS idx_uqs_user_slot ON economy.user_quest_slots (user_id, slot) WHERE NOT completed OR claimed_at IS NULL;
CREATE TABLE IF NOT EXISTS economy.quest_streaks (
    user_id          BIGINT PRIMARY KEY,
    current_streak   INT NOT NULL DEFAULT 0,
    longest_streak   INT NOT NULL DEFAULT 0,
    last_claim_date  DATE,
    total_claimed    INT NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS economy.server_quests (
    id          BIGSERIAL PRIMARY KEY,
    guild_id    BIGINT NOT NULL,
    quest_id    TEXT NOT NULL,
    target      BIGINT NOT NULL,
    progress    BIGINT NOT NULL DEFAULT 0,
    started_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    expires_at  TIMESTAMPTZ NOT NULL,
    ended       BOOLEAN NOT NULL DEFAULT FALSE,
    channel_id  BIGINT,
    message_id  BIGINT
);
CREATE INDEX IF NOT EXISTS idx_sq_guild ON economy.server_quests (guild_id) WHERE NOT ended;
CREATE TABLE IF NOT EXISTS economy.server_quest_contributions (
    server_quest_id  BIGINT NOT NULL REFERENCES economy.server_quests(id) ON DELETE CASCADE,
    user_id          BIGINT NOT NULL,
    contribution     BIGINT NOT NULL DEFAULT 0,
    PRIMARY KEY (server_quest_id, user_id)
);
CREATE TABLE IF NOT EXISTS economy.coop_quests (
    id              BIGSERIAL PRIMARY KEY,
    host_id         BIGINT NOT NULL,
    partner_id      BIGINT NOT NULL,
    quest_id        TEXT NOT NULL,
    progress        BIGINT NOT NULL DEFAULT 0,
    accepted        BOOLEAN NOT NULL DEFAULT FALSE,
    started_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    accepted_at     TIMESTAMPTZ,
    expires_at      TIMESTAMPTZ NOT NULL,
    completed       BOOLEAN NOT NULL DEFAULT FALSE,
    claimed_host    BOOLEAN NOT NULL DEFAULT FALSE,
    claimed_partner BOOLEAN NOT NULL DEFAULT FALSE
);
CREATE INDEX IF NOT EXISTS idx_coop_host ON economy.coop_quests (host_id) WHERE NOT completed OR NOT claimed_host;
CREATE INDEX IF NOT EXISTS idx_coop_partner ON economy.coop_quests (partner_id) WHERE NOT completed OR NOT claimed_partner;
CREATE TABLE IF NOT EXISTS economy.achievements (
    user_id         BIGINT NOT NULL,
    achievement_id  TEXT NOT NULL,
    unlocked_at     TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (user_id, achievement_id)
);
CREATE INDEX IF NOT EXISTS idx_ach_user ON economy.achievements (user_id);

-- from slug 2026_05_05_companies_name_unique.sql
ALTER TABLE economy.companies DROP CONSTRAINT IF EXISTS companies_name_key;
CREATE UNIQUE INDEX IF NOT EXISTS idx_companies_name_lower_uniq
    ON economy.companies (LOWER(name));

-- from slug 2026_05_05_users_periodic.sql
ALTER TABLE economy.users
    ADD COLUMN IF NOT EXISTS last_weekly TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS last_month  TIMESTAMPTZ;

-- from slug 2026_05_05_users_title.sql
ALTER TABLE economy.users
    ADD COLUMN IF NOT EXISTS selected_title TEXT;

-- from slug 2026_05_06_player_systems.sql
CREATE TABLE IF NOT EXISTS economy.user_rep (
    user_id        BIGINT PRIMARY KEY,
    rep            INTEGER NOT NULL DEFAULT 0,
    last_change_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE TABLE IF NOT EXISTS economy.police (
    guild_id  BIGINT NOT NULL,
    user_id   BIGINT NOT NULL,
    joined_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    arrests   INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (guild_id, user_id)
);
CREATE TABLE IF NOT EXISTS economy.police_config (
    guild_id         BIGINT PRIMARY KEY,
    alert_channel_id BIGINT,
    arrest_reward    INTEGER NOT NULL DEFAULT 1000
);
CREATE TABLE IF NOT EXISTS economy.server_banks (
    guild_id   BIGINT PRIMARY KEY,
    name       TEXT NOT NULL,
    vault      BIGINT NOT NULL DEFAULT 3000000,
    debt       BIGINT NOT NULL DEFAULT 0,
    base_rate  NUMERIC(5,4) NOT NULL DEFAULT 0.05,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE TABLE IF NOT EXISTS economy.server_bank_proposals (
    guild_id    BIGINT PRIMARY KEY,
    proposer_id BIGINT NOT NULL,
    name        TEXT NOT NULL,
    approvals   BIGINT[] NOT NULL DEFAULT '{}',
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE TABLE IF NOT EXISTS economy.server_bank_staff (
    guild_id  BIGINT NOT NULL,
    user_id   BIGINT NOT NULL,
    role      TEXT NOT NULL CHECK (role IN ('manager', 'cashier')),
    hired_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (guild_id, user_id)
);
CREATE TABLE IF NOT EXISTS economy.server_bank_deposits (
    guild_id BIGINT NOT NULL,
    user_id  BIGINT NOT NULL,
    balance  BIGINT NOT NULL DEFAULT 0,
    PRIMARY KEY (guild_id, user_id)
);
CREATE TABLE IF NOT EXISTS economy.server_bank_loans (
    id             UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    guild_id       BIGINT NOT NULL,
    borrower_id    BIGINT NOT NULL,
    principal      BIGINT NOT NULL,
    interest_rate  NUMERIC(5,4) NOT NULL,
    amount_due     BIGINT NOT NULL,
    due_at         TIMESTAMPTZ NOT NULL,
    repaid         BOOLEAN NOT NULL DEFAULT FALSE,
    defaulted      BOOLEAN NOT NULL DEFAULT FALSE,
    approved_by    BIGINT NOT NULL,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_sbank_loans_guild_borrower ON economy.server_bank_loans (guild_id, borrower_id, repaid);
CREATE INDEX IF NOT EXISTS idx_sbank_loans_due ON economy.server_bank_loans (due_at) WHERE NOT repaid AND NOT defaulted;
CREATE TABLE IF NOT EXISTS economy.houses (
    id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id      BIGINT NOT NULL,
    partner_id    BIGINT,
    tier          INTEGER NOT NULL DEFAULT 1,
    purchased_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    storage_used  INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_houses_owner ON economy.houses (owner_id);
CREATE INDEX IF NOT EXISTS idx_houses_partner ON economy.houses (partner_id) WHERE partner_id IS NOT NULL;
CREATE TABLE IF NOT EXISTS economy.role_shop (
    guild_id    BIGINT NOT NULL,
    role_id     BIGINT NOT NULL,
    price       BIGINT NOT NULL,
    description TEXT,
    stock       INTEGER,
    sold        INTEGER NOT NULL DEFAULT 0,
    added_by    BIGINT NOT NULL,
    added_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (guild_id, role_id)
);

-- from slug 2026_05_07_serverbank_owner.sql
ALTER TABLE economy.server_banks
    ADD COLUMN IF NOT EXISTS owner_id bigint;

-- from slug 2026_05_07_share_order_book.sql
CREATE TABLE IF NOT EXISTS economy.share_orders (
    id BIGSERIAL PRIMARY KEY,
    user_id BIGINT NOT NULL,
    guild_id BIGINT NOT NULL,
    side TEXT NOT NULL CHECK (side IN ('buy', 'sell')),
    shares INT NOT NULL CHECK (shares > 0),
    remaining INT NOT NULL CHECK (remaining >= 0),
    limit_price BIGINT NOT NULL CHECK (limit_price > 0),
    avg_price BIGINT,
    locked_amount BIGINT NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    expires_at TIMESTAMPTZ NOT NULL,
    status TEXT NOT NULL DEFAULT 'open'
        CHECK (status IN ('open', 'filled', 'cancelled', 'expired'))
);
CREATE INDEX IF NOT EXISTS share_orders_active
    ON economy.share_orders (guild_id, side, status, limit_price)
    WHERE status = 'open';
CREATE INDEX IF NOT EXISTS share_orders_user
    ON economy.share_orders (user_id, status);
CREATE TABLE IF NOT EXISTS economy.share_fills (
    id BIGSERIAL PRIMARY KEY,
    guild_id BIGINT NOT NULL,
    buy_order_id BIGINT NOT NULL,
    sell_order_id BIGINT NOT NULL,
    buyer_id BIGINT NOT NULL,
    seller_id BIGINT NOT NULL,
    shares INT NOT NULL,
    price BIGINT NOT NULL,
    ts TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS share_fills_guild_ts
    ON economy.share_fills (guild_id, ts DESC);

-- from slug 2026_05_09_family.sql
CREATE TABLE IF NOT EXISTS family.partnerships (
    a_id     BIGINT      NOT NULL,
    b_id     BIGINT      NOT NULL,
    guild_id BIGINT      NOT NULL DEFAULT 0,
    since    TIMESTAMPTZ DEFAULT NOW(),
    PRIMARY KEY (a_id, b_id, guild_id),
    CHECK (a_id < b_id)
);
CREATE INDEX IF NOT EXISTS idx_partnerships_a ON family.partnerships (a_id, guild_id);
CREATE INDEX IF NOT EXISTS idx_partnerships_b ON family.partnerships (b_id, guild_id);
CREATE TABLE IF NOT EXISTS family.parentage (
    parent_id BIGINT      NOT NULL,
    child_id  BIGINT      NOT NULL,
    guild_id  BIGINT      NOT NULL DEFAULT 0,
    since     TIMESTAMPTZ DEFAULT NOW(),
    PRIMARY KEY (parent_id, child_id, guild_id)
);
CREATE INDEX IF NOT EXISTS idx_parentage_child ON family.parentage (child_id, guild_id);
CREATE INDEX IF NOT EXISTS idx_parentage_parent ON family.parentage (parent_id, guild_id);
CREATE TABLE IF NOT EXISTS family.config (
    guild_id      BIGINT  PRIMARY KEY,
    scope         TEXT    NOT NULL DEFAULT 'global',
    max_partners  INT     NOT NULL DEFAULT 1,
    max_children  INT     NOT NULL DEFAULT 25,
    CHECK (scope IN ('global', 'guild'))
);

-- from slug 2026_05_09_giveaway.sql
CREATE TABLE IF NOT EXISTS giveaway.participants (
    user_id      BIGINT      PRIMARY KEY,
    joined_at    TIMESTAMPTZ DEFAULT NOW(),
    last_won_at  TIMESTAMPTZ,
    win_count    INT         DEFAULT 0,
    opted_out    BOOLEAN     DEFAULT FALSE,
    last_seen_at TIMESTAMPTZ DEFAULT NOW()
);
CREATE TABLE IF NOT EXISTS giveaway.history (
    id                BIGSERIAL   PRIMARY KEY,
    drawn_at          TIMESTAMPTZ DEFAULT NOW(),
    winner_id         BIGINT,
    prize             BIGINT      NOT NULL,
    participants_pool INT         NOT NULL,
    notes             TEXT,
    notify_status     TEXT
);
CREATE INDEX IF NOT EXISTS idx_giveaway_history_drawn_at ON giveaway.history (drawn_at DESC);
CREATE TABLE IF NOT EXISTS giveaway.state (
    key   TEXT PRIMARY KEY,
    value JSONB
);
ALTER TABLE economy.users
    ADD COLUMN IF NOT EXISTS eco_commands_used BIGINT NOT NULL DEFAULT 0;

-- from slug 2026_05_12_patch_serverbank_exploit.sql
ALTER TABLE economy.server_banks
    DROP CONSTRAINT IF EXISTS server_banks_vault_nonneg;
DO $$ BEGIN ALTER TABLE economy.server_banks
    ADD CONSTRAINT server_banks_vault_nonneg CHECK (vault >= 0); EXCEPTION WHEN duplicate_object OR duplicate_table OR invalid_table_definition THEN NULL; END $$;
ALTER TABLE economy.server_bank_deposits
    DROP CONSTRAINT IF EXISTS server_bank_deposits_balance_nonneg;
DO $$ BEGIN ALTER TABLE economy.server_bank_deposits
    ADD CONSTRAINT server_bank_deposits_balance_nonneg CHECK (balance >= 0); EXCEPTION WHEN duplicate_object OR duplicate_table OR invalid_table_definition THEN NULL; END $$;
ALTER TABLE economy.companies
    DROP CONSTRAINT IF EXISTS companies_vault_nonneg;
DO $$ BEGIN ALTER TABLE economy.companies
    ADD CONSTRAINT companies_vault_nonneg CHECK (vault >= 0); EXCEPTION WHEN duplicate_object OR duplicate_table OR invalid_table_definition THEN NULL; END $$;
ALTER TABLE economy.users
    DROP CONSTRAINT IF EXISTS users_wallet_nonneg;
DO $$ BEGIN ALTER TABLE economy.users
    ADD CONSTRAINT users_wallet_nonneg CHECK (wallet >= 0); EXCEPTION WHEN duplicate_object OR duplicate_table OR invalid_table_definition THEN NULL; END $$;
ALTER TABLE economy.users
    DROP CONSTRAINT IF EXISTS users_bank_nonneg;
DO $$ BEGIN ALTER TABLE economy.users
    ADD CONSTRAINT users_bank_nonneg CHECK (bank >= 0); EXCEPTION WHEN duplicate_object OR duplicate_table OR invalid_table_definition THEN NULL; END $$;

-- from slug 2026_05_14_vote_keys.sql
ALTER TABLE economy.users
    ADD COLUMN IF NOT EXISTS vote_keys INT NOT NULL DEFAULT 0;

-- from slug 2026_05_16_apex_extras.sql
CREATE TABLE IF NOT EXISTS economy.apex_quest_rerolls (
    user_id  BIGINT NOT NULL,
    day      DATE   NOT NULL,
    count    INT    NOT NULL DEFAULT 0,
    PRIMARY KEY (user_id, day)
);
CREATE INDEX IF NOT EXISTS idx_apex_quest_rerolls_user ON economy.apex_quest_rerolls (user_id);

-- from slug 2026_05_28_economy_lab_energy.sql
ALTER TABLE economy.labs ADD COLUMN IF NOT EXISTS energy BIGINT NOT NULL DEFAULT 0;
ALTER TABLE economy.labs ADD COLUMN IF NOT EXISTS overclock_energy BIGINT NOT NULL DEFAULT 0;
ALTER TABLE economy.labs ADD COLUMN IF NOT EXISTS lab_parts BIGINT NOT NULL DEFAULT 0;
ALTER TABLE economy.labs ADD COLUMN IF NOT EXISTS overdrive_until TIMESTAMPTZ;

-- from slug 2026_07_25_family_gender.sql
CREATE TABLE IF NOT EXISTS family.profile (
    user_id bigint PRIMARY KEY,
    gender  text CHECK (gender IN ('male', 'female'))
);

-- from slug 2026_07_30_game_stats.sql
CREATE TABLE IF NOT EXISTS public.game_stats (
    game      TEXT   NOT NULL,
    guild_id  BIGINT NOT NULL,
    user_id   BIGINT NOT NULL,
    wins      BIGINT NOT NULL DEFAULT 0,
    losses    BIGINT NOT NULL DEFAULT 0,
    ties      BIGINT NOT NULL DEFAULT 0,
    played    BIGINT NOT NULL DEFAULT 0,
    PRIMARY KEY (game, guild_id, user_id)
);
CREATE INDEX IF NOT EXISTS idx_game_stats_board
    ON public.game_stats (game, guild_id, wins DESC, played DESC);
CREATE INDEX IF NOT EXISTS idx_game_stats_global
    ON public.game_stats (game, user_id);

-- from slug 2026_07_30_serverbank_loan_enforcement.sql
CREATE UNIQUE INDEX IF NOT EXISTS uq_sbank_active_loan
    ON economy.server_bank_loans (borrower_id)
    WHERE NOT repaid;
